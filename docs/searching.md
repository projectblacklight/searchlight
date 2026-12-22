# How searching works

Searchlight runs each catalog search with one of three strategies. It picks one from the wording of the query; users don't choose it.

| Strategy | Finds | Needs a query embedding |
| --- | --- | --- |
| `keyword` | Records whose metadata or full text contains the query's words | no |
| `vector` | Records with a passage close in meaning to the query | yes |
| `hybrid` | Both, merged into one ranking | yes |

## Choosing a strategy

`Searchlight::CatalogSearchClassifier` applies these rules in order. The first match wins.

| Query | Strategy | Example |
| --- | --- | --- |
| A question containing an exact term or a name | `hybrid` | `What does John Lynch say about his foundation?` |
| Any other question | `vector` | `How did athletes support young people?` |
| An exact term | `keyword` | `"marching band"`, `10.1000/xyz123` |
| Two to seven words, capitalized like a title | `keyword` | `Interview with John Lynch` |
| Contains a name | `hybrid` | `John Lynch youth foundation` |
| Eight or more words | `vector` | `programs that helped young athletes become leaders in their communities` |
| Anything else | `hybrid` | `football youth foundation` |

- A **question** starts with a word like "what", "how" or "is", or ends with a question mark.
- An **exact term** is a quoted phrase, a prefix such as `id:`, `doi:`, `isbn:` or `title:` followed by a value, a DOI, or one of your own [identifiers](#identifiers).
- A **name** is two capitalized words in a row.

The results page, the matching excerpts and the context carried into the chat all use the classifier, so they agree on the strategy. The chat and MCP tools don't use it for their own searches: the model passes a strategy to the catalog search tool, and passage search is always a vector search.

## Identifiers

Someone who searches for an identifier wants that one record. A hybrid search would also return records that are merely similar, and would need an embedding request. DOIs are recognized already. To have your own identifiers use keyword search too, add patterns for them:

```ruby
# config/initializers/searchlight.rb
Rails.application.config.searchlight.identifier_patterns = [/\A[a-z]{2}\d{3}[a-z]{2}\d{4}\z/i]
```

Anchor each pattern with `\A` and `\z` so that it matches only when the identifier is the whole query. A pattern only selects the strategy. The query is sent to Solr unchanged, so the identifier must be indexed in the form people type.

## Running the search

`Searchlight::SearchBuilderBehavior` turns the strategy into a Solr request. Records are indexed as parent documents with their passages nested beneath them, and a record is scored by its best-matching passage.

- **Keyword** searches the parent's metadata fields and the text of its passages.
- **Vector** embeds the query and compares it with the passage embeddings. It considers the 1,000 nearest records (`VECTOR_CANDIDATE_PARENTS`) that match the selected facets, and drops passages with a similarity below 0.8 (`VECTOR_MIN_RETURN`). Result and facet counts for a vector search therefore never exceed 1,000.
- **Hybrid** runs both and merges the two rankings with reciprocal rank fusion, in Solr's combined query handler (`/hybrid`). In the keyword half, a query of three or more words needs only 75% of them to match, rounded down.

Query embeddings are cached in `Rails.cache`. If the embedding API is unavailable, vector and hybrid searches fail unless the query's embedding is cached; keyword searches still work.
