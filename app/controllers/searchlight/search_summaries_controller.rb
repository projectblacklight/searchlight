# frozen_string_literal: true

module Searchlight
  # Generates the AI summary of a page of search results from its signed metadata.
  class SearchSummariesController < ::ApplicationController
    def create
      response.headers['Cache-Control'] = 'no-store'
      context = SearchSummary.verifier.verify(params.require(:token))
      render json: { summary: SearchSummary.new(context).call }
    rescue ActiveSupport::MessageVerifier::InvalidSignature, ActionController::ParameterMissing
      render json: { error: 'This search summary has expired. Reload the page to try again.' }, status: :unprocessable_content
    rescue StandardError => e
      Rails.logger.error("Search summary failed: #{e.class}: #{e.message}")
      render json: { error: 'The AI summary is currently unavailable. Please try again later.' }, status: :service_unavailable
    end
  end
end
