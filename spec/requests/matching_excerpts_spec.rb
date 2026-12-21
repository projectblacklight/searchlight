# frozen_string_literal: true

require 'spec_helper'

RSpec.describe 'Matching excerpts' do
  # Title-like queries classify as keyword searches, which keeps LiteLLM out of the request.
  let(:query) { 'Water Rights' }
  let(:ids) { %w[bb191qg8085 bb205zt9580] }
  let(:documents) do
    Blacklight::Solr::Response.new(
      { 'response' => { 'numFound' => 2, 'start' => 0, 'docs' => [
        { 'id' => 'bb191qg8085', 'doc_type_ssi' => 'parent', 'title_tsim' => ['Water Rights'] },
        { 'id' => 'bb205zt9580', 'doc_type_ssi' => 'parent', 'title_tsim' => ['Riparian Law'] }
      ] } },
      {}, blacklight_config: Searchlight.catalog_controller.blacklight_config, document_model: SolrDocument
    )
  end
  let(:excerpts) do
    {
      'bb191qg8085' => [{ chunk_id: 'bb191qg8085_report_pdf_c4', filename: 'report.pdf', page: '12',
                          snippet: 'the <mark>water</mark> <script>alert(1)</script> rights' }]
    }
  end
  let(:service) { instance_double(Searchlight::MatchingExcerpts, call: excerpts) }

  def streams
    Nokogiri::HTML.fragment(response.body).css('turbo-stream')
  end

  before do
    allow_any_instance_of(Blacklight::Solr::Repository).to receive(:search).and_return(documents)
    allow(Searchlight::MatchingExcerpts).to receive(:new).and_return(service)
    allow(Searchlight::Embedding).to receive(:query_embedding)
  end

  it 'fills in the placeholder of each result that has matching text and removes the rest' do
    # Turbo frame requests accept HTML; the stream content type is what makes Turbo apply it.
    get matching_excerpts_path(q: query, ids: ids), headers: { 'Accept' => 'text/html', 'Turbo-Frame' => 'matching-excerpts' }

    expect(response.media_type).to eq('text/vnd.turbo-stream.html')
    expect(streams.map { |stream| [stream['action'], stream['target']] }).to eq([
                                                                                  %w[remove matching-excerpts-label-bb191qg8085],
                                                                                  %w[replace matching-excerpts-slot-bb191qg8085],
                                                                                  %w[remove matching-excerpts-label-bb205zt9580],
                                                                                  %w[remove matching-excerpts-slot-bb205zt9580]
                                                                                ])

    field = streams.find { |stream| stream['action'] == 'replace' }.at_css('template')
    expect(field.at_css('dt').text.strip).to eq('Matching text:')
    expect(field.css('.matching-excerpt mark').map(&:text)).to eq(%w[water])
    expect(field.css('script')).to be_empty
    expect(field.at_css('.matching-excerpt-source a')['href'])
      .to eq('/catalog/bb191qg8085?filename=report.pdf&page=12')
  end

  it 'searches as the results page did, without embedding a keyword query' do
    get matching_excerpts_path(q: query, ids: ids)

    expect(Searchlight::MatchingExcerpts).to have_received(:new)
      .with(documents: documents.documents, query: query, search_type: 'keyword', embedding: nil)
    expect(documents.documents.map(&:id)).to eq(ids)
    expect(Searchlight::Embedding).not_to have_received(:query_embedding)
  end

  it 'reuses the cached query embedding for semantic searches' do
    embedding = Array.new(Searchlight.config.llm.embedding_dimensions, 0.01)
    allow(Searchlight::Embedding).to receive(:query_embedding).and_return(embedding)

    get matching_excerpts_path(q: 'frogs', ids: ids)

    expect(Searchlight::Embedding).to have_received(:query_embedding).with('frogs')
    expect(Searchlight::MatchingExcerpts).to have_received(:new).with(hash_including(search_type: 'hybrid', embedding: embedding))
  end

  it 'still finds keyword excerpts when the embedding is unavailable' do
    allow(Searchlight::Embedding).to receive(:query_embedding).and_raise('LiteLLM is down')

    get matching_excerpts_path(q: 'frogs', ids: ids)

    expect(response).to have_http_status(:success)
    expect(Searchlight::MatchingExcerpts).to have_received(:new).with(hash_including(search_type: 'hybrid', embedding: nil))
  end

  it 'removes every placeholder when nothing matched' do
    allow(service).to receive(:call).and_return({})

    get matching_excerpts_path(q: query, ids: ids)

    expect(streams.pluck('action')).to eq(%w[remove remove remove remove])
  end

  it 'removes the placeholders rather than leave them loading when the lookup fails' do
    allow_any_instance_of(Blacklight::Solr::Repository).to receive(:search).and_raise(Blacklight::Exceptions::InvalidRequest)

    get matching_excerpts_path(q: query, ids: ids)

    expect(response).to have_http_status(:success)
    expect(streams.map { |stream| [stream['action'], stream['target']] }).to eq([
                                                                                  %w[remove matching-excerpts-label-bb191qg8085], %w[remove matching-excerpts-slot-bb191qg8085],
                                                                                  %w[remove matching-excerpts-label-bb205zt9580], %w[remove matching-excerpts-slot-bb205zt9580]
                                                                                ])
  end

  context 'when a matching chunk of a result is restricted' do
    let(:excerpts) do
      {
        'bb191qg8085' => [
          { chunk_id: 'bb191qg8085_report_pdf_c4', snippet: 'public <mark>water</mark> rights', public: true },
          { chunk_id: 'bb191qg8085_thesis_pdf_c2', snippet: 'secret <mark>water</mark> rights', public: false }
        ]
      }
    end

    it 'prompts an anonymous user to log in instead of showing its excerpts' do
      offer_login
      get matching_excerpts_path(q: query, ids: ids), headers: { 'Referer' => 'http://www.example.com/results' }

      field = streams.find { |stream| stream['action'] == 'replace' }.at_css('template')
      expect(field.at_css('.matching-excerpts-restricted').text).to include('restricted access')
      expect(field.at_css('.matching-excerpts-restricted a')['href'])
        .to eq("/login?#{{ return_to: 'http://www.example.com/results' }.to_query}")
      expect(field.css('.matching-excerpt')).to be_empty
      expect(response.body).not_to include('water')
    end

    it 'shows its excerpts to a logged in user' do
      sign_in
      get matching_excerpts_path(q: query, ids: ids)

      field = streams.find { |stream| stream['action'] == 'replace' }.at_css('template')
      expect(field.css('.matching-excerpt').length).to eq(2)
      expect(field.css('.matching-excerpts-restricted')).to be_empty
    end
  end

  # Results are always parents, but the ids come from the URL, so a restricted chunk can be asked
  # for directly.
  context 'when a restricted chunk is requested directly' do
    let(:ids) { %w[bb191qg8085_thesis_pdf_c2] }
    let(:documents) do
      Blacklight::Solr::Response.new(
        { 'response' => { 'numFound' => 1, 'start' => 0, 'docs' => [
          { 'id' => 'bb191qg8085_thesis_pdf_c2', 'doc_type_ssi' => 'child', 'chunk_text_tesi' => 'secret water rights',
            'filename_ss' => 'thesis.pdf', 'chunk_index_i' => 2, 'public_bsi' => false }
        ] } },
        {}, blacklight_config: Searchlight.catalog_controller.blacklight_config, document_model: SolrDocument
      )
    end

    before { allow(Searchlight::MatchingExcerpts).to receive(:new).and_call_original }

    it 'prompts an anonymous user to log in instead of showing its text' do
      get matching_excerpts_path(q: query, ids: ids)

      expect(streams.find { |stream| stream['action'] == 'replace' }.at_css('.matching-excerpts-restricted')).to be_present
      expect(response.body).not_to include('secret')
    end

    it 'shows its text to a logged in user' do
      sign_in
      get matching_excerpts_path(q: query, ids: ids)

      expect(response.body).to include('secret water rights')
    end
  end

  it 'removes the placeholder of a result that is no longer in the index' do
    get matching_excerpts_path(q: query, ids: ids + ['zz999zz9999'])

    expect(streams.to_a.last(2).map { |stream| [stream['action'], stream['target']] }).to eq([
                                                                                               %w[remove
                                                                                                  matching-excerpts-label-zz999zz9999], %w[remove matching-excerpts-slot-zz999zz9999]
                                                                                             ])
  end
end
