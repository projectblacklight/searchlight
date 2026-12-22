# frozen_string_literal: true

module Searchlight
  # Renders the text chunks that caused a search result to match, inside the normal Blacklight
  # metadata list alongside Title/Format/Created/Collection/Abstract.
  #
  # The values here are Hashes supplied by the `matching_excerpts_for` helper rather than Solr
  # strings, so this reads `@field.values` directly instead of `@field.render`: the usual
  # rendering pipeline would run them through `to_sentence` and wrap them in microdata.
  #
  # The results page renders it with the PENDING value, as a label and skeleton; the excerpts
  # themselves are rendered in their place by MatchingExcerptsController, which gives a result whose
  # excerpts include a restricted chunk the RESTRICTED value for an anonymous user instead, rendering
  # a prompt to log in.
  #
  #   config.add_index_field "matching_excerpts", label: "Matching text",
  #                          component: MatchingExcerptsComponent, expandable_lines: 6,
  #                          values: ->(_config, document, view_context) {
  #                            view_context.try(:matching_excerpts_for, document)
  #                          }
  class MatchingExcerptsComponent < Blacklight::MetadataFieldComponent
    DEFAULT_LINES = 6
    PENDING = :pending
    RESTRICTED = :restricted

    # The id of the placeholder <dd> that the asynchronously loaded excerpts replace.
    def self.slot_id(document)
      "matching-excerpts-slot-#{document.id.to_s.parameterize}"
    end

    # The id of the placeholder's "Matching text:" <dt>.
    def self.label_id(document)
      "matching-excerpts-label-#{document.id.to_s.parameterize}"
    end

    # Raw excerpt hashes, bypassing Blacklight::Rendering::Pipeline.
    def render_field_values
      @render_field_values ||= Array.wrap(@field.values)
    end

    private

    # Blacklight's class for the field's <dt> and <dd>
    def field_class
      "blacklight-#{@field.key.parameterize}"
    end

    def pending?
      render_field_values == [PENDING]
    end

    def restricted?
      render_field_values == [RESTRICTED]
    end

    alias excerpts render_field_values

    # One expandable region per result; document ids are unique within a result set.
    def content_id
      "matching-excerpts-#{@field.document.id.to_s.parameterize}"
    end

    def clamp_lines
      @field.field_config.expandable_lines || DEFAULT_LINES
    end

    # "Similar in meaning · report.pdf · page 12": why the excerpt matched, then where it is from.
    def source_line(excerpt)
      parts = [match_label(excerpt), provenance(excerpt)].compact_blank
      safe_join(parts, ' · ') if parts.any?
    end

    # Why the excerpt matched, from MatchingExcerpts#match_type. Without it, the marks on a passage
    # found by its meaning would suggest it was found by the few words it shares with the query.
    def match_label(excerpt)
      match = excerpt[:match]
      tag.span(t("searchlight.matching_excerpts.match.#{match}"), class: 'matching-excerpt-match') if match
    end

    # "report.pdf · page 12", omitting whatever the index could not supply. The chunk index is an
    # indexing detail with no meaning to users, so it is not shown.
    def provenance(excerpt)
      location = [
        excerpt[:filename],
        (t('searchlight.matching_excerpts.page', page: excerpt[:page]) if excerpt[:page].present?)
      ].compact_blank.join(' · ')
      location.present? ? link_to(location, record_path(excerpt)) : location
    end

    # Links to the record's page here, opening its viewer at the excerpt's file and page, the same way
    # chat citations do (chat_controller.js#citationUrl): DocumentComponent passes both on to the embed.
    def record_path(excerpt)
      page = excerpt[:page].to_s
      page_number = (page.to_i if page.match?(/\A\d+\z/) && page.to_i.positive?)
      helpers.solr_document_path(record_id, { filename: excerpt[:filename].presence, page: page_number }.compact)
    end

    # Child chunks surfaced as results carry ids like "bb191qg8085_report_pdf_c4".
    def record_id
      @field.document.id.to_s.split('_', 2).first
    end

    # Visually hidden suffix distinguishing this toggle from the ~19 others on the page.
    def toggle_description
      title = helpers.document_presenter(@field.document).heading.presence || t('searchlight.matching_excerpts.this_result')
      " #{t('searchlight.matching_excerpts.toggle_description', title:)}"
    end
  end
end
