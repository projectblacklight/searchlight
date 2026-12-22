# Searchlight Solr configuration

This is the Solr 10.1 configset for a Searchlight index.
`bin/rails generate searchlight:install` copies it to `solr/conf` in your
application. You can also point your Solr deployment at this directory.

Notable pieces:

- `schema.xml` defines parent/child (nested) documents. Parents carry object
  metadata (`doc_type_ssi:parent`); children carry text chunks
  (`chunk_text_tesi`) and their embedding in `vector`, a 768-dimension cosine
  `DenseVectorField`. If you change the embedding dimensions, change
  `knn_vector_768` to match.
- `solrconfig.xml` defines `/hybrid`, a `solr.CombinedQuerySearchHandler` with
  the `combined_query` component, which Searchlight uses for reciprocal rank
  fusion of the lexical and vector rankings.
- `solrconfig.xml` sets `ClassicIndexSchemaFactory`, so Solr reads `schema.xml`
  directly and the Schema API cannot change fields. Reload the collection after
  uploading changes.
