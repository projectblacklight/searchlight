# frozen_string_literal: true

# The metadata the chat and the MCP tools get for each record, configured like Blacklight's other fields:
#
#   config.add_chat_field 'topics', field: 'topic_ssim', label: 'Topics'
#   config.chat_fields.delete('child_count')
#
# A field's key is its key in the MCP tools' structured output. The defaults are the harvester's fields.
Blacklight::Configuration.class_eval do
  define_field_access :chat_field

  authors = lambda do |_config, document, _view_context|
    %w[author_person_ssim author_other_ssim].flat_map { |field| Array(document[field]) }
  end

  [
    { key: 'authors', label: 'Authors', values: authors },
    { key: 'format', label: 'Format', field: 'format_hsim' },
    { key: 'created', label: 'Created', field: 'creation_date_dtsi' },
    { key: 'collection', label: 'Collection', field: 'collection_title_ss' },
    { key: 'child_count', label: 'Child count', field: 'child_count_i' }
  ].each do |options|
    default_values[:chat_fields][options[:key]] = Blacklight::Configuration::Field.new(options).normalize!
  end
end
