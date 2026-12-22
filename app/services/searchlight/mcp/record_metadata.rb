# frozen_string_literal: true

module Searchlight
  module Mcp
    # The title and configured chat fields of a catalog record, as the tools return them.
    class RecordMetadata
      # Clients rely on the types of the default fields. Any other field is a list of strings.
      SCHEMAS = {
        'format' => { type: 'string' },
        'created' => { type: 'string' },
        'collection' => { type: 'string' },
        'child_count' => { type: 'integer', minimum: 0 }
      }.freeze
      LIST_SCHEMA = { type: 'array', items: { type: 'string' } }.freeze

      class << self
        # @return [Hash<Symbol, Hash>] the JSON schema of each chat field
        def schema
          chat_fields.to_h { |key, _config| [key.to_sym, SCHEMAS.fetch(key, LIST_SCHEMA)] }
        end

        # @param result [Hash] a search result that includes #fields
        # @return [Array<String>] a labeled line of text for each chat field the result has
        def lines(result)
          chat_fields.filter_map do |key, config|
            values = Array(result[key.to_sym])
            "#{config.display_label}: #{values.join(', ')}" if values.any?
          end
        end

        private

        def chat_fields
          Searchlight.catalog_controller.blacklight_config.chat_fields
        end
      end

      def initialize(document, view_context)
        @document = document
        @view_context = view_context
        @config = Searchlight.catalog_controller.blacklight_config
      end

      # @return [String] the record's title, or like the results page, its id when it has none
      def title
        title_fields.lazy.filter_map { |field| values(field).first }.first || @document.id
      end

      # @return [Hash<Symbol, Object>] the values of the chat fields the record has
      def fields
        @config.chat_fields.each_with_object({}) do |(key, field), fields|
          next unless @view_context.should_render_field?(field, @document)

          values = values(field)
          fields[key.to_sym] = cast(key, values) if values.any?
        end
      end

      private

      def title_fields
        Array.wrap(@config.index.title_field).map do |field|
          next field if field.is_a?(Blacklight::Configuration::Field)

          @config.index_fields.fetch(field) { Blacklight::Configuration::NullDisplayField.new(field) }
        end
      end

      def values(field)
        Blacklight::FieldPresenter.new(@view_context, @document, field).values.map(&:to_s).compact_blank
      end

      def cast(key, values)
        case SCHEMAS.dig(key, :type)
        when 'string' then values.first
        when 'integer' then Integer(values.first)
        else values
        end
      end
    end
  end
end
