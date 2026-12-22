# Demo: Searchlight on a laptop

This guide harvests 30 public items from the Stanford Digital Repository, indexes them into a local
Solr, and searches them with the Searchlight test application. Everything runs on your machine; the
language models run in [LM Studio](https://lmstudio.ai).

The items in [`manifest.csv`](manifest.csv) cover each kind of content the Stanford source handles:

| Kind | Items | Text comes from |
| --- | --- | --- |
| Images | 8 photographs from Hopkins Marine Station | A vision model's description of each image |
| Videos | 7 oral histories and Nuremberg trial films | Transcript PDFs or WebVTT captions |
| Documents | 8 reports, articles and theses | PDF text |
| Books | 7 trial exhibits, newsletters and papers | Page-level OCR (ALTO) |

[`stanford.env`](stanford.env) is the configuration both halves read.

## 1. Install the prerequisites

- Docker, for Solr
- Ruby 4.0 with Bundler
- [uv](https://docs.astral.sh/uv/), for the Python harvester
- LM Studio, with its command-line tool `lms`

Load the models and start LM Studio's server:

```shell
lms get nomic-ai/nomic-embed-text-v1.5
lms get qwen/qwen3-vl-8b
lms load text-embedding-nomic-embed-text-v1.5
lms load qwen/qwen3-vl-8b --context-length 32768
lms server start
```

The chat needs the larger context: its searches can fill 8,192 tokens, and the model may then leave out
its citations.

Load both models before harvesting. If LM Studio loads them on demand instead, it may unload one model
to serve a request for the other, and requests waiting for the unloaded model fail. `retry --failed`
picks those items up again.

`nomic-embed-text-v1.5` makes 768-dimensional embeddings, the size the Solr schema expects.
`qwen3-vl-8b` describes the images and answers chat questions with tool calls. To use other models,
or a hosted OpenAI-compatible API, edit `stanford.env`. If you change the embedding model, its
dimensions must still be 768.

## 2. Start Solr

From the repository root:

```shell
docker compose up --detach --wait solr
```

If port 8983 is taken, prefix this and every later command with `SOLR_PORT=8984`, and change the port in
`SOLR_URL` in `stanford.env` to match.

## 3. Harvest

From `harvester/`:

```shell
uv sync
bundle install
uv run --env-file demo/stanford.env searchlight-harvest run --manifest demo/manifest.csv --workers 4
```

The harvester downloads each item's metadata and files from purl.stanford.edu, extracts and chunks the
text, describes the images, and embeds every chunk. It saves its work in `.searchlight-harvest/`, so
running it again only redoes what failed or changed. To see what failed and try again:

```shell
uv run --env-file demo/stanford.env searchlight-harvest status --failed
uv run --env-file demo/stanford.env searchlight-harvest retry --failed
```

## 4. Publish to Solr

```shell
uv run --env-file demo/stanford.env searchlight-harvest publish --manifest demo/manifest.csv
```

Solr makes the documents searchable within a minute.

## 5. Run the application

From the repository root, load the same configuration into the environment and start the test
application:

```shell
set -a; source harvester/demo/stanford.env; set +a
bundle install
bundle exec rake searchlight:demo
```

The first run generates the application in `.internal_test_app`. Then open http://localhost:3000.

`rake searchlight:demo` leaves the index alone. `rake searchlight:server` and `rake ci` replace
everything in Solr with the test fixtures. After running either of them, publish again with `--force`, since
the harvester otherwise skips documents it has already published:

```shell
uv run --env-file demo/stanford.env searchlight-harvest publish --manifest demo/manifest.csv --force
```

## 6. Try it

Searchlight decides whether a query is a keyword, semantic or hybrid search. Some queries to try:

- `intertidal` finds the Hopkins photographs from what the vision model saw in them.
- `How do salmon sharks keep their brains warm?` finds the passage in the shark paper.
- `Nazi Plan` matches the film's captions.
- `parole hearings natural language processing` finds the thesis by meaning.
- `ACLU newsletter` and then the AI summary above the results.

On a results page, **Ask AI about these results** opens the chat with the search as its starting
point. Or go straight to http://localhost:3000/chat and ask, for example, *What did Paul Berg say
about his early research?* The answer cites the passages it used.

To search the demo from an MCP client such as Claude Code:

```shell
claude mcp add --transport http searchlight http://localhost:3000/mcp
```

## Start over

```shell
docker compose down                        # deletes the Solr index
rm -rf harvester/.searchlight-harvest      # deletes the harvested files and build state
```
