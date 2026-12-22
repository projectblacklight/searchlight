# frozen_string_literal: true

require 'spec_helper'

# Runs against Solr seeded with spec/fixtures/solr_documents.json.
RSpec.describe 'Searching' do
  before do
    stub_query_embedding
    stub_chat_completion('These results contain **an oral history** about the marching band.')
  end

  it 'finds documents by keyword and shows the text that matched' do
    visit root_path
    fill_in 'q', with: '"halftime"'
    click_on 'search'

    expect(page).to have_text('Search strategy: keyword')
    within('article', text: 'Oral history interview with a marching band member') do
      expect(page).to have_css('.matching-excerpt-text mark', text: 'halftime')
      expect(page).to have_link('transcript.pdf · page 3', href: '/catalog/bc123df4567?filename=transcript.pdf&page=3')
    end
  end

  it 'summarizes the results on the page with AI' do
    visit search_catalog_path(q: '"halftime"')

    within('.ai-summary') do
      expect(page).to have_css('strong', text: 'an oral history')
    end
  end

  it 'finds documents by meaning for a question' do
    visit search_catalog_path(q: 'who auditioned for the band?')

    expect(page).to have_text('Search strategy: vector')
    expect(page).to have_css('article', text: 'Oral history interview with a marching band member')
    expect(page).to have_no_css('article', text: 'Photographs of the campus lake')
  end

  it 'fuses keyword and vector rankings in a hybrid search' do
    visit search_catalog_path(q: 'marching band trumpet')

    expect(page).to have_text('Search strategy: hybrid')
    expect(page).to have_css('article', text: 'Oral history interview with a marching band member')
    expect(page).to have_no_css('article', text: 'Photographs of the campus lake')
  end

  it 'withholds restricted excerpts from users who cannot view them' do
    visit search_catalog_path(q: 'library staff personnel figures')

    within('article', text: 'Annual report of the university library') do
      expect(page).to have_css('.matching-excerpts-restricted', text: 'restricted access')
      expect(page).to have_no_text('Restricted personnel figures')
    end
  end

  it 'switches the search bar to asking the AI' do
    visit root_path
    expect(page).to have_field('q')
    expect(page).to have_no_field('Your question')

    choose 'Ask AI', allow_label_click: true
    fill_in 'Your question', with: 'What did band members say about halftime shows?'
    click_on 'Send'

    expect(page).to have_current_path(%r{\A/chat\?})
    expect(page).to have_css('[data-controller="chat"]')
  end

  it 'opens the chat with the current search' do
    visit search_catalog_path(q: '"halftime"')
    click_on 'Ask AI about these results'

    expect(page).to have_text('I can see the results from your search for')
  end

  it 'counts the results selected for the chat, and the ones left after removing one there' do
    visit search_catalog_path(q: '"halftime"')
    first('.ask-ai-select-input').check
    expect(page).to have_css('.ask-ai-results-selection', text: '1 result selected')

    click_on 'Ask AI about these results'
    find('.chat-context-details summary', text: '1 result carried into this conversation').click
    find('.chat-context-result-remove').click

    expect(page).to have_css('.chat-context-details summary', text: 'No results carried into this conversation')
    expect(page).to have_css('[data-chat-target="contextStatus"]', visible: :all,
                                                                   text: /\ARemoved .+ from this conversation\. 0 results remaining\.\z/)
  end

  it 'explains what gets sent to the chat in a popover' do
    visit search_catalog_path(q: '"halftime"')
    find('button[aria-label="What gets sent to the AI chat"]').click

    expect(page).to have_css('.popover', text: 'Send to chat')
    expect(page).to have_css('.popover button[aria-label="Close"]')
  end
end
