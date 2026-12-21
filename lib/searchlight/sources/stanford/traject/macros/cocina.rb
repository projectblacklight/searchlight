# frozen_string_literal: true

require 'faraday'
require 'json'

module Searchlight
  module Sources
    module Stanford
      # Traject macros for working with data from Cocina models
      module TrajectMacros
        PURL_URL = 'https://purl.stanford.edu'

        # Look up a collection's label on PURL, once per collection per process.
        def self.collection_title(druid)
          @collection_titles ||= {}
          @collection_titles[druid] ||= JSON.parse(Faraday.get("#{PURL_URL}/#{druid}.json").body)['label']
        end

        # Call a method on the record and add result(s) to the accumulator
        def cocina_display(method_name, *, **)
          lambda do |record, accumulator, _context|
            accumulator.concat Array(record.public_cocina.public_send(method_name, *, **))
          end
        end

        # Generate values for the student work facet in Searchworks.
        # It is expected that these values will go to a field analyzed with
        # solr.PathHierarchyTokenizerFactory, so a value like:
        #    "Thesis/Dissertation|Master's|Engineer"
        #  will be indexed as 3 values:
        #    "Thesis/Dissertation|Master's|Engineer"
        #    "Thesis/Dissertation|Master's"
        #    "Thesis/Dissertation"
        def stanford_work_facet
          lambda do |record, accumulator, _context|
            types = record.public_cocina.self_deposit_resource_types.flat_map(&:values)

            if types.include? 'Report'
              accumulator << 'Other student work|Student report'
            elsif types.include? 'Thesis'
              accumulator << 'Thesis/Dissertation'
            end
          end
        end
      end
    end
  end
end
