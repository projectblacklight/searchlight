# Configuration

## Settings

Settings live in `config.searchlight` (see `config/initializers/searchlight.rb` and `lib/searchlight/engine.rb`):

| Setting | Environment variable | Default |
| --- | --- | --- |
| `llm.api_base` | `SEARCHLIGHT_LLM_API_BASE` | none (required) |
| `llm.api_key` | `SEARCHLIGHT_LLM_API_KEY` | none (required) |
| `llm.chat_model` | `SEARCHLIGHT_CHAT_MODEL` | none (required for summaries and chat) |
| `llm.embedding_model` | `SEARCHLIGHT_EMBEDDING_MODEL` | `gemini-embedding-2` |
| `llm.embedding_dimensions` | `SEARCHLIGHT_EMBEDDING_DIMENSIONS` | `768` |
| `mcp_allowed_hosts` | `MCP_ALLOWED_HOSTS` | none |
| `mcp_server_name` | | `searchlight` |
| `mcp_instructions` | | how to use the MCP tools to search the `collection_name` |
| `collection_name` | | `the digital collections` |
| `catalog_controller` | | `CatalogController` |
| `chunk_policy` | | `Searchlight::ChunkPolicy` |
| [`identifier_patterns`](searching.md#identifiers) | | none |
| `chat.*` | | the system prompt and the tool-call, token and history limits |

The embedding model and dimensions must match the ones the harvester indexed with. The Solr schema's `vector` field is 768-dimensional.

## Restricted passages

Chunks indexed with `public_bsi: false` are only shown to users who are allowed to see them. A policy class makes that decision, in the style of [Action Policy](https://actionpolicy.evilmartians.io). The default, `Searchlight::ChunkPolicy`, keeps restricted chunks from everyone. To change that, subclass it and configure your class:

```ruby
# app/policies/chunk_policy.rb
class ChunkPolicy < Searchlight::ChunkPolicy
  # Whether the user may see restricted chunks in excerpts, chat and MCP results.
  def view_restricted?
    user.present?
  end
end
```

```ruby
# config/initializers/searchlight.rb
Rails.application.config.searchlight.chunk_policy = 'ChunkPolicy'
```

The policy is built with `user: current_user`. If your application already uses Action Policy, an `ActionPolicy::Base` subclass with a `view_restricted?` rule works as well. To build the policy from something other than `current_user`, override `searchlight_authorization_context` in `ApplicationController`. It returns the keyword arguments for the policy's constructor.

To offer a login link to users who could see more after logging in, override `searchlight_login_url` in `ApplicationController`:

```ruby
def searchlight_login_url(return_to:)
  new_user_session_path(return_to:)
end
```

## Fields in the AI summary

The AI summary is written from each result's title and the index fields displayed with it. Set `summarize` on an index field to change that:

```ruby
# Displayed, but not sent to the AI summary
config.add_index_field 'child_count_i', label: 'Child count', summarize: false

# Sent to the AI summary, but not displayed
config.add_index_field 'topic_ssim', label: 'Topic', if: false, summarize: true
```

`summarize: true` sends the field whatever its `if` and `unless` conditions say, so don't set it on a field whose conditions restrict who may see it.

The summary gets a field's values before any `helper_method` is applied. If the helper extracts text from a raw value, use `accessor` or `values` instead, so that the summary gets the extracted text too.
