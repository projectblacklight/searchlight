# frozen_string_literal: true

module Searchlight
  # Blacklight's skip links, with the search link pointing at Searchlight's search bar, which holds
  # both the catalog search and the Ask AI form.
  class SkipLinkComponent < Blacklight::SkipLinkComponent
    def search_id
      '#search-bar'
    end
  end
end
