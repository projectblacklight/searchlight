# frozen_string_literal: true

module Searchlight
  # The toggle between catalog search and asking the AI chat, and the form for each. An application can
  # render it anywhere on a page, but only once, because the toggle and forms have fixed element ids.
  class SearchModesComponent < Blacklight::Component
    # Content beside the toggle. An element in it with data-search-mode-panel="search" or "ai" shows only in that mode.
    renders_one :after_toggle

    def initialize(blacklight_config:)
      @blacklight_config = blacklight_config
      super()
    end

    attr_reader :blacklight_config

    def ai_mode?
      helpers.controller_name == 'chats'
    end

    # The search in view, or on the chat page the one it arrived with, so a fresh question keeps it.
    def ai_search_params
      return helpers.chat_search_params if ai_mode?

      helpers.render_ask_ai_about_results? ? helpers.ask_ai_search_params : {}
    end

    def search_bar
      render view_config.search_bar_component.new(
        url: helpers.search_action_url,
        advanced_search_url: helpers.search_action_url(action: 'advanced_search'),
        params: helpers.search_state.params_for_search.except(:qt),
        autocomplete_path: suggest_index_catalog_path,
        classes: %w[search-query-form]
      )
    end

    def ai_search_bar
      render view_config.ai_search_bar_component.new(q: params[:q], search_params: ai_search_params)
    end

    private

    def view_config
      blacklight_config.view_config(helpers.document_index_view_type)
    end
  end
end
