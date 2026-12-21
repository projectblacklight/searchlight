# frozen_string_literal: true

module Searchlight
  module Mcp
    # MCP tool metadata.
    module Tools
      START_INSTRUMENTATION_EVENT = 'start_mcp_tool.searchlight'
      INSTRUMENTATION_EVENT = 'mcp_tool.searchlight'
      LOGGED_RESULT_LIMIT = 10

      CATALOG_SEARCH = {
        name: 'catalog_search_tool',
        description: lambda {
          "Search #{Searchlight.config.collection_name}. Supports keyword, vector, and hybrid semantic search. " \
            'Returns descriptive metadata, matched text chunks for semantic searches, and facet suggestions for refining results.'
        },
        input_schema: -> { CatalogSearch.build_input_schema },
        output_schema: -> { CatalogSearch.build_output_schema },
        logged_result_key: :results
      }.freeze

      GET_DOCUMENT_CHUNKS = {
        name: 'get_document_chunks',
        description: "Retrieve a catalog document's text chunks in stable order. Follow next_cursor until complete is true " \
                     'when the task requires scanning the entire document.',
        input_schema: -> { DocumentChunks.build_input_schema },
        output_schema: -> { DocumentChunks.build_output_schema },
        handler: ->(**arguments) { DocumentChunks.retrieve(**arguments) }
      }.freeze

      SEARCH_PASSAGES = {
        name: 'search_passages',
        description: 'Search text passages directly using vector similarity. Returns ranked passage text and parent-document ' \
                     'source information. This is relevance-ranked and not an exhaustive document scan.',
        input_schema: -> { PassageSearch.build_input_schema },
        output_schema: -> { PassageSearch.build_output_schema },
        handler: ->(**arguments) { PassageSearch.search(**arguments) },
        logged_result_key: :passages
      }.freeze

      ALL = [CATALOG_SEARCH, GET_DOCUMENT_CHUNKS, SEARCH_PASSAGES].freeze

      # A definition's value for key, calling it when it is computed lazily (from configuration
      # that is only available once the application has booted).
      def self.fetch(definition, key)
        value = definition[key]
        value.is_a?(Proc) && value.arity.zero? ? value.call : value
      end
    end
  end
end
