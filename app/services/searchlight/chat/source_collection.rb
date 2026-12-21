# frozen_string_literal: true

require 'json'

module Searchlight
  module Chat
    # Collects, deduplicates, and bounds sources returned by chat tools.
    class SourceCollection
      Selection = Data.define(:sources, :emitted_sources, :truncated) do
        def truncated?
          truncated
        end
      end

      LIMIT_MESSAGE = 'Your query returned more research than can be displayed at once. ' \
                      'Some sources were omitted from the source list; the answer uses the retrieved evidence.'

      # The target of a Markdown link, written bare or in angle brackets
      MARKDOWN_LINK_TARGET = /\[[^\]\n]+\]\((?:<([^>\n]+)>|([^)\s]+))\)/

      def initialize
        @sources = []
        # Documents carried in from a results page. Kept apart from @sources so they can be cited
        # as verified links without displacing genuinely retrieved sources.
        @seeded = []
      end

      # Only results that carry evidence become sources. A catalog result with no matched chunks
      # was found from its metadata alone, as are restricted records that an anonymous user cannot
      # read any chunks of, so citing it would point at text the answer never drew on.
      def add(content)
        collect(content, @sources, require_evidence: true)
      end

      def seed(content)
        collect(content, @seeded)
      end

      def for_answer(answer)
        linked_paths = linked_paths(answer)
        cited_sources = (@sources + @seeded).select do |source|
          answer.include?(source.fetch(:title)) || linked_paths.include?(URI(source.fetch(:url)).path)
        end

        # The floor draws from retrieved sources only, so a seeded document reaches the browser
        # only when the answer actually cites it.
        sources = (cited_sources + @sources.first(10)).uniq { |source| source.fetch(:url) }
        emitted_sources = bounded_sources(sources)
        Selection.new(sources:, emitted_sources:, truncated: emitted_sources.length < sources.length)
      end

      private

      # The paths the answer's Markdown links point at. The model may link a source by its absolute
      # URL or by its path alone.
      def linked_paths(answer)
        answer.scan(MARKDOWN_LINK_TARGET).flatten.compact.filter_map do |target|
          URI(target).path
        rescue URI::InvalidURIError
          nil
        end
      end

      def collect(content, into, require_evidence: false)
        return unless content.is_a?(Hash)

        content = content.deep_symbolize_keys
        candidates = Array(content[:results]).map do |result|
          { title: result[:title], url: result[:url], chunks: Array(result[:matched_chunks]) }
        end
        candidates.concat(
          (Array(content[:passages]) + Array(content[:broad_passages])).map do |passage|
            { title: passage[:document_title] || passage[:document_id], url: passage[:url], chunks: [passage] }
          end
        )
        if content[:document_id] && content[:url]
          candidates << { title: content[:title], url: content[:url], chunks: Array(content[:chunks]) }
        end

        candidates.select! { |candidate| candidate[:chunks].any? } if require_evidence
        candidates.each { |candidate| add_candidate(candidate, into) }
      end

      # A source's citations are the page links the tools gave for its passages: with the source's own
      # URL, the links an answer may cite it by.
      def add_candidate(candidate, into)
        return if candidate[:title].blank? || candidate[:url].blank?

        citations = candidate[:chunks].filter_map { |chunk| chunk.dig(:citation, :url) }
        source = promote(candidate[:url], into) || into.find { |existing| existing[:url] == candidate[:url] }
        unless source
          source = { title: candidate[:title], url: candidate[:url] }
          into << source
        end
        source[:citations] = (Array(source[:citations]) + citations).uniq if citations.any?
      end

      # A seeded document a tool later returns was genuinely retrieved, so move it across tiers.
      def promote(url, into)
        return nil unless into.equal?(@sources)

        seeded_source = @seeded.find { |source| source[:url] == url }
        return nil if seeded_source.nil?

        @seeded.delete(seeded_source)
        @sources << seeded_source
        seeded_source
      end

      def bounded_sources(sources)
        emitted_sources = []
        emitted_characters = 0
        sources.each do |source|
          break if emitted_sources.length >= Searchlight.config.chat.max_sources

          source_characters = JSON.generate(source).bytesize
          if emitted_sources.any? &&
             emitted_characters + source_characters > Searchlight.config.chat.max_source_event_characters
            break
          end

          emitted_sources << source
          emitted_characters += source_characters
        end
        emitted_sources
      end
    end
  end
end
