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

    # The summary only sees the metadata displayed for each result, labeled as on the page.
    def token
      SearchSummary.token(query: @query, results: documents.map { |document| displayed_metadata(document) })
    end

    private

    def displayed_metadata(document)
      presenter = helpers.document_presenter(document)
      fields = presenter.field_presenters.reject { |field| field.field_config.component == MatchingExcerptsComponent }
      { 'Title' => presenter.heading }.merge(fields.to_h { |field| [field.label, field.values] })
    end
  end
end
