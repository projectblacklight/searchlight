# frozen_string_literal: true

module Searchlight
  # The text of a record's file chunks that the current user may read, in file and chunk order.
  # A show page can display them where the chunks are the record's whole text, such as the
  # description of an image.
  class RecordChunks
    ROWS = 100

    def initialize(controller:)
      @controller = controller
    end

    # @param document_id [String]
    # @return [Array<String>]
    def texts(document_id)
      response = Searchlight.catalog_controller.blacklight_config.repository.search(params: solr_query(document_id))
      response.documents.pluck('chunk_text_tesi')
    end

    private

    def solr_query(document_id)
      {
        q: "_root_:#{RSolr.solr_escape(document_id)}",
        fq: ['doc_type_ssi:child', "-filename_ss:#{MatchingExcerpts::METADATA_FILENAME}",
             Mcp.chunk_access_filter(@controller)].compact,
        fl: 'chunk_text_tesi',
        sort: 'filename_ss asc, chunk_index_i asc, id asc',
        rows: ROWS,
        facet: false
      }
    end
  end
end
