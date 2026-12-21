# frozen_string_literal: true

module Searchlight
  module Chat
    # The chat page's question form.
    class FormComponent < ViewComponent::Base
      def initialize(question:, search_context: nil)
        @question = question
        @search_context = search_context
        super()
      end

      attr_reader :question, :search_context

      def max_characters
        Searchlight.config.chat.max_message_characters
      end
    end
  end
end
