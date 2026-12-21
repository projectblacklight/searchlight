# frozen_string_literal: true

Rails.application.configure do
  # How the corpus is named to users, to the chat model, and to MCP clients.
  # config.searchlight.collection_name = 'the Example University digital collections'

  # An OpenAI-compatible API (for example a LiteLLM proxy) for query embeddings, result summaries,
  # and chat. These default to the SEARCHLIGHT_LLM_API_BASE, SEARCHLIGHT_LLM_API_KEY,
  # SEARCHLIGHT_CHAT_MODEL, SEARCHLIGHT_EMBEDDING_MODEL, and SEARCHLIGHT_EMBEDDING_DIMENSIONS
  # environment variables. The embedding model and dimensions must match the ones the harvester
  # indexed with.
  # config.searchlight.llm.api_base = 'https://llm.example.edu/v1'
  # config.searchlight.llm.chat_model = 'gpt-5'

  # Who may read restricted chunks; see Searchlight::ChunkPolicy.
  # config.searchlight.chunk_policy = 'ChunkPolicy'

  # Chat limits; see Searchlight::Engine for all of them.
  # config.searchlight.chat.max_tool_rounds = 6
end
