# frozen_string_literal: true

module Searchlight
  # Diagnostics for the search that produced this page: its strategy and how long it took.
  class SearchDetailsComponent < ViewComponent::Base
    def initialize(search_type:)
      @search_type = search_type
      super()
    end

    attr_reader :search_type

    delegate :embedding_lookup, to: Searchlight::Current

    delegate :solr_request, to: Searchlight::Current
  end
end
