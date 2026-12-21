# frozen_string_literal: true

module Searchlight
  # Business logic for the Model Context Protocol integration.
  module Mcp
    # Indexed on every child chunk: true for the metadata chunk and for chunks from world-readable
    # files, false for chunks from restricted files.
    PUBLIC_CHUNK_FILTER = 'public_bsi:true'

    def self.internal_error(message, exception)
      Rails.logger.error("#{message} #{exception.class}: #{exception.message}")
      Rails.logger.error(exception.backtrace.join("\n")) if exception.backtrace

      {
        text: message,
        structured_content: { error: message },
        error: true
      }
    end

    # Users who can view restricted chunks may read every chunk. Anyone else, including a caller with no controller,
    # only gets public chunks.
    # @return [String, nil] a Solr filter query restricting child chunks, or nil for no restriction
    def self.chunk_access_filter(controller)
      PUBLIC_CHUNK_FILTER unless controller&.helpers&.can_view_restricted_chunks?
    end
  end
end
