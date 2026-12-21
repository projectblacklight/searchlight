# frozen_string_literal: true

require 'spec_helper'

RSpec.describe SolrDocument do
  subject(:document) { described_class.new(id: 'bb112zx3193', 'cocina_ss' => cocina_json) }

  let(:cocina_json) do
    {
      externalIdentifier: 'druid:bb112zx3193',
      description: { title: [{ value: 'Bugatti Type 51A' }], note: [] }
    }.to_json
  end

  describe '#cocina_display' do
    it 'returns an initialized Cocina record' do
      expect(document.cocina_display).to be_a(CocinaDisplay::CocinaRecord)
      expect(document.cocina_display.display_title).to eq 'Bugatti Type 51A'
      expect(document.cocina_display.druid).to eq 'druid:bb112zx3193'
    end

    it 'memoizes the record' do
      expect(document.cocina_display).to equal document.cocina_display
    end

    context 'when the field is multi-valued' do
      subject(:document) { described_class.new(id: 'bb112zx3193', 'cocina_ss' => [cocina_json]) }

      it 'uses the first value' do
        expect(document.cocina_display.display_title).to eq 'Bugatti Type 51A'
      end
    end

    context 'when the document has no Cocina' do
      let(:cocina_json) { nil }

      it { expect(document.cocina_display).to be_nil }
    end
  end

  describe '#publication_date' do
    let(:cocina_json) do
      {
        externalIdentifier: 'druid:bb112zx3193',
        description: {
          title: [{ value: 'Bugatti Type 51A' }],
          event: [{ type: 'publication', date: [{ value: '1957', encoding: { code: 'w3cdtf' } }] }]
        }
      }.to_json
    end

    it 'returns the publication date' do
      expect(document.publication_date).to eq '1957'
    end

    context 'when there is only a creation date' do
      let(:cocina_json) do
        {
          externalIdentifier: 'druid:bb112zx3193',
          description: {
            title: [{ value: 'Bugatti Type 51A' }],
            event: [{ type: 'creation', date: [{ value: '1887', encoding: { code: 'w3cdtf' } }] }]
          }
        }.to_json
      end

      it 'falls back to the creation date' do
        expect(document.publication_date).to eq '1887'
      end
    end
  end

  describe '#abstracts and #summaries' do
    let(:cocina_json) do
      {
        externalIdentifier: 'druid:bb112zx3193',
        description: {
          title: [{ value: 'Bugatti Type 51A' }],
          note: [
            { type: 'abstract', value: 'An abstract.' },
            { type: 'summary', value: 'A summary.' },
            { type: 'scope and content', value: 'Scope and content.' }
          ]
        }
      }.to_json
    end

    it 'keeps summary notes separate from other abstract-like notes' do
      expect(document.abstracts).to eq(['An abstract.', 'Scope and content.'])
      expect(document.summaries).to eq(['A summary.'])
    end
  end
end
