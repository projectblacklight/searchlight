# frozen_string_literal: true

module Searchlight
  # Renders a show field whose values are chunk texts from the `chunk_texts_for` helper, each as
  # its own paragraphs. Blacklight's rendering pipeline would join them into one sentence.
  #
  #   config.add_show_field 'image_description', label: 'Image description',
  #                         component: Searchlight::ChunkTextComponent, include_in_request: false,
  #                         values: ->(_config, document, view_context) { view_context.chunk_texts_for(document) }
  class ChunkTextComponent < Blacklight::MetadataFieldComponent
    def render_field_values
      @render_field_values ||= Array.wrap(@field.values).map { |text| helpers.simple_format(text) }
    end
  end
end
