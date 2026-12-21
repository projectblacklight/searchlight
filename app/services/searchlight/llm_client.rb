# frozen_string_literal: true

require 'net/http'

module Searchlight
  # Sends authenticated HTTP requests to the configured OpenAI-compatible API (config.searchlight.llm).
  class LlmClient
    def initialize(api_base: Searchlight.config.llm.api_base, api_key: Searchlight.config.llm.api_key)
      raise 'config.searchlight.llm.api_base (SEARCHLIGHT_LLM_API_BASE) is not set' if api_base.blank?
      raise 'config.searchlight.llm.api_key (SEARCHLIGHT_LLM_API_KEY) is not set' if api_key.blank?

      api_base = api_base.chomp('/')
      @api_base = api_base.end_with?('/v1') ? api_base : "#{api_base}/v1"
      @api_key = api_key
    end

    def post(path, body:, headers: {}, read_timeout: 120, &)
      uri = URI("#{@api_base}/#{path.delete_prefix('/')}")
      request = Net::HTTP::Post.new(
        uri,
        {
          'Authorization' => "Bearer #{@api_key}",
          'Content-Type' => 'application/json'
        }.merge(headers)
      )
      request.body = body

      http = Net::HTTP.new(uri.host, uri.port)
      http.use_ssl = uri.scheme == 'https'
      http.open_timeout = 10
      http.read_timeout = read_timeout
      http.request(request, &)
    end

    # The id the API (or a proxy in front of it) gave the request, for correlating logs.
    def self.request_id(response)
      response['x-litellm-call-id'] || response['x-request-id']
    end
  end
end
