# Searchlight harvester

`searchlight-harvest` builds the Solr documents that Searchlight searches. It
reads a manifest of object ids, fetches each object's metadata and files from a
repository, and turns them into nested parent/child Solr documents with one
embedded chunk of text per child.

It is a command-line program. The Rails engine never calls it; the two share
only the Solr index (see `../solr/conf/`) and the LLM settings described under
[Configuration](#configuration).

The pipeline has four broad phases:

1. **Acquire**: read the manifest, fetch each object's metadata record, and
   download validated source files.
2. **Prepare**: map metadata to Solr fields, extract text, and split it into
   overlapping chunks.
3. **Enrich**: generate a semantic vector embedding for every chunk.
4. **Index**: create nested parent/child Solr documents and publish them.

Every build stage is checkpointed and resumable. Publishing is a separate,
explicit command.

The repository-specific parts (where metadata comes from, which files to index,
how to download them, how to map metadata to fields) live behind a
[source](#writing-your-own-source). The default source harvests the Stanford
Digital Repository.

## Quick start

Install Python dependencies with [uv](https://docs.astral.sh/uv/). The default
Stanford source maps metadata with Traject, so it also needs Ruby and Bundler:

```shell
cd harvester
uv sync
bundle install
```

Build the corpus, inspect failures, and retry them:

```shell
export SEARCHLIGHT_LLM_API_BASE=https://llm.example.edu
export SEARCHLIGHT_LLM_API_KEY=<key>
uv run searchlight-harvest run --manifest manifest.csv --workers 7

uv run searchlight-harvest status --failed
uv run searchlight-harvest retry --failed
```

To try it with 30 sample items and local models in LM Studio, see [the demo guide](demo/README.md):

```shell
uv run --env-file demo/stanford.env searchlight-harvest run --manifest demo/manifest.csv
```

Building creates local Solr JSON documents. It does not write to Solr. Publish
them after reviewing the build:

```shell
docker compose up -d   # from the repository root: Solr 10.1, core "searchlight"
uv run searchlight-harvest publish \
  --manifest manifest.csv --target http://localhost:8983/solr/searchlight
```

## Configuration

| Variable | Purpose |
| --- | --- |
| `SEARCHLIGHT_LLM_API_BASE` | Base URL of an OpenAI-compatible API, with or without `/v1`. Needed by `run`, `retry` and `rebuild`. |
| `SEARCHLIGHT_LLM_API_KEY` | Bearer token for that API. |
| `SEARCHLIGHT_EMBEDDING_MODEL` | Embedding model (default `gemini-embedding-2`). |
| `SEARCHLIGHT_EMBEDDING_DIMENSIONS` | Embedding dimensions (default `768`). Must match the Solr schema's vector field. |
| `SEARCHLIGHT_VISION_MODEL` | Model that describes images (default `gemini-3.8-flash`). |
| `SEARCHLIGHT_HARVEST_SOURCE` | Source implementation as `module.path:ClassName` (default `searchlight_harvest.sources.stanford:StanfordSource`). |
| `SOLR_URL` | Default `--target` for `publish`. |

The Rails engine reads the same `SEARCHLIGHT_LLM_*` and `SEARCHLIGHT_EMBEDDING_*`
variables, so queries are embedded with the same model and dimensions as the
documents.

Embeddings are requested from `POST /v1/embeddings` in batches of up to 50,
with at most two requests in flight across all workers. Each input is formatted
as `title: <title> | text: <chunk>`, where the title is the mapped
`title_display_tesi`. A question-answering client must format query text as
`task: question answering | query: <question>`. Images are described through
`POST /v1/chat/completions` with the image sent as a data URI.

The Stanford source adds its own variables; see
[The Stanford source](#the-stanford-source).

## Pipeline overview

Each phase is made of one or more stages: `source`, `download`, `metadata`,
`extract`, `chunk`, `embed` and `document`. Every stage reads from and writes to
the state directory (`.searchlight-harvest/` by default) and records its
outcome in the SQLite database `state.sqlite3`.

### Where data lives

| Location | Contents |
| --- | --- |
| `state.sqlite3` → `objects` | One row per object id: manifest membership, source fingerprint, cache validators (ETag, Last-Modified, last check time), and the current version directory. |
| `state.sqlite3` → `source_files` | The selected file inventory, with size, checksums, access and version. |
| `state.sqlite3` → `stage_state` | One row per object and stage: status, input and output fingerprints, stage signature, and artifact path. This is the build cache index. |
| `state.sqlite3` → `attempts`, `runs` | A history of every stage attempt and every `run`. |
| `state.sqlite3` → `publications` | One row per object and Solr target URL: the published document fingerprint and status. |
| `sources/<id>/record.json` | The most recently fetched metadata record for an object. |
| `versions/<id>/<source fingerprint>/` | The build artifacts for one version of an object. |
| `logs/<run id>/<id>/<stage>.jsonl` | Per-attempt event logs. |

A version directory holds `record.json`, `files.json` (the selection: the
extraction strategy and the selected file descriptors), `files/` (downloads),
`metadata.json`, `markdown/`, `chunks.parquet`, `embeddings.parquet` and
`solr.json`.

The **source fingerprint** is a SHA-256 of the complete metadata record
together with the selection. Any change to an object, including a
metadata-only change, produces a new source fingerprint and therefore a new
version directory. Earlier version directories are left in place until they
are pruned.

### Cache keys

A build stage is skipped when its `stage_state` row shows that it:

1. succeeded;
2. was given the same **input fingerprint**, which is the output fingerprint of
   the preceding stage (the first stage after `source` receives the source
   fingerprint);
3. ran with the same **stage signature**, a version string in
   `searchlight_harvest/stages.py` that changes whenever a stage's behavior
   changes (the `metadata` signature and the selection rules' signature come
   from the source); and
4. wrote its artifact inside the current version directory.

An output fingerprint is the SHA-256 of the stage's artifact file, or of the
names and contents of every file in its artifact directory. Because the
fingerprints form a chain, a stage whose output changes causes every later
stage to run again, while a stage whose output is identical lets later stages
remain current.

A new version directory starts with no current stages. To avoid repeating
expensive work after a metadata-only change, the download, extract and embed
stages also look in the object's earlier version directories for reusable
results.

### Acquire

**Manifest reconciliation.** `run` reads the manifest, removes suppressed ids,
and marks each object as present or absent. Before queuing work it compares
every object's `stage_state` rows against the cache keys above, so fully
current objects are counted as complete without being processed.

**Source (`source`).** Asks the source for the object's metadata record, stores
it in `sources/<id>/record.json`, then asks the source to list the object's
files and select the ones to index.

- Cache key: the object id. The cached record is reused without a request if
  its SHA-256 still matches the recorded one, it was checked within the last
  seven days, and the source's `selection_signature` is unchanged. Otherwise
  the source is given the stored ETag and Last-Modified values so it can make
  a conditional request; a "not modified" answer keeps the cached record.
- Output: the source fingerprint. When it changes, all downstream stages are
  reset to pending and the object is built into a new version directory.

**Download (`download`).** Streams each selected file from the source into
`files/` and validates its size and every checksum the descriptor carries.
When a descriptor names a derivative (such as a resized JPEG of a JP2), the
derivative is downloaded instead, and `files/derivatives.json` records the
original file's checksums and the derivative spec, because the checksums
describe the original.

- Cache key: the source fingerprint plus the `download` signature.
- Reuse: a file already present with matching checksums is kept, and a
  matching file in an earlier version directory is hard-linked (or copied)
  instead of downloaded again. A derivative is reused when an earlier version
  recorded the same original checksums and spec.
- Integrity failures report every expected and calculated value. The invalid
  download is deleted unless `--keep-failed-downloads` is given, in which case
  it is kept beside the intended file with an `.invalid` suffix.
- Output fingerprint: the contents of `files/`.

### Prepare

**Metadata (`metadata`).** Asks the source to map the record to Solr fields
and writes them to `metadata.json`.

- Cache key: the download output fingerprint plus the source's
  `metadata_signature`.

**Extract (`extract`).** Converts the selected files to Markdown in
`markdown/` with the strategy the source chose:

| Strategy | Input | Extraction |
| --- | --- | --- |
| `alto` | One ALTO XML file per page | The text of each page's ALTO. |
| `pdf` | PDFs | PyMuPDF4LLM text extraction, without OCR. |
| `image_description` | Images (usually derivatives) | A vision model describes each image. The prompt includes the object's mapped title (`title_display_tesi`) and subjects (`topic_ssim`, `geographic_ssim`, `era_ssim`), asks for only what is visible plus any legible text, and forbids identifying people. |
| `captions` | WebVTT files | One cue per line, a new paragraph at each change of speaker, and sound-only cues such as `(silence)` dropped. |

`markdown/pages.json` maps each Markdown file to its source file and pages.

- Cache key: the metadata output fingerprint plus the signature of the
  selected strategy.
- Reuse: `markdown/extract.json` records the strategy signature and a
  fingerprint of the downloaded files and page numbers. If an earlier version
  directory has an identical marker, its Markdown is copied. Descriptive
  metadata is not part of this key, except that image descriptions are
  regenerated when the title or subjects in their prompt change.

**Chunk (`chunk`).** Splits each Markdown file into overlapping chunks (1,500
characters with 200 characters of overlap), adds one chunk rendered from
`metadata.json` (less the source's `metadata_text_excluded_fields`), and
writes `chunks.parquet`. A chunk that crosses a page break lists every page it
spans, plus the character offset in the chunk text where each page starts.

Files that each hold one page of the object's page sequence (ALTO pages and
one-page PDFs) are joined and split as one text, so chunks overlap across page
breaks. A joined run ends where a page has no indexed file and where access
changes between public and restricted, so no chunk mixes public and restricted
text.

### Enrich

**Embed (`embed`).** Embeds every chunk and writes `embeddings.parquet`.

- Cache key: the chunk output fingerprint plus the `embed` signature, which
  names the model and dimensions.
- Checkpoint: vectors are saved as they arrive in
  `embeddings.checkpoint.sqlite3`. A failed or interrupted stage resumes with
  only the missing chunks.
- Reuse: missing vectors are looked up by exact input text in the
  `embeddings.parquet` files of earlier version directories made with the
  same signature.

### Index

**Document (`document`).** Combines `metadata.json` and `embeddings.parquet`
into `solr.json`: one parent document carrying the metadata and the source
fingerprint (`pipeline_fingerprint_ss`), with one child document per chunk.
Each child carries:

- `chunk_text_tesi` and its vector;
- `filename_ss`: the file the chunk came from (for captions, the media file
  they accompany);
- `pages_ism`: every page the chunk spans, and `page_start_offsets_ism`: where
  each of those pages starts in `chunk_text_tesi`. `page_ss` (deprecated)
  repeats the first page;
- `caption_file_ss`, `start_seconds_i` and `end_seconds_i` for caption chunks;
- `public_bsi`: `true` for the metadata chunk and for chunks from public files,
  `false` for restricted ones. Filter anonymous searches with
  `fq=public_bsi:true`.

**Publish (`publish` command).** Not a build stage, and never run by `run`.
It first deletes suppressed objects from the target, then sends each ready
`solr.json` as a delete-then-add of the whole nested document, in batches of
up to 25 objects or 25 MB (`--batch-size`, `--max-batch-mb`). Updates use
`commitWithin=60000` rather than hard commits.

- Cache key: the object id and target URL. An object is skipped when its last
  publication to that target succeeded with the same `solr.json` fingerprint;
  `--force` ignores this. Each target is tracked independently.

## Commands

Global options come before the command:

| Option | Default | Purpose |
| --- | --- | --- |
| `--state-dir` | `.searchlight-harvest` | Where all state is kept. Only one build or publish may use it at a time. |
| `--source` | `$SEARCHLIGHT_HARVEST_SOURCE` or the Stanford source | The source implementation. |
| `--suppressed` | `suppressed.csv` | The suppressed id list. |

| Command | Purpose |
| --- | --- |
| `merge-manifests IN... --output manifest.csv` | Merge CSV exports into one sorted, deduplicated manifest, dropping suppressed ids. Each row's first value the source recognizes as an id is used. |
| `plan --manifest M` | Preview additions, omissions and known failures. |
| `run --manifest M [--object-id ID]... [--workers N]` | Build documents. Exits nonzero when an object fails, so it suits cron. |
| `status [--failed] [--object-id ID] [--stage S]` | Show stage state. |
| `retry --failed \| --object-id ID...` | Rebuild failed objects. |
| `rebuild --object-id ID --from STAGE` | Rebuild one object from a stage. |
| `publish --manifest M --target URL` | Publish ready documents (`--target` defaults to `$SOLR_URL`; `--insecure` disables TLS verification for a trusted local tunnel). |
| `suppress [--object-id ID]... [--target URL]...` | Suppress objects; see below. |
| `forget --object-id ID... \| --from-file F [--target URL]...` | Remove objects from the manifest and purge their local state without suppressing them, for objects that were listed by mistake or are not yet available. |
| `prune --failed-before YYYY-MM-DD` | Remove old non-current version directories. |

`run`, `retry` and `rebuild` take `--workers`, `--keep-failed-downloads` and
`--no-progress`. Press Ctrl-C once to cancel queued work; running the command
again resumes from completed stages.

Switching to a different manifest marks omitted objects as absent but does not
delete their artifacts or their documents in Solr.

### Suppressed objects

Suppress an object when it must be removed from every Solr environment and
never harvested again. The committed suppressed list is the only record kept
of it:

```csv
id,suppressed_on
obj-123,2026-10-20
```

```shell
uv run searchlight-harvest suppress \
  --object-id obj-123 --target http://localhost:8983/solr/searchlight
```

`suppress` adds new ids to the list and then makes everything agree with the
whole list: it removes suppressed rows from the manifest, deletes their state,
cached records, artifacts and logs, and deletes their documents from every
`--target`. Every step is idempotent, so other machines catch up by running
`suppress` without `--object-id`. `publish`, `run`, `plan` and
`merge-manifests` also exclude suppressed ids.

## Writing your own source

A source is a subclass of `searchlight_harvest.source.Source`. Select it with
`--source my_package.my_module:MySource` or `SEARCHLIGHT_HARVEST_SOURCE`. It
must be importable in the harvester's environment (for example, add your
package as a dependency, or install it with `uv pip install`).

The source is constructed with no arguments once per worker process, so read
configuration from the environment in `__init__`. Raise
`searchlight_harvest.core.StageError` for a permanent failure and
`TransientStageError` (optionally with `retry_after` seconds) for one that
should be retried, such as HTTP 429 or 5xx. Other exceptions are classified
automatically (network errors are transient).

The types the interface uses are in `searchlight_harvest/source.py`:

- `FileDescriptor`: one file, in repository-neutral terms (see below).
- `Derivative(filename, spec)`: a rendition to download in place of a file.
- `Access`: `PUBLIC`, `RESTRICTED` or `UNAVAILABLE`.
- `Strategy`: `ALTO`, `PDF`, `IMAGE_DESCRIPTION` or `CAPTIONS`.
- `Selection(strategy, files)`: the files to index and how.
- `Validators(etag, last_modified)` and `MetadataResponse(record, validators)`.

`tests/fake_source.py` is a complete in-memory source used by the test suite,
and `searchlight_harvest/sources/stanford.py` is the production example used
below.

### Class attributes

```python
class StanfordSource(Source):
    selection_signature = "image-iiif-v1-prefer-complete-book-alto-v2-..."
    metadata_signature = "traject-stanford-v1"
    metadata_text_excluded_fields = frozenset({"cocina_ss", "all_search_tesi"})
```

- `selection_signature`: change it whenever `list_files` or `select_files`
  would choose differently. Objects are re-selected and rebuilt where the
  selection changed, even inside the seven-day recheck window.
- `metadata_signature`: change it whenever `map_metadata` would produce
  different fields. Every object's `metadata` stage reruns.
- `metadata_text_excluded_fields`: mapped fields to leave out of the embedded
  metadata chunk, such as a stored copy of the raw record.

### `normalize_id(value: str) -> str | None`

Return the canonical object id found in a manifest cell or CLI argument, or
`None` if the value is not an id. Ids name directories and Solr documents, so
they must be safe file names. Stanford accepts `druid:bc123df4567` or
`bc123df4567` and returns the bare, lower-case druid.

### `fetch_metadata(object_id, validators) -> MetadataResponse`

Fetch the object's raw metadata record: a JSON-serializable dict. The core
caches it, includes it in the source fingerprint, and passes it to the other
methods.

`validators` is `None` when there is no valid cached record. Otherwise it holds
the ETag and Last-Modified values returned by the previous fetch, and the
source may make a conditional request. Return `MetadataResponse(None,
validators)` when the record is unchanged; the core keeps its cached copy and
merges any validators you omit with the stored ones. Return the validators of
every response so the next request can be conditional. Sources without
validators can always return `MetadataResponse(record, Validators())`.

Stanford GETs `https://purl.stanford.edu/<druid>.json` with `If-None-Match` or
`If-Modified-Since`, returns `None` on 304, raises `TransientStageError` on
429 and 5xx, and checks that the Cocina `externalIdentifier` matches the
requested druid.

### `list_files(object_id, record) -> list[FileDescriptor]`

Describe every file of the object. Fill in what your repository knows:

| Field | Meaning |
| --- | --- |
| `file_id` | A stable id for the file within the object. |
| `filename` | The file's name. Downloads are stored under a traversal-safe form of it. |
| `mime_type` | Its media type. |
| `access` | `PUBLIC` files are indexed with `public_bsi:true`, `RESTRICTED` with `false`. `UNAVAILABLE` files should not be selected. |
| `use` | Its role, such as `transcription` or `caption`. |
| `size`, `checksums` | Expected size and hex digests keyed by `hashlib` algorithm name (`{"sha1": ..., "md5": ...}`). Every one given is verified on download. |
| `version` | The repository's version of the file, if any. |
| `page` | Its 1-based position in the object's page sequence. Chunks record it in `pages_ism`. |
| `resource_id`, `resource_type` | The structural unit holding it (page, image, media). |
| `language` | Its language tag (used to prefer a caption track). |
| `media_filename` | For a caption track, the media file it accompanies; caption chunks put it in `filename_ss`. |
| `derivative` | `Derivative(filename, spec)` to download a rendition instead of the file. |

Stanford walks the Cocina `structural.contains` resources, maps
`access.view` `world` to `PUBLIC` and `stanford` to `RESTRICTED`, numbers page
resources (and image resources in image objects) in order, links each VTT file
to the playable media in its resource, and gives each JP2 in an image object a
`Derivative("<stem>.jpg", "<iiif size>")` that fits in 1,536 pixels.

### `select_files(record, files) -> Selection`

Choose the files to index and the strategy that extracts them. One strategy
applies to the whole object. The core fails an object whose selection is
empty. What each strategy expects of its files:

- `ALTO`: one ALTO XML file per page, each with a `page`.
- `PDF`: PDFs. A one-page PDF with a `page` is joined with its neighbors when
  chunking.
- `IMAGE_DESCRIPTION`: JPEG or PNG images, usually via a `derivative`, each
  with a `page` so its description is numbered in order.
- `CAPTIONS`: WebVTT files, each with `media_filename`.

Stanford's rules, in order: JP2 images for image objects
(`IMAGE_DESCRIPTION`); page ALTO when every page of a book has one (`ALTO`);
for media objects, PDF transcripts (`use == "transcription"`) or else one
caption track per media file, preferring English (`PDF` or `CAPTIONS`);
otherwise the object's PDFs (`PDF`). Only `PUBLIC` and `RESTRICTED` files are
selected.

### `stream_file(object_id, file) -> Iterator[bytes]`

Yield the content of a selected file, or of its derivative when
`file.derivative` is set. The core writes the chunks to disk while hashing
them and checks the size and checksums afterwards, so the source only needs to
stream. A derivative is not checked against the descriptor's checksums; check
its format yourself if a bad response could otherwise slip through.

Stanford streams `https://stacks.stanford.edu/file/<druid>/<filename>`, or the
IIIF URL `.../image/iiif/<druid>%2F<stem>/full/<spec>/0/default.jpg` for a
derivative. It sends `Authorization: Bearer $STACKS_TOKEN` when the token is
set, rejects redirects to a login page, and checks that a derivative starts
with the JPEG signature.

### `map_metadata(object_id, record) -> dict`

Map the record to the parent document's Solr fields; the result is written to
`metadata.json`. The core adds `id`, `doc_type_ssi`, `pipeline_fingerprint_ss`
and the child documents. Use the field names in `../solr/conf/schema.xml`. The
core reads `title_display_tesi` for the embedding title and image prompt, and
`topic_ssim`, `geographic_ssim` and `era_ssim` for the image prompt.

Stanford shells out to Traject; see below.

### `close()`

Optional. Release connections, such as a `requests.Session`.

## The Stanford source

`searchlight_harvest.sources.stanford:StanfordSource` is the default. It reads:

| Variable | Purpose |
| --- | --- |
| `STACKS_TOKEN` | Stacks service token, sent as `Authorization: Bearer <token>`. Without it only public (`world`) files download. |
| `SEARCHLIGHT_TRAJECT_CONFIG` | Traject configuration (default `../lib/searchlight/sources/stanford/traject_config.rb`). |
| `SEARCHLIGHT_TRAJECT_GEMFILE` | Gemfile with Traject and its dependencies (default `harvester/Gemfile`). |

Metadata mapping runs
`bundle exec traject -c <config>` with `BUNDLE_GEMFILE` set to the Gemfile and
`TRAJECT_INPUT_DIR` set to a temporary directory holding the Cocina record.
The configuration and its macros live in the gem under
`lib/searchlight/sources/stanford/` as plain Ruby run by the `traject` CLI,
namespaced `Searchlight::Sources::Stanford`; they use `cocina_display` from
`harvester/Gemfile` and are not loaded by Rails. Run `bundle install` in
`harvester/` before building.

## Development

```shell
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Tests stub all network access. The test that runs Traject against a real
Cocina fixture is skipped when `bundle` is not installed.

Module responsibilities:

| Module | Responsibility |
| --- | --- |
| `cli.py` | Command-line parsing and commands. |
| `source.py` | The source interface and its types. |
| `sources/stanford.py` | The Stanford Digital Repository source. |
| `pipeline.py`, `planner.py`, `services.py` | Scheduling objects across worker processes and running their stages. |
| `records.py` | Fetching and caching metadata records, conditional requests, the seven-day recheck. |
| `download.py`, `metadata.py`, `extract_*.py`, `chunk.py`, `embed.py`, `create_solr_document.py` | The build stages. |
| `stages.py` | Stage names, signatures and the currency rule. |
| `state.py` | The SQLite state store. |
| `publisher.py` | Publishing to Solr. |
| `manifests.py`, `suppressed.py` | Manifests and the suppressed list. |
| `llm.py` | OpenAI-compatible API settings and error handling. |
| `core.py` | Settings, fingerprints, locking, process pools and shared helpers. |
