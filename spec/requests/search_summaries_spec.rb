# frozen_string_literal: true

require 'spec_helper'

RSpec.describe 'Search summaries' do
  let(:token) { Searchlight::SearchSummary.token(query: 'frogs', results: [{ 'Title' => 'Frogs of California' }]) }
  let(:document) { SolrDocument.new(title_display_tesi: 'Frogs of California', id: 'bb112zx3193', cocina_ss: cocina_json) }

  let(:cocina_json) do
    {
      externalIdentifier: 'druid:bb112zx3193',
      description: { title: [{ value: 'African clawed frog' }], note: [] }
    }.to_json
  end

  it 'renders the summary above results without calling the AI service during page load' do
    solr_response = Blacklight::Solr::Response.new(
      { 'response' => { 'numFound' => 1, 'start' => 0, 'docs' => [{ id: 'abc', title_display_tesi: 'Frogs', cocina_ss: cocina_json }] } },
      { rows: 10 }, blacklight_config: Searchlight.catalog_controller.blacklight_config
    )
    allow_any_instance_of(Blacklight::Solr::Repository).to receive(:search).and_return(solr_response)
    expect(Searchlight::SearchSummary).not_to receive(:new)

    get '/', params: { q: 'frogs', search_type: 'keyword' }

    expect(response).to have_http_status(:ok)
    expect(response.body).to include('data-controller="ai-summary"')
    expect(response.body.index('data-controller="ai-summary"')).to be < response.body.index('id="sidebar"')
    expect(response.parsed_body.css('article dt').map(&:text).map(&:strip)).not_to include('Summary:')
  end

  it 'renders abstract and summary notes as separate result fields' do
    cocina = {
      externalIdentifier: 'druid:bb112zx3193',
      description: {
        title: [{ value: 'African clawed frog' }],
        note: [{ type: 'abstract', value: 'Abstract text.' }, { type: 'summary', value: 'Summary text.' }]
      }
    }
    solr_response = Blacklight::Solr::Response.new(
      { 'response' => { 'numFound' => 1, 'start' => 0,
                        'docs' => [{ id: 'abc', title_display_tesi: 'Frogs', cocina_ss: cocina.to_json }] } },
      { rows: 10 }, blacklight_config: Searchlight.catalog_controller.blacklight_config
    )
    allow_any_instance_of(Blacklight::Solr::Repository).to receive(:search).and_return(solr_response)

    get '/', params: { q: 'frogs', search_type: 'keyword' }

    fields = response.parsed_body.css('article dl').first
    metadata = fields.css('dt').to_h do |label|
      [label.text.strip, label.xpath('following-sibling::dd[1]').first&.at_css('.expandable-content')&.text&.strip]
    end
    expect(metadata['Abstract:']).to eq('Abstract text.')
    expect(metadata['Summary:']).to eq('Summary text.')
  end

  it 'generates a summary from signed search results' do
    summary = instance_double(Searchlight::SearchSummary, call: 'These results describe frogs.')
    allow(Searchlight::SearchSummary).to receive(:new).and_return(summary)

    post '/search_summary', params: { token: }, as: :json

    expect(response).to have_http_status(:ok)
    expect(response.parsed_body).to eq('summary' => 'These results describe frogs.')
    expect(response.headers['Cache-Control']).to include('no-store')
    expect(Searchlight::SearchSummary).to have_received(:new).with(hash_including('query' => 'frogs'))
  end

  it 'rejects tampered search context without calling the model' do
    expect(Searchlight::SearchSummary).not_to receive(:new)
    post '/search_summary', params: { token: "#{token}tampered" }, as: :json
    expect(response).to have_http_status(:unprocessable_content)
  end

  it 'rejects expired search context' do
    expired_token = Searchlight::SearchSummary.verifier.generate({ query: 'frogs' }, expires_at: 1.minute.ago)
    post '/search_summary', params: { token: expired_token }, as: :json
    expect(response).to have_http_status(:unprocessable_content)
  end

  it 'returns a useful error when the AI service fails' do
    allow(Searchlight::SearchSummary).to receive(:new).and_raise(Searchlight::CompletionRequest::RequestError, 'private service detail')
    post '/search_summary', params: { token: }, as: :json
    expect(response).to have_http_status(:service_unavailable)
    expect(response.parsed_body.fetch('error')).to include('Please try again')
    expect(response.body).not_to include('private service detail')
  end
end
