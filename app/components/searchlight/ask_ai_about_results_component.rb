# frozen_string_literal: true

module Searchlight
  # Opens the AI chat with the current search and its results, or only the results the user selects.
  class AskAiAboutResultsComponent < ViewComponent::Base
    # @param href [String] the chat page, carrying the current search
    # @param results [Boolean] whether the search has any results to carry
    def initialize(href:, results:)
      @href = href
      @results = results
      super()
    end

    attr_reader :href

    def results?
      @results
    end

    def hint
      if results?
        'Opens the AI chat with your search query, your facet selections, and this page of results, or only the results you select.'
      else
        'Opens the AI assistant with your search and your filters.'
      end
    end
  end
end
