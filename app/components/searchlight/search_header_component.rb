# frozen_string_literal: true

module Searchlight
  # Above the search results: the AI summary of the results on the page and the loader for their
  # matching excerpts, then Blacklight's own header (spelling suggestions, sort and per-page).
  class SearchHeaderComponent < Blacklight::SearchHeaderComponent
    def documents
      helpers.search_result_documents
    end

    def query
      helpers.params[:q]
    end

    def render_ai_summary?
      query.present? && documents.present?
    end
  end
end
