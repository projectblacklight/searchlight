# frozen_string_literal: true

module Searchlight
  module Sources
    module Stanford
      # Mixed into SolrDocument for an index built with the Stanford source, whose parent documents
      # carry their Cocina metadata in cocina_ss. Requires the cocina_display gem, which is loaded
      # the first time it is needed, so applications using other sources need not install it.
      #
      # Use the methods as field accessors in CatalogController, e.g.
      #   config.add_index_field 'created', accessor: :publication_date, label: 'Created'
      module Document
        extend ActiveSupport::Concern

        SUMMARY_LABEL = /\ASummary\b/i

        # @return [CocinaDisplay::CocinaRecord, nil] nil if the document has no Cocina (a chunk)
        def cocina_display
          return @cocina_display if defined?(@cocina_display)

          cocina_json = Array.wrap(self['cocina_ss']).first
          @cocina_display = if cocina_json.present?
                              require 'cocina_display'
                              CocinaDisplay::CocinaRecord.from_json(cocina_json)
                            end
        end

        def publication_date
          cocina_display&.pub_date_str
        end

        def abstracts
          abstract_notes.reject { |note| note.label.match?(SUMMARY_LABEL) }.flat_map(&:values)
        end

        def summaries
          abstract_notes.select { |note| note.label.match?(SUMMARY_LABEL) }.flat_map(&:values)
        end

        private

        def abstract_notes
          cocina_display&.abstract_display_data || []
        end
      end
    end
  end
end
