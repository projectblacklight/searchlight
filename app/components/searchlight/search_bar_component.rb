# frozen_string_literal: true

module Searchlight
  # Blacklight's search bar, leaving out the search_type chosen for the current search so a new
  # query is classified afresh.
  class SearchBarComponent < Blacklight::SearchBarComponent
    def initialize(params:, **)
      super(params: params.except(:search_type), **)
    end
  end
end
