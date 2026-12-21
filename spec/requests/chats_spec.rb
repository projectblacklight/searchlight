# frozen_string_literal: true

require 'spec_helper'

RSpec.describe 'Searchlight::Chat' do
  describe 'GET /chat' do
    it 'renders the public chat interface' do
      get '/chat'

      expect(response).to have_http_status(:ok)
      expect(response.body).to include('Chat with the collections', 'data-controller="chat"')
      expect(response.body).to include('Ask AI')
    end

    it 'starts with Ask AI selected and prepares a submitted question for autostart' do
      get '/chat', params: { q: 'frogs in ponds' }

      page = response.parsed_body
      expect(page.at_css('#search-mode-ai')['checked']).to be_present
      expect(page.at_css('.chat-page')['data-chat-autostart-value']).to eq('true')
      expect(page.at_css('#message').text.strip).to eq('frogs in ponds')
    end

    it 'does not autostart an empty question and limits oversized URL input' do
      get '/chat', params: { q: '  ' }
      expect(response.parsed_body.at_css('.chat-page')['data-chat-autostart-value']).to eq('false')

      limit = Searchlight.config.chat.max_message_characters
      get '/chat', params: { q: 'a' * (limit + 100) }
      expect(response.parsed_body.at_css('#message').text.strip.length).to eq(limit)
    end
  end

  describe 'GET /chat with a search context' do
    let(:cocina_json) do
      { externalIdentifier: 'druid:bb112zx3193', description: { title: [{ value: 'Frogs' }], note: [] } }.to_json
    end

    before do
      solr_response = Blacklight::Solr::Response.new(
        { 'response' => { 'numFound' => 417, 'start' => 0,
                          'docs' => [{ id: 'bb112zx3193', title_display_tesi: 'Frog interview',
                                       collection_title_ss: 'Frog Oral Histories', cocina_ss: cocina_json }] } },
        { rows: 20 }, blacklight_config: Searchlight.catalog_controller.blacklight_config
      )
      allow_any_instance_of(Blacklight::Solr::Repository).to receive(:search).and_return(solr_response)
    end

    it 'shows what was carried over and prefills a question without sending it' do
      get '/chat', params: { search: { q: 'frogs', page: '1' } }

      page = response.parsed_body
      expect(response).to have_http_status(:ok)
      expect(page.at_css('.chat-context')).to be_present
      expect(page.at_css('.chat-context-summary').text.squish).to include('frogs', '417 results', 'showing 1–1')
      expect(page.at_css('.chat-context-list a').text).to eq('Frog interview')
      expect(page.at_css('#message').text.strip).to eq('What can these results tell me about "frogs"?')
      expect(page.at_css('.chat-page')['data-chat-autostart-value']).to eq('false')
    end

    it 'signs the carried context into the form so every turn replays it' do
      get '/chat', params: { search: { q: 'frogs' } }

      field = response.parsed_body.at_css('input[name="context_token"]')
      expect(field['data-chat-target']).to eq('contextToken')
      expect(Searchlight::Chat::SearchContext.from_token(field['value'], controller: searchlight_controller).query).to eq('frogs')
    end

    it 'keeps the active filters visible and available to remove' do
      get '/chat', params: { search: { q: 'frogs', f: { 'collection_title_ss' => ['Frog Oral Histories'] } } }

      page = response.parsed_body
      expect(page.at_css('.chat-context-filter').text.squish).to include('Collection:', 'Frog Oral Histories')
      expect(page.at_css('.chat-context-remove')['data-action']).to eq('chat#removeContext')
    end

    it 'offers a remove control on each carried result' do
      get '/chat', params: { search: { q: 'frogs' } }

      page = response.parsed_body
      button = page.at_css('.chat-context-result .chat-context-result-remove')
      expect(button['data-action']).to eq('chat#removeResult')
      expect(button['data-chat-document-id-param']).to eq('bb112zx3193')
      expect(button['aria-label']).to eq('Remove Frog interview from this conversation')
      expect(page.at_css("summary[data-chat-target='contextCount']").text.squish)
        .to eq('1 result carried into this conversation')
    end

    it 'carries only the results the user selected on the results page' do
      allow(Searchlight::Chat::SearchContext).to receive(:from_search_params).and_call_original

      get '/chat', params: { search: { q: 'frogs' }, selected_ids: ['bb112zx3193'] }

      expect(Searchlight::Chat::SearchContext).to have_received(:from_search_params)
        .with(anything, selected_ids: ['bb112zx3193'], controller: anything)
      expect(response.parsed_body.at_css('.chat-context-summary').text.squish).to include('1 selected')
    end

    it 'stays usable and says so when the carried search cannot be rebuilt' do
      allow(Searchlight::Chat::SearchContext).to receive(:from_search_params).and_return(nil)

      get '/chat', params: { search: { q: 'frogs' } }

      page = response.parsed_body
      expect(response).to have_http_status(:ok)
      expect(page.at_css('.alert-warning').text).to include('no longer available')
      expect(page.at_css('.chat-context')).to be_nil
      expect(page.at_css('input[name="context_token"]')).to be_nil
    end

    it 'does not render a context card when no search was carried' do
      get '/chat'

      expect(response.parsed_body.at_css('.chat-context, .alert-warning')).to be_nil
    end
  end

  describe 'POST /chat' do
    it 'returns the conversation as a server-sent event stream' do
      offer_login
      conversation = instance_double(Searchlight::Chat::Conversation, each_event: ["event: done\ndata: {}\n\n"].each)
      allow(Searchlight::Chat::Conversation).to receive(:new).and_return(conversation)

      post '/chat', params: { messages: [{ role: 'user', content: 'frogs' }] }, as: :json

      expect(response).to have_http_status(:ok)
      expect(response.media_type).to eq('text/event-stream')
      expect(response.headers['Cache-Control']).to include('no-store')
      expect(response.headers['Last-Modified']).to be_present
      expect(response.body).to eq("event: done\ndata: {}\n\n")
      expect(Searchlight::Chat::Conversation).to have_received(:new).with(
        messages: [{ 'role' => 'user', 'content' => 'frogs' }],
        controller: an_instance_of(Searchlight::ChatsController),
        search_context: nil,
        login_url: '/login?return_to=%2Fchat%3Fq%3Dfrogs'
      )
    end

    it 'carries the search into the login link so the user returns to the same question' do
      offer_login
      conversation = instance_double(Searchlight::Chat::Conversation, each_event: ["event: done\ndata: {}\n\n"].each)
      allow(Searchlight::Chat::Conversation).to receive(:new).and_return(conversation)
      token = Searchlight::Chat::SearchContext.verifier.generate(
        { version: 1, query: 'frogs', documents: [], search_params: { q: 'frogs' } }
      )

      post '/chat', params: { messages: [{ role: 'user', content: 'Tell me more' }], context_token: token }, as: :json

      expect(Searchlight::Chat::Conversation).to have_received(:new).with(
        hash_including(login_url: "/login?return_to=#{CGI.escape('/chat?q=Tell+me+more&search%5Bq%5D=frogs')}")
      )
    end

    it 'does not offer a login link to a logged-in user' do
      offer_login
      conversation = instance_double(Searchlight::Chat::Conversation, each_event: ["event: done\ndata: {}\n\n"].each)
      allow(Searchlight::Chat::Conversation).to receive(:new).and_return(conversation)
      sign_in

      post '/chat', params: { messages: [{ role: 'user', content: 'frogs' }] }, as: :json

      expect(Searchlight::Chat::Conversation).to have_received(:new).with(hash_including(login_url: nil))
    end

    it 'scopes the conversation to a validly signed search context' do
      conversation = instance_double(Searchlight::Chat::Conversation, each_event: ["event: done\ndata: {}\n\n"].each)
      allow(Searchlight::Chat::Conversation).to receive(:new).and_return(conversation)
      token = Searchlight::Chat::SearchContext.verifier.generate({ version: 1, query: 'frogs', documents: [] })

      post '/chat', params: { messages: [{ role: 'user', content: 'frogs' }], context_token: token }, as: :json

      expect(Searchlight::Chat::Conversation).to have_received(:new).with(
        hash_including(search_context: an_instance_of(Searchlight::Chat::SearchContext))
      )
    end

    it 'drops the results the user removed from the context it answers with' do
      conversation = instance_double(Searchlight::Chat::Conversation, each_event: ["event: done\ndata: {}\n\n"].each)
      carried = nil
      allow(Searchlight::Chat::Conversation).to receive(:new) do |**kwargs|
        carried = kwargs[:search_context]
        conversation
      end
      token = Searchlight::Chat::SearchContext.verifier.generate(
        { version: 1, query: 'frogs',
          documents: [{ id: 'a', title: 'Frog A' }, { id: 'b', title: 'Frog B' }] }
      )

      post '/chat', params: { messages: [{ role: 'user', content: 'frogs' }],
                              context_token: token, excluded_ids: ['a'] }, as: :json

      expect(carried.documents.pluck(:title)).to eq(['Frog B'])
      expect(carried.removed_count).to eq(1)
    end

    it 'ignores an exclusion list that is not a list of ids' do
      conversation = instance_double(Searchlight::Chat::Conversation, each_event: ["event: done\ndata: {}\n\n"].each)
      carried = nil
      allow(Searchlight::Chat::Conversation).to receive(:new) do |**kwargs|
        carried = kwargs[:search_context]
        conversation
      end
      token = Searchlight::Chat::SearchContext.verifier.generate(
        { version: 1, query: 'frogs', documents: [{ id: 'a', title: 'Frog A' }] }
      )

      post '/chat', params: { messages: [{ role: 'user', content: 'frogs' }],
                              context_token: token, excluded_ids: 'a' }, as: :json

      expect(response).to have_http_status(:ok)
      expect(carried.documents.pluck(:title)).to eq(['Frog A'])
    end

    it 'answers without the context rather than failing the turn on a bad token' do
      conversation = instance_double(Searchlight::Chat::Conversation, each_event: ["event: done\ndata: {}\n\n"].each)
      allow(Searchlight::Chat::Conversation).to receive(:new).and_return(conversation)

      post '/chat', params: { messages: [{ role: 'user', content: 'frogs' }], context_token: 'tampered' }, as: :json

      expect(response).to have_http_status(:ok)
      expect(Searchlight::Chat::Conversation).to have_received(:new).with(hash_including(search_context: nil))
    end

    it 'rejects an invalid transcript' do
      post '/chat', params: { messages: [] }, as: :json

      expect(response).to have_http_status(:unprocessable_content)
      expect(response.parsed_body.fetch('error')).to include('messages')
    end
  end
end
