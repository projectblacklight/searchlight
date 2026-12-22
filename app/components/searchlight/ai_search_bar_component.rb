# frozen_string_literal: true

module Searchlight
  # The Ask AI form in the search bar, which opens the chat page with the question (and the search in view).
  class AiSearchBarComponent < Blacklight::Component
    # Questions travel in a GET URL before the chat page starts its streaming POST.
    MAX_CHARACTERS = 500

    # Named as in Blacklight::SearchBarComponent: content before the question field, and a replacement for the Send button.
    renders_one :prepend
    renders_one :search_button

    def initialize(q: nil, search_params: {})
      @q = q
      @search_params = search_params || {}
      super()
    end

    attr_reader :q, :search_params

    # Carries the current search through the Search/Ask AI toggle, which submits this form.
    def search_param_fields
      flatten_params('search', search_params)
    end

    private

    def flatten_params(prefix, value)
      case value
      when Hash then value.flat_map { |key, nested| flatten_params("#{prefix}[#{key}]", nested) }
      when Array then value.flat_map { |nested| flatten_params("#{prefix}[]", nested) }
      else [[prefix, value.to_s]]
      end
    end
  end
end
