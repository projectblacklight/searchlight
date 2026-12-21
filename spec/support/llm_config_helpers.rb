# frozen_string_literal: true

# Points Searchlight at a stand-in OpenAI-compatible API for one example.
module LlmConfigHelpers
  def stub_llm_config(**overrides)
    settings = Searchlight.config.llm.to_h.merge(api_base: 'https://llm.example/v1/', api_key: 'proxy-key',
                                                 chat_model: 'chat-alias', embedding_model: 'gemini-embedding-2')
    allow(Searchlight.config).to receive(:llm).and_return(ActiveSupport::OrderedOptions.new.merge!(settings.merge(overrides)))
  end

  RSpec.configure { |config| config.include LlmConfigHelpers }
end
