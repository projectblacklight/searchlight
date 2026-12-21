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
  let(:document) { SolrDocument.new(id: 'abc', title_display_tesi: 'Frogs', collection_title_ss: 'Amphibians', cocina_ss: cocina) }

  def summary_context
    output = with_controller_class(CatalogController) do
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

  it 'says how many results it summarizes' do
    output = with_controller_class(CatalogController) do
      render_inline(described_class.new(query: 'frogs', documents: [document, document]))
    end

    expect(output.text).to include('AI-generated summary of the 2 results on this page')
  end
end
