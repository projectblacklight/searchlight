# Stanford source

`Searchlight::Sources::Stanford` is the reference implementation for content from the Stanford Digital Repository (purl.stanford.edu). It is the example to follow when you write a source for your own repository. It provides:

- `Searchlight::Sources::Stanford::Document`, a `SolrDocument` concern that reads the Cocina JSON stored on each parent;
- `Searchlight::Sources::Stanford::EmbedComponent`, which shows the PURL embed viewer on the item page (`config.show.embed_component`);
- a Traject configuration in `lib/searchlight/sources/stanford/` that maps harvested Cocina metadata to Solr fields.

These pieces load `cocina_display` only when they are used. Applications that use them should add `gem 'cocina_display'` to their Gemfile. The harvester's matching `stanford` source fetches metadata and files from PURL. See [Writing your own source](../harvester/README.md#writing-your-own-source).
