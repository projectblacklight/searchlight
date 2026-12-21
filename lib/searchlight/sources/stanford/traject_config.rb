# frozen_string_literal: true

# Traject configuration that maps a Stanford Digital Repository Cocina record
# to the Solr fields Searchlight indexes. The harvester's Stanford source runs
# it with `bundle exec traject -c traject_config.rb`, reading every JSON file in
# TRAJECT_INPUT_DIR and writing one JSON document per record to stdout.
#
# This is plain Ruby run by the traject CLI, not code loaded by Rails.

require 'faraday'
require 'json'
require_relative 'traject/json_directory_reader'
require_relative 'traject/macros/cocina'

extend Searchlight::Sources::Stanford::TrajectMacros

settings do
  provide 'writer_class_name', 'Traject::JsonWriter'
  provide 'reader_class_name', 'Searchlight::Sources::Stanford::JsonDirectoryReader'
end

# id is always the druid for SDR items
to_field 'id', cocina_display(:bare_druid)

# index the parts of the cocina record needed for display: description,
# identification (for DOIs), and access (for URLs, related resources, etc.)
to_field 'cocina_ss' do |record, accumulator|
  accumulator << record.public_cocina.cocina_doc.slice('description', 'identification', 'access').to_json
end

# flattened text of all nodes in the record for searching
to_field 'all_search_tesi', cocina_display(:text)

##
# Title Fields
to_field 'title_display_tesi', cocina_display(:display_title), default('[Untitled]')

##
# Author Fields
to_field 'author_person_ssim', cocina_display(:person_contributor_names, with_date: true)
to_field 'author_other_ssim', cocina_display(:impersonal_contributor_names)

##
# Subject Fields
to_field 'topic_ssim', cocina_display(:subject_topics_other)
to_field 'geographic_ssim', cocina_display(:subject_places)
to_field 'era_ssim', cocina_display(:subject_temporal)

##
# Publication Fields
to_field 'pub_year_isim', cocina_display(:pub_year_ints)

##
# Form fields
to_field 'genre_ssim', cocina_display(:genres_search)
to_field 'format_hsim', cocina_display(:searchworks_resource_types)
to_field 'language_ssim', cocina_display(:searchworks_language_names)
to_field 'stanford_work_facet_hsim', stanford_work_facet

to_field 'collection_id_ss' do |record, accumulator|
  accumulator.concat record.public_cocina.containing_collections
end

to_field 'collection_title_ss' do |record, accumulator|
  accumulator.concat(record.public_cocina.containing_collections.map do |collection|
    Searchlight::Sources::Stanford::TrajectMacros.collection_title(collection)
  end)
end
