# Configuration

To get started, [connect Searchlight to an LLM](#connecting-to-an-llm) and [name your collection](#naming-your-collection). If MCP clients will use your deployed application, also set its [allowed hosts](#mcp-server). Everything else has a default that you can change when you need to.

There are four places to configure Searchlight:

| Where | What |
| --- | --- |
| `config/initializers/searchlight.rb` | The settings under `config.searchlight`. [All settings](#all-settings) lists them. |
| `CatalogController` | The fields sent to [the chat and MCP tools](#chat-fields) and [the AI summary](#ai-summary), and the [Ask AI search bar](#ask-ai-search-bar) |
| `ApplicationController` | [Who the current user is](#restricted-passages) and [where they log in](#login-link) |
| `config/locales` | The [interface text](#interface-text) |

## Connecting to an LLM

Searchlight needs an OpenAI-compatible API, for example a LiteLLM proxy. Set these environment variables:

| Environment variable | Meaning |
| --- | --- |
| `SEARCHLIGHT_LLM_API_BASE` | The API's base URL, such as `https://llm.example.edu/v1` |
| `SEARCHLIGHT_LLM_API_KEY` | The API key |
| `SEARCHLIGHT_CHAT_MODEL` | The model that writes the AI summary and the chat's answers |

Query embeddings come from the same API. `SEARCHLIGHT_EMBEDDING_MODEL` and `SEARCHLIGHT_EMBEDDING_DIMENSIONS` must match the ones the harvester indexed with. The Solr schema's `vector` field is 768-dimensional.

You can also set these in the initializer, under `config.searchlight.llm`.

## Naming your collection

The chat model and MCP clients are told what they are searching. Give your collection a name that reads well in a sentence like "Search the digital collections":

```ruby
# config/initializers/searchlight.rb
Rails.application.config.searchlight.collection_name = 'the Example University digital collections'
```

## Search

Searchlight chooses keyword, vector or hybrid search from the wording of each query. To have your own identifiers looked up with keyword search, set [`identifier_patterns`](searching.md#identifiers).

The chat, the MCP tools and the matching excerpts use the Solr connection and facets of your `CatalogController`. If your catalog controller has another name, set `catalog_controller` to it.

## AI summary

The AI summary is written from each result's title and the index fields displayed with it. Set `summarize` on an index field to change that:

```ruby
# Displayed, but not sent to the AI summary
config.add_index_field 'child_count_i', label: 'Child count', summarize: false

# Sent to the AI summary, but not displayed
config.add_index_field 'topic_ssim', label: 'Topic', if: false, summarize: true
```

`summarize: true` sends the field whatever its `if` and `unless` conditions say, so don't set it on a field whose conditions restrict who may see it.

The summary gets a field's values before any `helper_method` is applied. If the helper extracts text from a raw value, use `accessor` or `values` instead, so that the summary gets the extracted text too.

`chat.summary_max_output_tokens` limits the length of the summary.

## Chat

### Instructions

`chat.system_prompt` tells the assistant what it may answer, how to search and how to cite. Set it to a string, or to a lambda that returns one. It replaces the whole default prompt, so start from the one in [`lib/searchlight/engine.rb`](../lib/searchlight/engine.rb).

### Chat fields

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

### Limits

These settings are under `config.searchlight.chat`:

| Setting | Default | Limits |
| --- | --- | --- |
| `max_tool_rounds` | 6 | Rounds of tool calls before the model must answer |
| `max_tool_calls` | 12 | Tool calls the model may make for one question |
| `max_evidence_characters` | 120,000 | Characters of tool results sent to the model |
| `max_output_tokens` | 16,000 | Output tokens per model request, including reasoning on models that count it as output |
| `max_message_characters` | 8,000 | Characters kept from one message |
| `max_history_messages` | 20 | Recent messages kept as history |
| `max_history_characters` | 40,000 | Characters kept across the history |
| `max_search_context_documents` | 20 | Search results carried into a chat started from the results page |
| `max_search_context_characters` | 6,000 | Characters used to describe those results to the model |
| `search_context_expires_in` | 12 hours | How long a chat can keep using those results |
| `max_sources` | 50 | Sources shown with an answer |
| `max_source_event_characters` | 64,000 | Approximate size in bytes of the source data sent to the browser |

## MCP server

The MCP server is at `/mcp`. Its tools return the [chat fields](#chat-fields).

- `mcp_server_name` identifies the server to clients. Choose a name that distinguishes it from other Searchlight servers a client may be connected to.
- `mcp_instructions` tells clients how to use the tools. Set it to a string, or to a lambda that returns one. The default includes the `collection_name`.
- `mcp_allowed_hosts` lists the hostnames the server may be reached at, which protects against DNS rebinding. Only `localhost`, `127.0.0.1` and `::1` are allowed by default, so set it when you deploy: requests to any other host are refused with a 403. Set it in the initializer, or as a comma-separated list in `MCP_ALLOWED_HOSTS`.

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

### Login link

To offer a login link to users who could see more after logging in, override `searchlight_login_url` in `ApplicationController`:

```ruby
def searchlight_login_url(return_to:)
  new_user_session_path(return_to:)
end
```

## Interface

### Interface text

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

The assistant's instructions aren't interface text. Change them with [`chat.system_prompt`](#instructions).

### Ask AI search bar

To add an icon before the question field or replace the Send button, subclass the search bar and fill its `prepend` and `search_button` slots:

```ruby
# app/components/ask_ai_search_bar_component.rb
class AskAiSearchBarComponent < Searchlight::AiSearchBarComponent
  def before_render
    with_prepend { render Searchlight::AiIconComponent.new(classes: 'ai-prompt-icon') }
    with_search_button { tag.button('Ask', type: 'submit', class: 'btn btn-primary') }
  end
end
```

Configure it after `include Searchlight::Catalog`, which sets the default:

```ruby
# app/controllers/catalog_controller.rb
include Searchlight::Catalog

configure_blacklight do |config|
  config.index.ai_search_bar_component = AskAiSearchBarComponent
end
```

## All settings

These are under `config.searchlight`. The defaults are set in [`lib/searchlight/engine.rb`](../lib/searchlight/engine.rb).

| Setting | Environment variable | Default | See |
| --- | --- | --- | --- |
| `llm.api_base` | `SEARCHLIGHT_LLM_API_BASE` | none (required) | [Connecting to an LLM](#connecting-to-an-llm) |
| `llm.api_key` | `SEARCHLIGHT_LLM_API_KEY` | none (required) | [Connecting to an LLM](#connecting-to-an-llm) |
| `llm.chat_model` | `SEARCHLIGHT_CHAT_MODEL` | none (required for summaries and chat) | [Connecting to an LLM](#connecting-to-an-llm) |
| `llm.embedding_model` | `SEARCHLIGHT_EMBEDDING_MODEL` | `gemini-embedding-2` | [Connecting to an LLM](#connecting-to-an-llm) |
| `llm.embedding_dimensions` | `SEARCHLIGHT_EMBEDDING_DIMENSIONS` | `768` | [Connecting to an LLM](#connecting-to-an-llm) |
| `collection_name` | | `the digital collections` | [Naming your collection](#naming-your-collection) |
| `catalog_controller` | | `CatalogController` | [Search](#search) |
| `identifier_patterns` | | none | [Identifiers](searching.md#identifiers) |
| `chat.summary_max_output_tokens` | | `800` | [AI summary](#ai-summary) |
| `chat.system_prompt` | | a research assistant that answers only from the collection | [Instructions](#instructions) |
| other `chat.*` settings | | | [Limits](#limits) |
| `mcp_server_name` | | `searchlight` | [MCP server](#mcp-server) |
| `mcp_instructions` | | how to use the MCP tools to search the `collection_name` | [MCP server](#mcp-server) |
| `mcp_allowed_hosts` | `MCP_ALLOWED_HOSTS` | none (localhost only) | [MCP server](#mcp-server) |
| `chunk_policy` | | `Searchlight::ChunkPolicy` | [Restricted passages](#restricted-passages) |
