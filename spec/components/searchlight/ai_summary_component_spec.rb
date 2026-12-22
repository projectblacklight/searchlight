# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Searchlight::AiSummaryComponent, type: :component do
  let(:cocina) do
    {
      description: {
        title: [{ value: 'Frogs' }],
        note: [{ type: 'abstract', value: 'A survey of California frogs.' },
               { type: 'abstract', displayLabel: 'Summary', value: 'A summary.' }]
      }
    }.to_json
  end
  let(:document) do
    SolrDocument.new(id: 'abc', title_display_tesi: 'Frogs', collection_title_ss: 'Amphibians', cocina_ss: cocina,
                     topic_ssim: ['Ecology'], genre_ssim: ['Survey'])
  end

  def summary_context
    output = with_controller_class(CatalogController) do
      yield vc_test_controller.blacklight_config if block_given?
      render_inline(described_class.new(query: 'frogs', documents: [document]))
    end
    Searchlight::SearchSummary.verifier.verify(output.at_css('[data-controller="ai-summary"]')['data-ai-summary-token-value'])
  end

  it 'gives the summary the metadata displayed for each result, labeled as on the page' do
    result = summary_context['results'].first

    expect(result).to include('Title' => ['Frogs'], 'Collection' => ['Amphibians'],
                              'Abstract' => ['A survey of California frogs.'], 'Summary' => ['A summary.'])
    expect(result.keys).not_to include('Matching text')
  end

  it 'leaves out displayed fields configured with summarize: false' do
    result = summary_context { |config| config.index_fields['collection_title_ss'].summarize = false }['results'].first

    expect(result).to include('Title' => ['Frogs'], 'Abstract' => ['A survey of California frogs.'])
    expect(result.keys).not_to include('Collection')
  end

  it 'includes fields that are not displayed when configured with summarize: true' do
    result = summary_context do |config|
      config.add_index_field 'topic_ssim', label: 'Topic', if: false, summarize: true
      config.add_index_field 'genre_ssim', label: 'Genre', if: false
    end['results'].first

    expect(result).to include('Topic' => ['Ecology'], 'Collection' => ['Amphibians'])
    expect(result.keys).not_to include('Genre')
  end

  it 'says how many results it summarizes' do
    output = with_controller_class(CatalogController) do
      render_inline(described_class.new(query: 'frogs', documents: [document, document]))
    end

    expect(output.text).to include('AI-generated summary of the 2 results on this page')
  end
end
