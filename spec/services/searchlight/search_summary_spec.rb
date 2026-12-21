# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Searchlight::SearchSummary do
  describe '.token' do
    def decode(token)
      described_class.verifier.verify(token)
    end

    it 'carries the query and every supplied result' do
      context = decode(described_class.token(query: 'frogs', results: [{ 'Title' => 'Frogs' }] * 30))

      expect(context['query']).to eq('frogs')
      expect(context['results'].length).to eq(30)
      expect(context['results'].first).to eq('Title' => ['Frogs'])
    end

    it 'bounds the number of values and their length within each field' do
      abstracts = Array.new(12) { |index| "#{index} #{'a' * 2_000}" }
      context = decode(described_class.token(query: 'frogs', results: [{ 'Abstract' => abstracts }]))

      values = context['results'].first.fetch('Abstract')
      expect(values.length).to eq(10)
      expect(values.map(&:length)).to all(eq(1_000))
    end
  end

  it 'uses the existing completion client without tools' do
    completion = Searchlight::CompletionRequest::Completion.new(
      message: { 'content' => 'These results concern frogs.' }, tool_calls: [], finish_reason: 'stop'
    )
    request = instance_double(Searchlight::CompletionRequest, stream_completion: completion)
    allow(Searchlight::CompletionRequest).to receive(:new).and_return(request)

    expect(described_class.new({ query: 'frogs', results: [] }).call).to eq('These results concern frogs.')
    expect(Searchlight::CompletionRequest).to have_received(:new).with(
      messages: [
        hash_including('role' => 'system', 'content' => /Format the response as Markdown/),
        { 'role' => 'user', 'content' => { query: 'frogs', results: [] }.to_json }
      ],
      max_tokens: 800
    )
  end

  it 'rejects an incomplete answer' do
    completion = Searchlight::CompletionRequest::Completion.new(
      message: { 'content' => 'These results' }, tool_calls: [], finish_reason: 'length'
    )
    allow(Searchlight::CompletionRequest).to receive(:new).and_return(
      instance_double(Searchlight::CompletionRequest, stream_completion: completion)
    )
    expect { described_class.new({}).call }.to raise_error(Searchlight::CompletionRequest::RequestError)
  end
end
