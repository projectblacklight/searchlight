# frozen_string_literal: true

module Searchlight
  module Chat
    # The chat page: an optional carried search context, the transcript, and the question form.
    class PageComponent < ViewComponent::Base
      # The searchlight.chat.transcript translations that chat_controller.js uses
      TRANSCRIPT_KEYS = %i[
        arguments assistant context_removed copied copy copy_failed hide_tool_calls interrupted no_answer request_failed
        result result_removed results_remaining searching show_tool_calls streaming_unsupported synthesizing thinking
        unknown_tool untitled_result user
      ].freeze

      # @param search_context [Chat::SearchContext, nil] the search the conversation was started from
      # @param search_params [Hash] the search the page arrived with, whether or not it could be rebuilt
      # @param question [String, nil] a question submitted from the search bar, sent on page load
      def initialize(search_context: nil, search_params: {}, question: nil)
        @search_context = search_context
        @search_params = search_params || {}
        @submitted_question = question
        super()
      end

      attr_reader :search_context, :search_params

      # A suggested question is only prefilled, so arriving here never spends a model call.
      def autostart?
        @submitted_question.present?
      end

      def question
        @submitted_question || search_context&.suggested_question
      end

      # Lets the page explain a search it could not rebuild instead of silently dropping it.
      def search_context_unavailable?
        search_params.present? && search_context.nil?
      end

      def greeting
        return t('searchlight.chat.greeting.default') if search_context.blank?
        return t('searchlight.chat.greeting.zero_results') if search_context.zero_results?
        return t('searchlight.chat.greeting.no_query') if search_context.query.blank?

        t('searchlight.chat.greeting.query', query: search_context.quoted_query)
      end

      # Looked up one key at a time, so a locale missing some of them falls back for only those.
      def transcript_text
        TRANSCRIPT_KEYS.index_with { |key| t("searchlight.chat.transcript.#{key}") }.merge(
          results_carried: t('searchlight.chat.search_context.carried'),
          send: t('searchlight.question_field.submit')
        )
      end
    end
  end
end
