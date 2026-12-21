# frozen_string_literal: true

module Searchlight
  # A lazy turbo-frame that, once the page has rendered, loads Turbo Stream actions filling in each
  # result's "Matching text" placeholder. The frame itself stays empty.
  class MatchingExcerptsLoaderComponent < ViewComponent::Base
    def initialize(query:, documents:)
      @query = query
      @documents = documents
      super()
    end

    def call
      helpers.turbo_frame_tag 'matching-excerpts', src: helpers.matching_excerpts_path(q: @query, ids: @documents.map(&:id))
    end
  end
end
