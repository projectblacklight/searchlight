# frozen_string_literal: true

module Searchlight
  # Blacklight's header with Searchlight's search bar, which can switch to asking the AI chat.
  class HeaderComponent < Blacklight::HeaderComponent
    def before_render
      with_top_bar unless top_bar
      with_search_bar(component: Searchlight::SearchNavbarComponent) unless search_bar
    end
  end
end
