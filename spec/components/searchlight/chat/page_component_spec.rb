# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Searchlight::Chat::PageComponent, type: :component do
  def search_context(query: 'frogs', total: 417)
    Searchlight::Chat::SearchContext.new({ version: 1, query:, total:, page: 1, per_page: 20, page_size: 0, documents: [] }, controller: searchlight_controller)
  end

  it 'autostarts a submitted question' do
    rendered = render_inline(described_class.new(question: 'frogs in ponds'))

    expect(rendered.at_css('.chat-page')['data-chat-autostart-value']).to eq('true')
    expect(rendered.at_css('#message').text.strip).to eq('frogs in ponds')
  end

  it "prefills the search context's suggested question without autostarting it" do
    rendered = render_inline(described_class.new(search_context: search_context, search_params: { q: 'frogs' }))

    expect(rendered.at_css('.chat-page')['data-chat-autostart-value']).to eq('false')
    expect(rendered.at_css('#message').text.strip).to eq('What can these results tell me about "frogs"?')
    expect(rendered.css('.alert-warning')).to be_empty
  end

  it 'explains a search that arrived but could not be rebuilt, linking back to it' do
    rendered = render_inline(described_class.new(search_params: { q: 'frogs' }))

    expect(rendered.at_css('.alert-warning').text).to include('no longer available')
    expect(rendered.at_css('.alert-warning a')['href']).to eq('/catalog?q=frogs')
    expect(rendered.css('.chat-context')).to be_empty
  end

  describe 'the greeting' do
    def greeting(**)
      render_inline(described_class.new(**)).at_css('.chat-message-assistant .chat-message-content').text
    end

    it 'greets a conversation without a search context' do
      expect(greeting).to eq('What would you like to learn from the collections?')
    end

    it 'names the query a search context carries' do
      expect(greeting(search_context: search_context))
        .to eq('I can see the results from your search for "frogs". What would you like to know about them?')
    end

    it 'still offers to help when the search matched nothing' do
      expect(greeting(search_context: search_context(total: 0))).to start_with('That search did not match anything')
    end

    it 'does not name a query when the search had none' do
      expect(greeting(search_context: search_context(query: nil)))
        .to eq('I can see the results from your search. What would you like to know about them?')
    end
  end

  context 'when the application overrides some of the text' do
    around do |example|
      I18n.backend.store_translations(:en, searchlight: { chat: { heading: 'Ask the archive', transcript: { user: 'Me' } } })
      example.run
    ensure
      I18n.reload!
    end

    it "uses the application's text and keeps the rest" do
      rendered = render_inline(described_class.new)

      expect(rendered.at_css('h1').text).to eq('Ask the archive')
      expect(JSON.parse(rendered.at_css('.chat-page')['data-chat-text-value']))
        .to include('user' => 'Me', 'assistant' => 'Collections Assistant')
    end
  end
end
