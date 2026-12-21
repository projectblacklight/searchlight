# frozen_string_literal: true

# Blacklight controller for an index built with the Stanford source.
class CatalogController < ApplicationController
  include Blacklight::Catalog

  configure_blacklight do |config|
    config.search_builder_class = ::SearchBuilder
    config.advanced_search.enabled = false

    config.default_solr_params = {
      rows: 20,
      'facet.mincount': 1,
      'q.alt': '*:*',
      qf: 'all_search_tesi'
    }

    config.per_page = [10, 20, 50, 100]
    config.default_per_page = 20

    config.index.title_field = 'title_display_tesi'
    config.show.title_field = 'title_display_tesi'
    config.show.embed_component = Searchlight::Sources::Stanford::EmbedComponent

    config.add_results_document_tool(:bookmark, component: Blacklight::Document::BookmarkComponent, if: :render_bookmarks_control?)
    config.add_results_collection_tool(:sort_widget)
    config.add_results_collection_tool(:per_page_widget)
    config.add_results_collection_tool(:view_type_group)
    config.add_show_tools_partial(:bookmark, component: Blacklight::Document::BookmarkComponent, if: :render_bookmarks_control?)
    config.add_nav_action(:bookmark, partial: 'blacklight/nav/bookmark', if: :render_bookmarks_control?)
    config.add_nav_action(:search_history, partial: 'blacklight/nav/search_history')

    config.add_facet_field 'format_hsim', label: 'Format'
    config.add_facet_field 'author_person_ssim', label: 'Author', limit: 6
    config.add_facet_field 'author_other_ssim', label: 'Organization (as author)', limit: 6
    config.add_facet_field 'topic_ssim', label: 'Topic', limit: 6
    config.add_facet_field 'collection_title_ss', label: 'Collection', limit: 6
    # Whether a document is a parent or one of its text chunks, and whether it has any chunks.
    config.add_facet_field 'doc_type_ssi', label: 'Type'
    config.add_facet_field 'child_count_i', label: 'Text chunks', query: {
      none: { label: 'None', fq: 'child_count_i:1' },
      many: { label: 'Present', fq: 'child_count_i:[2 TO *]' }
    }
    config.add_facet_fields_to_solr_request!

    config.add_index_field 'format_hsim', label: 'Format'
    config.add_index_field 'created', accessor: :publication_date, label: 'Created'
    config.add_index_field 'collection_title_ss', label: 'Collection', link_to_facet: true
    config.add_index_field 'abstracts', accessor: :abstracts, label: 'Abstract',
                                        component: Searchlight::ExpandableMetadataComponent, expandable_lines: 3
    config.add_index_field 'summaries', accessor: :summaries, label: 'Summary',
                                        component: Searchlight::ExpandableMetadataComponent, expandable_lines: 3

    config.add_show_field 'created', accessor: :publication_date, label: 'Created'
    config.add_show_field 'collection_title_ss', label: 'Collection', link_to_facet: true
    config.add_show_field 'abstracts', accessor: :abstracts, label: 'Abstract'
    # An image's only text is the description the vision model wrote of it.
    config.add_show_field 'image_description', label: 'Image description',
                                               component: Searchlight::ChunkTextComponent,
                                               include_in_request: false,
                                               if: ->(_context, _config, document) { document['format_hsim']&.include?('Image') },
                                               values: ->(_config, document, view_context) { view_context.chunk_texts_for(document) }

    config.add_search_field 'all_fields', label: 'All Fields'

    config.add_sort_field 'relevance', sort: 'score desc, creation_date_dtsi desc, title_tesi asc', label: 'relevance'
    config.add_sort_field 'year-desc', sort: 'creation_date_dtsi desc, title_tesi asc', label: 'year'
    config.add_sort_field 'title_tesi asc, creation_date_dtsi desc', label: 'title'

    config.spell_max = 5
    config.autocomplete_enabled = false
  end

  include Searchlight::Catalog
end
