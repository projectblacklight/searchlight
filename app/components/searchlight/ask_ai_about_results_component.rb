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

    def button_text
      results? ? t('searchlight.ask_ai_about_results.button') : t('searchlight.ask_ai_about_results.button_no_results')
    end

    def hint
      results? ? t('searchlight.ask_ai_about_results.hint') : t('searchlight.ask_ai_about_results.hint_no_results')
    end
  end
end
