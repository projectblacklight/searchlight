# frozen_string_literal: true

module Searchlight
  # An AI summary of the results on the page, loaded after the page renders.
  class AiSummaryComponent < ViewComponent::Base
    def initialize(query:, documents:)
      @query = query
      @documents = documents
      super()
    end

    attr_reader :documents

    # The summary only sees the metadata displayed for each result, labeled as on the page, except
    # where a field's `summarize` option says otherwise.
    def token
      SearchSummary.token(query: @query, results: documents.map { |document| summarized_metadata(document) })
    end

    private

    def summarized_metadata(document)
      presenter = helpers.document_presenter(document)
      displayed = presenter.field_presenters.reject { |field| field.field_config.summarize == false }
      fields = [*displayed, *presenter.field_presenters(always_summarized_fields(presenter))]
      { 'Title' => presenter.heading }.merge(fields.to_h { |field| [field.label, field.values] })
    end

    # Fields configured with `summarize: true`. Blacklight skips fields whose `if`/`unless` hides them,
    # so override those settings on a copy to include fields that aren't displayed on the page.
    def always_summarized_fields(presenter)
      helpers.blacklight_config.index_fields_for(presenter.display_type)
             .select { |_key, config| config.summarize }
             .transform_values { |config| config.merge(if: true, unless: false) }
    end
  end
end
