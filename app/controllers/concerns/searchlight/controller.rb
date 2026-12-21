# frozen_string_literal: true

module Searchlight
  # Mixed into the application's ApplicationController by the install generator.
  #
  # Connects Searchlight to the application's authorization: override #can_view_restricted_chunks?
  # and #searchlight_login_url there. Each text chunk is indexed with public_bsi: true for chunks
  # anyone may read, false for restricted ones. Users who cannot view restricted chunks get search
  # excerpts, chat evidence, and MCP results drawn only from public chunks.
  module Controller
    extend ActiveSupport::Concern

    included do
      helper_method :can_view_restricted_chunks?, :searchlight_login_url, :search_result_documents,
                    :render_ask_ai_about_results?, :ask_ai_search_params, :chat_search_params
    end

    private

    # @return [Boolean] whether the current user may read restricted (public_bsi:false) chunks
    def can_view_restricted_chunks?
      false
    end

    # Where a user who cannot view restricted chunks can log in to see them.
    # @param return_to [String] the path or URL to come back to after logging in
    # @return [String, nil] nil when the application offers no login
    def searchlight_login_url(return_to:) # rubocop:disable Lint/UnusedMethodArgument
      nil
    end

    # @return [Array<SolrDocument>] the documents on the search results page being rendered
    def search_result_documents
      @response&.documents || []
    end

    # A catalog search page with a query or filters, including one with no results.
    def render_ask_ai_about_results?
      is_a?(Searchlight.catalog_controller) && action_name == 'index' && search_state.has_constraints?
    end

    # The search the current page represents, in a form the chat page can re-run.
    def ask_ai_search_params
      search_state.to_h.except(:controller, :action)
    end

    # The search the chat page arrived with, filtered through Blacklight's allowlist so a link back
    # cannot carry unaccepted params.
    def chat_search_params
      return {} if params[:search].blank?

      Blacklight::SearchState.new(
        ActionController::Parameters.new(params[:search].to_unsafe_h.symbolize_keys),
        Searchlight.catalog_controller.blacklight_config
      ).to_h.except(:controller, :action)
    end
  end
end
