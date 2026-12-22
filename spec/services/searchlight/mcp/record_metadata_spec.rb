# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Searchlight::Mcp::RecordMetadata do
  subject(:metadata) { described_class.new(document, searchlight_controller.view_context) }

  let(:config) { CatalogController.blacklight_config.deep_copy }
  let(:document) do
    SolrDocument.new(id: 'abc', title_display_tesi: 'Frogs & toads', author_person_ssim: ['Jones, Mary'],
                     author_other_ssim: ['Frog Society'], format_hsim: %w[Text Map], creation_date_dtsi: '1974-03-02T00:00:00Z',
                     collection_title_ss: 'Amphibians', child_count_i: 2, topic_ssim: %w[Ecology Ponds],
                     creator_ssim: ['Smith, Ann'], name_ssi: 'A frog survey')
  end

  before { allow(CatalogController).to receive(:blacklight_config).and_return(config) }

  describe '#fields' do
    it "has the harvester's fields by default" do
      expect(metadata.fields).to eq(authors: ['Jones, Mary', 'Frog Society'], format: 'Text', created: '1974-03-02T00:00:00Z',
                                    collection: 'Amphibians', child_count: 2)
    end

    it 'has the fields the application adds, and not the ones it removes' do
      config.add_chat_field 'topics', field: 'topic_ssim', label: 'Topics'
      config.add_chat_field 'shouted', values: ->(_config, document, _view_context) { document['name_ssi'].upcase }
      config.chat_fields.delete('child_count')

      expect(metadata.fields).to include(topics: %w[Ecology Ponds], shouted: ['A FROG SURVEY'])
      expect(metadata.fields).not_to include(:child_count)
    end

    it 'reads a default field from another Solr field' do
      config.chat_fields.delete('authors')
      config.add_chat_field 'authors', field: 'creator_ssim', label: 'Authors'

      expect(metadata.fields[:authors]).to eq(['Smith, Ann'])
    end

    it 'leaves out fields hidden by their conditions' do
      config.add_chat_field 'topics', field: 'topic_ssim', if: ->(_context, _config, document) { document.id != 'abc' }

      expect(metadata.fields).not_to include(:topics)
    end
  end

  describe '#title' do
    it 'is the configured title field' do
      config.index.title_field = 'name_ssi'

      expect(metadata.title).to eq('A frog survey')
    end

    it 'is not HTML-escaped' do
      expect(metadata.title).to eq('Frogs & toads')
    end

    it 'is the id of a record without a title' do
      expect(described_class.new(SolrDocument.new(id: 'abc'), searchlight_controller.view_context).title).to eq('abc')
    end
  end
end
