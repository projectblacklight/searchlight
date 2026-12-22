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

## Interface text

The interface text is in [`config/locales/searchlight.en.yml`](../config/locales/searchlight.en.yml), under the `searchlight` scope. To change any of it, set just those keys in one of your application's locale files:

```yaml
# config/locales/en.yml
en:
  searchlight:
    chat:
      lead: Chat with the AI assistant about material in the Example University archives.
      conversation:
        login_notice: Some sources are available only to Example University users.
```

Searchlight only comes with English text. To translate it, copy the file to your application, for example as `config/locales/searchlight.fr.yml`, and translate the values. Keep the `%{…}` placeholders.

The label of the matching text field is a Blacklight field label, so its key is `blacklight.search.fields.index.matching_excerpts`.

The assistant's instructions aren't interface text. Change them with the `chat.system_prompt` setting.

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

## Fields in the chat and MCP tools

The chat's catalog search and the MCP tools return a title and these fields for each record:

| Key | Solr fields |
| --- | --- |
| `authors` | `author_person_ssim`, `author_other_ssim` |
| `format` | `format_hsim` |
| `created` | `creation_date_dtsi` |
| `collection` | `collection_title_ss` |
| `child_count` | `child_count_i` |

Change them in the `configure_blacklight` block of your `CatalogController`:

```ruby
# Add fields
config.add_chat_field 'topics', field: 'topic_ssim', label: 'Topics'
config.add_chat_field 'abstracts', accessor: :abstracts, label: 'Abstract'

# Remove a field
config.chat_fields.delete('child_count')

# Read a field from somewhere else in your index
config.chat_fields.delete('authors')
config.add_chat_field 'authors', field: 'creator_ssim', label: 'Authors'
```

Chat fields take the same `accessor`, `values`, `if` and `unless` options as index fields. `helper_method` isn't applied.

The title comes from `config.index.title_field`. As on the results page, a record without one is titled with its id.

A field's key is also its key in the MCP tools' structured output, so changing a key can affect external clients. Keep the keys in the table when you change where their values come from: passage results include `collection`, and a chat started from search results describes each one by its `authors`, `collection` and `created` year. Fields you add are lists of strings.

The chat model gets at most 500 characters of each field.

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
