# frozen_string_literal: true

module Searchlight
  module Mcp
    # How a client cites a passage: a label naming the document and the page the passage starts on,
    # and a URL that opens the record's viewer at that file and page. Every tool returns one with
    # each passage, so clients copy it instead of composing their own.
    module Citation
      SCHEMA = {
        type: 'object',
        properties: {
          label: { type: 'string' },
          url: { type: 'string' }
        },
        required: %w[label url],
        additionalProperties: false
      }.freeze

      module_function

      # @param pages [Array<Integer>, nil] the pages the passage spans, in order
      # @return [Hash] { label: "Title, p. 7", url: "https://…/catalog/abc?filename=f.pdf&page=7" }
      def for(controller:, document_id:, title:, filename: nil, pages: nil)
        pages = Array(pages)
        {
          label: [title, page_label(pages)].compact.join(', '),
          url: controller.solr_document_url(document_id, { filename: (filename if pages.any?), page: pages.first }.compact)
        }
      end

      # @return [String] the citation as a Markdown link
      def markdown(citation)
        "[#{citation[:label]}](#{citation[:url]})"
      end

      def page_label(pages)
        return if pages.empty?

        pages.length == 1 ? "p. #{pages.first}" : "pp. #{pages.first}–#{pages.last}"
      end
    end
  end
end
