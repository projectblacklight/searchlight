# The Solr index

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

Beyond these, the parent fields are up to you: configure them in `CatalogController` as usual. You can also choose which ones [the chat and MCP tools](configuration.md#chat-fields) and [the AI summary](configuration.md#ai-summary) use.

The Solr configuration is in [`solr/conf`](../solr/conf/README.md).
