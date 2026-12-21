# frozen_string_literal: true

module Searchlight
  # Mixed into the application's ApplicationController by the install generator.
  #
  # Connects Searchlight to the application's authorization. config.searchlight.chunk_policy decides
  # who may read restricted chunks (see Searchlight::ChunkPolicy); override #searchlight_authorization_context
  # to build it with something other than current_user, and #searchlight_login_url to offer a login.
  module Controller
    extend ActiveSupport::Concern

    included do
      helper_method :searchlight_chunk_policy, :searchlight_login_url, :search_result_documents,
                    :render_ask_ai_about_results?, :ask_ai_search_params, :chat_search_params
    end

    private

    # @return [Searchlight::ChunkPolicy] the policy for the current user
    def searchlight_chunk_policy
      @searchlight_chunk_policy ||= Searchlight.chunk_policy.new(**searchlight_authorization_context)
    end

    # The arguments the chunk policy is built with. Like Blacklight, Searchlight works in applications
    # without authentication, where there is no current_user.
    # @return [Hash]
    def searchlight_authorization_context
      { user: (current_user if respond_to?(:current_user)) }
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
