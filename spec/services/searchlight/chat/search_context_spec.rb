# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Searchlight::Chat::SearchContext do
  let(:documents) do
    3.times.map do |index|
      {
        id: "doc#{index}",
        title_display_tesi: "Interview number #{index}",
        author_person_ssim: ['Jones, Mary', 'Smith, Ann', 'Lee, Sam', 'Dropped, Author'],
        collection_title_ss: 'Stanford Oral History Project',
        creation_date_dtsi: '1974-03-02T00:00:00Z'
      }
    end
  end

  def stub_solr(docs: documents, total: 417)
    response = Blacklight::Solr::Response.new(
      { 'response' => { 'numFound' => total, 'start' => 0, 'docs' => docs } },
      { rows: 20 }, blacklight_config: Searchlight.catalog_controller.blacklight_config
    )
    allow_any_instance_of(Blacklight::Solr::Repository).to receive(:search).and_return(response)
  end

  describe '.from_search_params' do
    it 'carries the query, paging, and the documents on that page' do
      stub_solr
      context = described_class.from_search_params({ q: 'band auditions', page: '2', per_page: '20' }, controller: searchlight_controller)

      expect(context.query).to eq('band auditions')
      expect(context.total).to eq(417)
      expect(context.page).to eq(2)
      expect(context.per_page).to eq(20)
      expect(context.page_size).to eq(3)
      expect(context.first_item).to eq(21)
      expect(context.last_item).to eq(23)
      expect(context).not_to be_zero_results
    end

    it "re-derives the search strategy that CatalogController's before_action would have set" do
      stub_solr
      allow(Searchlight::CatalogSearchClassifier).to receive(:new).with('band auditions')
                                                                  .and_return(instance_double(Searchlight::CatalogSearchClassifier,
                                                                                              call: 'vector'))

      expect(described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller).search_type).to eq('vector')
    end

    it 'bounds the carried documents and reports the page it trimmed' do
      allow(Searchlight.config.chat).to receive(:max_search_context_documents).and_return(2)
      stub_solr

      context = described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller)

      expect(context.documents.length).to eq(2)
      expect(context.page_size).to eq(3)
      expect(context).to be_truncated
    end

    it 'flattens and bounds document metadata for the prompt' do
      stub_solr(docs: [documents.first.merge(title_display_tesi: "A\ntitle\twith  whitespace")])

      document = described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller).documents.first

      expect(document[:title]).to eq('A title with whitespace')
      expect(document[:authors]).to eq(['Jones, Mary', 'Smith, Ann', 'Lee, Sam'])
      expect(document[:collection]).to eq('Stanford Oral History Project')
      expect(document[:date]).to eq('1974')
    end

    it 'builds document URLs identically to the chat tools, so sources dedupe' do
      stub_solr
      controller = searchlight_controller

      carried = described_class.from_search_params({ q: 'band auditions' }, controller:).documents
      expected = controller.solr_document_url('doc0')

      expect(carried.first[:url]).to eq(expected)
    end

    it 'keeps a zero-result search as context rather than discarding it' do
      stub_solr(docs: [], total: 0)
      context = described_class.from_search_params({ q: 'nothing here' }, controller: searchlight_controller)

      expect(context).to be_zero_results
      expect(context.documents).to be_empty
      expect(context.first_item).to eq(0)
    end

    it 'returns nil when there is no search to carry' do
      expect(described_class.from_search_params({}, controller: searchlight_controller)).to be_nil
      expect(described_class.from_search_params(nil, controller: searchlight_controller)).to be_nil
      expect(described_class.from_search_params({ page: '2' }, controller: searchlight_controller)).to be_nil
    end

    it 'returns nil instead of raising when the search cannot run' do
      allow_any_instance_of(Blacklight::Solr::Repository).to receive(:search).and_raise(StandardError, 'solr down')

      expect(described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller)).to be_nil
    end
  end

  describe 'filters' do
    it 'maps active facets to their catalog_search_tool filter keys' do
      stub_solr
      context = described_class.from_search_params(
        { q: 'band', f: { 'collection_title_ss' => ['Stanford Oral History Project'],
                          'author_other_ssim' => ['Stanford Historical Society'] } }, controller: searchlight_controller
      )

      expect(context.filters).to contain_exactly(
        { label: 'Organization (as author)', values: ['Stanford Historical Society'],
          tool_key: 'organization_as_author' },
        { label: 'Collection', values: ['Stanford Oral History Project'], tool_key: 'collection' }
      )
      expect(context.tool_filters).to eq(
        'organization_as_author' => 'Stanford Historical Society',
        'collection' => 'Stanford Oral History Project'
      )
    end

    it 'displays a query facet but does not claim a tool filter for it' do
      stub_solr
      context = described_class.from_search_params({ q: 'band', f: { 'child_count_i' => ['many'] } }, controller: searchlight_controller)

      expect(context.filters).to eq(
        [{ label: 'Text chunks', values: ['Present'], tool_key: nil }]
      )
      expect(context.tool_filters).to be_empty
    end

    it 'sends only the first value of a multi-select facet, which is all the tool accepts' do
      stub_solr
      context = described_class.from_search_params({ q: 'band', f: { 'topic_ssim' => %w[Music Sports] } }, controller: searchlight_controller)

      expect(context.filters.first[:values]).to eq(%w[Music Sports])
      expect(context.tool_filters).to eq('topic' => 'Music')
    end
  end

  describe 'tokens' do
    it 'round-trips the carried context' do
      stub_solr
      original = described_class.from_search_params({ q: 'band auditions', page: '2' }, controller: searchlight_controller)

      restored = described_class.from_token(original.token, controller: searchlight_controller)

      expect(restored.query).to eq('band auditions')
      expect(restored.page).to eq(2)
      expect(restored.total).to eq(417)
      expect(restored.documents).to eq(original.documents)
      expect(restored.tool_filters).to eq(original.tool_filters)
    end

    it 'refuses a missing, tampered, or expired token without raising' do
      stub_solr
      token = described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller).token

      expect(described_class.from_token(nil, controller: searchlight_controller)).to be_nil
      expect(described_class.from_token('', controller: searchlight_controller)).to be_nil
      expect(described_class.from_token("#{token}tampered", controller: searchlight_controller)).to be_nil
      expect(described_class.from_token(described_class.verifier.generate({ version: 1 }, expires_at: 1.minute.ago), controller: searchlight_controller))
        .to be_nil
    end

    it 'refuses a validly signed payload from another version' do
      expect(described_class.from_token(described_class.verifier.generate({ version: 99 }), controller: searchlight_controller)).to be_nil
    end
  end

  describe 'results the user selected' do
    it 'carries only the selected documents, in page order rather than click order' do
      stub_solr
      context = described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller, selected_ids: %w[doc2 doc0])

      expect(context.documents.pluck(:id)).to eq(%w[doc0 doc2])
      expect(context.selected_count).to eq(2)
      expect(described_class.from_token(context.token, controller: searchlight_controller).selected_count).to eq(2)
    end

    it 'falls back to the whole page when no selected id is on it' do
      stub_solr
      context = described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller, selected_ids: ['doc9', 42])

      expect(context.documents.length).to eq(3)
      expect(context).not_to be_selected
    end
  end

  describe 'results the user removed' do
    def restored(excluded_ids)
      stub_solr
      described_class.from_token(
        described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller).token, controller: searchlight_controller, excluded_ids:
      )
    end

    it 'drops the named documents from the carried page' do
      context = restored(['doc1'])

      expect(context.documents.pluck(:id)).to eq(%w[doc0 doc2])
      expect(context.carried_documents.length).to eq(3)
      expect(context.removed_count).to eq(1)
    end

    it 'keeps the removed documents out of the citation seed' do
      expect(restored(%w[doc0 doc2]).seed_sources).to eq(
        results: [{ title: 'Interview number 1', url: 'http://test.host/catalog/doc1' }]
      )
    end

    # A removal is the user editing the context, not us running out of room.
    it 'does not read a removal as the carry having been truncated' do
      context = restored(['doc1'])

      expect(context).not_to be_truncated
      expect(context.page_size).to eq(3)
    end

    it 'ignores ids that were never carried, and non-string junk' do
      context = restored(['doc9', 42, { 'id' => 'doc0' }, nil])

      expect(context.documents.length).to eq(3)
      expect(context.removed_count).to eq(0)
    end

    it 'treats a missing exclusion list as nothing removed' do
      expect(restored(nil).documents.length).to eq(3)
      expect(restored(nil).removed_count).to eq(0)
    end
  end

  describe '#seed_sources' do
    it 'exposes carried documents in the shape SourceCollection accepts' do
      stub_solr(docs: [documents.first])
      context = described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller)

      expect(context.seed_sources).to eq(
        results: [{ title: 'Interview number 0', url: 'http://test.host/catalog/doc0' }]
      )
    end
  end

  describe '#suggested_question' do
    it "names the query so the prefilled question reads like the user's own" do
      stub_solr
      context = described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller)

      expect(context.suggested_question).to eq('What can these results tell me about "band auditions"?')
    end

    it 'falls back to a generic question for a facet-only browse' do
      stub_solr
      context = described_class.from_search_params({ f: { 'topic_ssim' => ['Music'] } }, controller: searchlight_controller)

      expect(context.suggested_question).to eq('What is in these results?')
    end

    it 'points at the topic rather than absent results when the search found nothing' do
      stub_solr(docs: [], total: 0)
      context = described_class.from_search_params({ q: 'band auditions' }, controller: searchlight_controller)

      expect(context.suggested_question).to eq('What can you find about "band auditions"?')
    end

    it 'does not double the quotes on a quoted-phrase search' do
      stub_solr
      context = described_class.from_search_params({ q: '"band auditions"' }, controller: searchlight_controller)

      expect(context.suggested_question).to eq('What can these results tell me about "band auditions"?')
    end
  end
end
