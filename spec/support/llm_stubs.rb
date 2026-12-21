# frozen_string_literal: true

# Stubs the test application's OpenAI-compatible API (see the searchlight_test initializer).
module LlmStubs
  API_BASE = 'http://llm.test/v1'

  # Every query embeds along the first axis, which the fixture chunks about the marching band share.
  def stub_query_embedding
    vector = Array.new(Searchlight.config.llm.embedding_dimensions, 0.0)
    vector[0] = 1.0
    stub_request(:post, "#{API_BASE}/embeddings")
      .to_return(status: 200, body: { data: [{ index: 0, embedding: vector }] }.to_json,
                 headers: { 'Content-Type' => 'application/json' })
  end

  # Streams +content+ as the answer to every chat completion request.
  def stub_chat_completion(content)
    events = [{ choices: [{ delta: { content: }, finish_reason: 'stop' }] }, '[DONE]']
    body = events.map { |event| "data: #{event.is_a?(String) ? event : event.to_json}\n\n" }.join
    stub_request(:post, "#{API_BASE}/chat/completions")
      .to_return(status: 200, body:, headers: { 'Content-Type' => 'text/event-stream' })
  end

  RSpec.configure do |config|
    config.include LlmStubs, type: :system
    config.include LlmStubs, type: :request
  end
end
