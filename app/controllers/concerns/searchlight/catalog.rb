# frozen_string_literal: true

module Searchlight
  # Mixed into the application's CatalogController (after its configure_blacklight block) by the
  # install generator. Classifies each query as keyword, vector, or hybrid, searches through Solr's
  # combined query handler, and adds the AI summary, matching excerpts, and Ask AI controls.
  module Catalog
    extend ActiveSupport::Concern

    included do
      # Run before Blacklight records or memoizes the search state.
      prepend_before_action :classify_search, only: :index
      helper_method :matching_excerpts_for, :chunk_texts_for

      configure_blacklight do |config|
        config.repository_class = Searchlight::CombinedQueryRepository
        # Vector queries are far longer than the URI length limit.
        config.http_method = :post
        config.search_state_fields += [:search_type]

        config.header_component = Searchlight::HeaderComponent
        config.skip_link_component = Searchlight::SkipLinkComponent
        config.index.search_bar_component = Searchlight::SearchBarComponent
        config.index.ai_search_bar_component = Searchlight::AiSearchBarComponent
        config.index.search_header_component = Searchlight::SearchHeaderComponent
        config.index.sidebar_component = Searchlight::SidebarComponent

        config.add_results_document_tool(:ask_ai_select, component: Searchlight::AskAiSelectComponent)

        # Not a Solr field: the chunks that caused a result to match are loaded after the page
        # renders (see Searchlight::MatchingExcerptsController) and shown with its other metadata.
        config.add_index_field 'matching_excerpts', label: 'Matching text',
                                                    component: Searchlight::MatchingExcerptsComponent,
                                                    expandable_lines: 6,
                                                    include_in_request: false,
                                                    summarize: false,
                                                    values: lambda { |_config, document, view_context|
                                                      # Other controllers sharing this config (bookmarks) show no excerpts.
                                                      view_context.try(:matching_excerpts_for, document)
                                                    }
      end
    end

    private

    def classify_search
      params[:search_type] = CatalogSearchClassifier.new(params[:q]).call if params[:q].present?
    end

    # Excerpts are loaded after the page renders, so the results only carry a placeholder for them.
    # Access is indexed per chunk, so whether a result is restricted is only known once they load.
    # JSON and other formats have no way to fill a placeholder in, so they get none.
    def matching_excerpts_for(_document)
      # The rendered format rather than request.format, which is not html? for "Accept: */*".
      return [] unless formats.first == :html && params[:q].present?

      MatchingExcerptsComponent::PENDING
    end

    # The text of the document's file chunks the current user may read, for a show field (see
    # Searchlight::ChunkTextComponent).
    def chunk_texts_for(document)
      RecordChunks.new(controller: self).texts(document.id)
    end
  end
end
