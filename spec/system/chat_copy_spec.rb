# frozen_string_literal: true

require 'spec_helper'

RSpec.describe 'Chat citation links' do
  let(:source_url) { 'http://www.example.com/catalog/qc927xz9938' }
  let(:citation_url) { "#{source_url}?filename=observer.pdf&page=294" }
  let(:answer) do
    "Students grew weary ([The Stanford observer, p. 294](#{citation_url})). " \
      'See also [the band](https://band.stanford.edu).'
  end
  let(:events) do
    [
      ['sources', { sources: [{ title: 'The Stanford observer', url: source_url, citations: [citation_url] }] }],
      ['tool_call', { name: 'search_passages', arguments: '{}', result: 'Passages' }],
      ['delta', { content: answer }],
      ['done', {}]
    ].map { |event, data| "event: #{event}\ndata: #{JSON.generate(data)}\n\n" }
  end

  before do
    driven_by :selenium, using: :headless_chrome
    allow(Searchlight::Chat::Conversation).to receive(:new).and_return(instance_double(Searchlight::Chat::Conversation,
                                                                                       each_event: events.each))
  end

  it 'links the page a citation was given for, and keeps it when copied' do
    visit chat_path
    fill_in 'message', with: 'What did students say about the band?'
    find("[data-chat-target='submit']").click
    expect(page).to have_link('The Stanford observer, p. 294', href: citation_url)
    expect(page).to have_no_link('the band')

    page.execute_script(<<~JS)
      window.copiedItems = []
      navigator.clipboard.write = async (items) => { window.copiedItems = items }
    JS
    click_on 'Copy response'
    expect(page).to have_text('Copied')

    plain_text = page.evaluate_async_script(<<~JS)
      const done = arguments[0]
      window.copiedItems[0].getType("text/plain").then((blob) => blob.text()).then(done)
    JS
    expect(plain_text).to eq(
      "Students grew weary ([The Stanford observer, p. 294](#{citation_url})). " \
      'See also [the band](https://band.stanford.edu).'
    )
  end

  it 'shows the tool calls behind an answer on demand' do
    visit chat_path
    fill_in 'message', with: 'What did students say about the band?'
    find("[data-chat-target='submit']").click
    click_on 'Show tool calls (1)'

    expect(page).to have_css('.chat-debug-label', text: 'Arguments')
    expect(page).to have_button('Hide tool calls (1)')
    expect(page).to have_css('.chat-message-label', text: 'You')
  end
end
