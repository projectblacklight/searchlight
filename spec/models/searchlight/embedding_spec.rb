# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Searchlight::Embedding do
  subject(:client) { described_class.new }

  let(:endpoint) { 'https://llm.example/v1/embeddings' }
  let(:response_body) do
    {
      id: 'embedding-request-123',
      data: [
        { index: 1, embedding: [0.3, 0.4] },
        { index: 0, embedding: [0.1, 0.2] }
      ],
      usage: { prompt_tokens: 7, total_tokens: 7 }
    }.to_json
  end

  before do
    stub_llm_config
    stub_request(:post, endpoint).to_return(status: 200, body: response_body)
  end

  it 'sends a batched, authenticated request to the embeddings endpoint' do
    expect(client.embedding(input: %w[first second])).to eq([[0.1, 0.2], [0.3, 0.4]])

    expect(WebMock).to have_requested(:post, endpoint).with(
      headers: { 'Authorization' => 'Bearer proxy-key' },
      body: { model: 'gemini-embedding-2', input: %w[first second], dimensions: 768 }.to_json
    )
  end

  it 'instruments the request without including input text or credentials' do
    events = []
    subscriber = ActiveSupport::Notifications.subscribe(described_class::INSTRUMENTATION_EVENT) do |event|
      events << event
    end

    client.embedding(input: ['sensitive first', 'sensitive second'], instruction: 'search result')

    expect(events.length).to eq(1)
    expect(events.first.payload).to include(
      model: 'gemini-embedding-2',
      operation: 'embeddings',
      input_count: 2,
      input_characters: 89,
      instruction_present: true,
      dimensions: 768,
      http_status: 200,
      response_id: 'embedding-request-123',
      prompt_tokens: 7,
      total_tokens: 7
    )
    expect(events.first.payload.to_json).not_to include('sensitive', 'proxy-key')
  ensure
    ActiveSupport::Notifications.unsubscribe(subscriber) if subscriber
  end

  it 'preserves the query instruction formatting' do
    client.embedding(input: ['frogs'], instruction: described_class::DEFAULT_QUERY_INSTRUCTION)

    expect(WebMock).to(have_requested(:post, endpoint).with do |request|
      JSON.parse(request.body).fetch('input') == ['task: search result | query: frogs']
    end)
  end

  it 'requires the API configuration' do
    stub_llm_config(api_base: nil)

    expect { client.embedding(input: ['text']) }
      .to raise_error(RuntimeError, 'config.searchlight.llm.api_base (SEARCHLIGHT_LLM_API_BASE) is not set')
  end

  it 'includes API error details when a request fails' do
    stub_request(:post, endpoint).to_return(status: 401, body: '{"error":"invalid key"}')
    events = []
    subscriber = ActiveSupport::Notifications.subscribe(described_class::INSTRUMENTATION_EVENT) do |event|
      events << event
    end

    expect { client.embedding(input: ['text']) }
      .to raise_error(RuntimeError, 'Embedding request failed (401): {"error":"invalid key"}')
    expect(events.length).to eq(1)
    expect(events.first.payload).to include(http_status: 401)
    expect(events.first.payload.fetch(:exception).first).to eq('RuntimeError')
  ensure
    ActiveSupport::Notifications.unsubscribe(subscriber) if subscriber
  end

  describe '.query_embedding' do
    let(:cache) { ActiveSupport::Cache::MemoryStore.new }

    before { allow(Rails).to receive(:cache).and_return(cache) }

    it 'instruments each lookup with whether the embedding was cached' do
      events = []
      subscriber = ActiveSupport::Notifications.subscribe(described_class::QUERY_INSTRUMENTATION_EVENT) do |event|
        events << event
      end

      2.times { described_class.query_embedding('frogs') }

      expect(events.map { |event| event.payload[:cached] }).to eq([false, true])
    ensure
      ActiveSupport::Notifications.unsubscribe(subscriber) if subscriber
    end
  end
end
