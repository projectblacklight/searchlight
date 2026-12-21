# frozen_string_literal: true

require 'json'

module Searchlight
  # Creates embeddings through the configured OpenAI-compatible API (config.searchlight.llm).
  class Embedding
    # The task prefix for query inputs. Documents are embedded by the harvester without one.
    # See https://ai.google.dev/gemini-api/docs/embeddings#task-types
    DEFAULT_QUERY_INSTRUCTION = 'search result'

    INSTRUMENTATION_EVENT = 'llm_request.searchlight'
    QUERY_INSTRUMENTATION_EVENT = 'query_embedding.searchlight'

    # Embeds a search query. Cached so the catalog search and the requests that follow it (matching
    # excerpts, passage search) share a single API call.
    #
    # @param query [String]
    # @return [Array<Float>]
    def self.query_embedding(query)
      ActiveSupport::Notifications.instrument(QUERY_INSTRUMENTATION_EVENT, cached: true) do |payload|
        Rails.cache.fetch("searchlight/embedding/#{query}") do
          payload[:cached] = false
          new.embedding(input: [query], instruction: DEFAULT_QUERY_INSTRUCTION).first
        end
      end
    end

    def initialize(client: LlmClient.new, model: Searchlight.config.llm.embedding_model,
                   dimensions: Searchlight.config.llm.embedding_dimensions)
      @client = client
      @model = model
      @dimensions = dimensions
    end

    # @param input [Array<String>] texts to embed
    # @param instruction [String, nil] when provided, each text is prefixed with the instruction to
    #   guide the embedding. Pass DEFAULT_QUERY_INSTRUCTION (or any task-specific string) for query
    #   inputs; leave nil when embedding documents/passages.
    # @return [Array<Array<Float>>] one embedding vector per input string
    # @raise [RuntimeError] if the API request fails
    def embedding(input:, instruction: nil)
      return [] if input.empty?

      request_input = input.map { |text| instruction ? "task: #{instruction} | query: #{text}" : text }
      body = { model: @model, input: request_input, dimensions: @dimensions }.to_json

      instrument_request(request_input, instruction.present?) do |payload|
        response = @client.post('embeddings', body:)
        payload[:http_status] = response.code.to_i
        payload[:request_id] = LlmClient.request_id(response)
        raise "Embedding request failed (#{response.code}): #{response.body}" unless response.is_a?(Net::HTTPSuccess)

        parsed_response = JSON.parse(response.body)
        add_response_metadata(payload, parsed_response)
        parsed_response.fetch('data').sort_by { |item| item.fetch('index') }.map { |item| item.fetch('embedding') }
      end
    end

    private

    def instrument_request(request_input, instruction_present, &)
      ActiveSupport::Notifications.instrument(
        INSTRUMENTATION_EVENT,
        model: @model,
        operation: 'embeddings',
        input_count: request_input.length,
        input_characters: request_input.sum(&:length),
        instruction_present: instruction_present,
        dimensions: @dimensions,
        &
      )
    end

    def add_response_metadata(payload, response)
      payload[:response_id] = response['id'] if response['id']
      usage = response['usage']
      return unless usage

      payload[:prompt_tokens] = usage['prompt_tokens'] if usage['prompt_tokens']
      payload[:total_tokens] = usage['total_tokens'] if usage['total_tokens']
    end
  end
end
