# frozen_string_literal: true

require 'mcp'

module Searchlight
  # HTTP interface for Model Context Protocol functionality.
  class McpController < ::ApplicationController
    skip_before_action :verify_authenticity_token

    TOOL_LIST_TTL_MS = 5.minutes.in_milliseconds

    def index
      status, headers, body = mcp_transport.handle_request(request)
      headers.each { |name, value| response.set_header(name, value) }
      self.status = status
      self.response_body = body
    end

    private

    def mcp_transport
      MCP::Server::Transports::StreamableHTTPTransport.new(
        mcp_server,
        stateless: true,
        allowed_hosts: Searchlight.config.mcp_allowed_hosts
      )
    end

    def mcp_server
      capabilities = MCP::Server::Capabilities.new.tap(&:support_tools)
      configuration = MCP::Configuration.new(validate_tool_call_results: true)
      MCP::Server.new(
        name: 'searchlight',
        version: Searchlight::VERSION,
        instructions: "Search #{Searchlight.config.collection_name}. Use catalog_search_tool to find documents, " \
                      'get_document_chunks to read a known document (following cursors until complete when an ' \
                      'exhaustive scan is required), and search_passages to find semantically relevant passages ' \
                      'across documents.',
        tools: Mcp::Tools::ALL.map { |definition| mcp_tool(definition) },
        server_context: {
          controller: self,
          request_id: request.uuid
        },
        capabilities: capabilities,
        configuration: configuration,
        ttl_ms: TOOL_LIST_TTL_MS,
        cache_scope: 'public'
      )
    end

    def mcp_tool(definition)
      Class.new(MCP::Tool).tap do |tool|
        tool.tool_name definition[:name]
        tool.description Mcp::Tools.fetch(definition, :description)
        tool.input_schema(Mcp::Tools.fetch(definition, :input_schema))
        tool.output_schema(Mcp::Tools.fetch(definition, :output_schema)) if definition[:output_schema]
        tool.annotations(read_only_hint: true, destructive_hint: false, idempotent_hint: true, open_world_hint: false)
        tool.define_singleton_method(:call) do |**arguments|
          context = arguments.delete(:server_context)
          handler = definition[:handler] || ->(**options) { Mcp::CatalogSearch.search(**options) }
          ActiveSupport::Notifications.instrument(
            Mcp::Tools::START_INSTRUMENTATION_EVENT,
            tool_name: definition[:name],
            input: arguments.deep_dup,
            request_id: context&.dig(:request_id)
          )
          ActiveSupport::Notifications.instrument(
            Mcp::Tools::INSTRUMENTATION_EVENT,
            tool_name: definition[:name],
            input: arguments.deep_dup,
            request_id: context&.dig(:request_id)
          ) do |payload|
            result = handler.call(controller: context&.dig(:controller), **arguments)
            result_key = definition[:logged_result_key]
            if result_key
              payload[:results] = Array(result.dig(:structured_content, result_key)).first(
                Mcp::Tools::LOGGED_RESULT_LIMIT
              )
            end
            payload[:tool_error] = true if result[:error]

            MCP::Tool::Response.new(
              [{ type: 'text', text: result[:text] }],
              structured_content: result[:structured_content],
              error: result[:error] || false
            )
          end
        end
      end
    end
  end
end
