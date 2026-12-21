# frozen_string_literal: true

require 'spec_helper'

# The MCP tools against Solr seeded with spec/fixtures/solr_documents.json.
RSpec.describe 'MCP tools against the index' do
  before { stub_query_embedding }

  def call_tool(name, arguments)
    body = {
      jsonrpc: '2.0', id: '1', method: 'tools/call',
      params: {
        name:, arguments:,
        _meta: {
          'io.modelcontextprotocol/protocolVersion': '2026-07-28',
          'io.modelcontextprotocol/clientInfo': { name: 'searchlight-spec', version: '1.0.0' },
          'io.modelcontextprotocol/clientCapabilities': {}
        }
      }
    }
    post '/mcp', params: body.to_json, headers: {
      'Content-Type' => 'application/json', 'Accept' => 'application/json, text/event-stream', 'Host' => 'localhost',
      'MCP-Protocol-Version' => '2026-07-28', 'Mcp-Method' => 'tools/call', 'Mcp-Name' => name
    }
    response.parsed_body.dig('result', 'structuredContent')
  end

  it 'searches the catalog by keyword' do
    result = call_tool('catalog_search_tool', { query: 'halftime', search_type: 'keyword' })

    expect(result['results'].pluck('title')).to eq(['Oral history interview with a marching band member'])
    expect(result['results'].first).to include('collection' => 'Oral History Collection', 'format' => 'Text')
  end

  it 'searches the catalog with a hybrid search' do
    result = call_tool('catalog_search_tool', { query: 'marching band trumpet', search_type: 'hybrid' })

    expect(result['results'].pluck('title')).to include('Oral history interview with a marching band member')
  end

  it 'finds public passages by meaning for an anonymous caller' do
    result = call_tool('search_passages', { query: 'auditioning for the band' })
    texts = result['passages'].pluck('text')

    expect(texts).to include(a_string_including('I auditioned for the band'))
    expect(texts).not_to include(a_string_including('Restricted personnel figures'))
  end

  it 'includes restricted passages for a caller who may view them' do
    sign_in

    result = call_tool('search_passages', { query: 'auditioning for the band' })

    expect(result['passages'].pluck('text')).to include(a_string_including('Restricted personnel figures'))
  end

  it "reads a document's chunks in order" do
    result = call_tool('get_document_chunks', { document_id: 'bc123df4567' })

    expect(result['chunks'].pluck('text')).to eq([
                                                   'Oral history interview with a marching band member. Auditions and halftime shows.',
                                                   'I auditioned for the band in the fall of 1971 and played trumpet at every halftime show.',
                                                   'We travelled by bus to the away games, rehearsing in the parking lot.'
                                                 ])
    expect(result['complete']).to be(true)
  end
end
