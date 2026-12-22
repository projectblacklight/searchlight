# frozen_string_literal: true

module Searchlight
  # Generates the AI summary of a page of search results from its signed metadata.
  class SearchSummariesController < ::ApplicationController
    def create
      response.headers['Cache-Control'] = 'no-store'
      context = SearchSummary.verifier.verify(params.require(:token))
      render json: { summary: SearchSummary.new(context).call }
    rescue ActiveSupport::MessageVerifier::InvalidSignature, ActionController::ParameterMissing
      render json: { error: t('searchlight.ai_summary.expired') }, status: :unprocessable_content
    rescue StandardError => e
      Rails.logger.error("Search summary failed: #{e.class}: #{e.message}")
      render json: { error: t('searchlight.ai_summary.unavailable') }, status: :service_unavailable
    end
  end
end
