# Searchlight

Searchlight is a Rails engine that adds AI-assisted discovery to a [Blacklight](https://github.com/projectblacklight/blacklight) application:

- **Hybrid search.** Keyword and vector results from the same Solr index, merged with reciprocal rank fusion. Each query is classified as a keyword, vector or hybrid search. See [docs/searching.md](docs/searching.md).
- **Matching excerpts.** Passages from each result's full text that match the query, with page numbers.
- **AI summary.** A short overview of the current page of results.
- **Chat.** A research assistant that searches the collection with tool calls and cites what it finds.
- **MCP.** A [Model Context Protocol](https://modelcontextprotocol.io) endpoint at `/mcp`, so other AI clients can search the catalog and read passages.

The `harvester/` directory holds the indexing pipeline, a Python command-line tool. It fetches objects and their files from a source, extracts and chunks the text, embeds the chunks, and writes nested parent/child documents to Solr. See [harvester/README.md](harvester/README.md).

## Requirements

- Ruby 4.0, Rails 8.1, Blacklight 9.3
- Solr 10.1
- An OpenAI-compatible API (for example a [LiteLLM](https://github.com/BerriAI/litellm) proxy) for embeddings and chat completions

## Installation

Add the gem to a Blacklight application:

```ruby
gem 'blacklight-searchlight'
```

Then run:

```sh
bundle install
bin/rails generate blacklight:install --skip-solr   # if Blacklight isn't installed yet
bin/rails generate searchlight:install
```

Start Solr with:

```sh
docker compose up --detach --wait solr
```

## Configuration

Set `SEARCHLIGHT_LLM_API_BASE`, `SEARCHLIGHT_LLM_API_KEY` and `SEARCHLIGHT_CHAT_MODEL` to connect Searchlight to your LLM API. See [docs/configuration.md](docs/configuration.md) for all the settings, how to change or translate the interface text, who may see restricted passages, and which fields the chat and the AI summary use.

## The index

Searchlight expects the documents the harvester writes. Every Solr document has `doc_type_ssi` set to `parent` (one catalog record) or `child` (one chunk: a passage of a file's text, nested under its parent). The query parsers, excerpts, chat and MCP tools read these fields:

| Field | On | Meaning |
| --- | --- | --- |
| `title_display_tesi` | parent | Title |
| `author_person_ssim`, `author_other_ssim` | parent | Personal and other contributors |
| `format_hsim` | parent | Format |
| `creation_date_dtsi` | parent | Creation date |
| `collection_title_ss` | parent | Collection the object belongs to |
| `child_count_i` | parent | Number of chunks |
| `chunk_text_tesi` | chunk | Passage text |
| `vector` | chunk | Passage embedding |
| `public_bsi` | chunk | Whether anyone may see the passage |
| `filename_ss` | chunk | File the passage came from |
| `page_ss`, `pages_ism` | chunk | Page label and page numbers |
| `chunk_index_i` | chunk | Position of the passage in its file |

Beyond these, the parent fields are up to you: configure them in `CatalogController` as usual. You can also choose which ones [the chat and MCP tools](docs/configuration.md#fields-in-the-chat-and-mcp-tools) and [the AI summary](docs/configuration.md#fields-in-the-ai-summary) use.

## Stanford source

`Searchlight::Sources::Stanford` is the reference implementation for content from the Stanford Digital Repository (purl.stanford.edu). It is the example to follow when you write a source for your own repository. It provides:

- `Searchlight::Sources::Stanford::Document`, a `SolrDocument` concern that reads the Cocina JSON stored on each parent;
- `Searchlight::Sources::Stanford::EmbedComponent`, which shows the PURL embed viewer on the item page (`config.show.embed_component`);
- a Traject configuration in `lib/searchlight/sources/stanford/` that maps harvested Cocina metadata to Solr fields.

These pieces load `cocina_display` only when they are used. Applications that use them should add `gem 'cocina_display'` to their Gemfile. The harvester's matching `stanford` source fetches metadata and files from PURL.

## Demo

[harvester/demo/README.md](harvester/demo/README.md) walks through harvesting 30 public items from the Stanford Digital Repository and searching them on a laptop, with the language models running locally in LM Studio.

## Development

The test suite runs against an application that [engine_cart](https://github.com/cbeer/engine_cart) generates in `.internal_test_app`, with Solr running in docker compose.

```sh
bundle install
bundle exec rake               # rubocop, then generate the test app, start Solr, load fixtures and run the specs
bundle exec rake searchlight:server   # run the test app with Solr and the fixtures at http://localhost:3000
```

Set `SOLR_PORT` if port 8983 is taken; the compose file and the rake tasks both read it:

```sh
SOLR_PORT=8984 bundle exec rake ci
```

The hybrid search handler sends a distributed request to the URL it was called with, so Solr has to listen on the same port inside the container as on the host, and that address has to be in `solr.security.allow.urls`. The bundled `compose.yaml` takes care of both.

LLM calls are stubbed in the specs, so no API key is needed to run them.

## License

Apache 2.0. See [LICENSE](LICENSE).
