# Searchlight

**Let people ask your digital collections a question, and show them the page the answer came from.**

Much of what a collection holds is out of reach of a catalog search: a remark on page 40 of an oral history, a scene in an uncaptioned photograph, a report that never uses the word you searched for. Searchlight adds AI-assisted discovery to [Blacklight](https://github.com/projectblacklight/blacklight), so people can find material by what it says, shows and means.

![Search results for "How do salmon sharks keep their brains warm?", with an AI summary above the matching paper](docs/images/search-results.png)

## What it does

### Search by meaning as well as by keyword

"How did athletes support young people?" finds relevant passages even when they share no words with the question. A quoted phrase or an identifier still gets an exact match. Searchlight chooses the right kind of search for each query, so there is nothing for users to learn. [How searching works](docs/searching.md)

### Show why each result matched

Results include the passages that matched, with page numbers, so people can judge a result before they open it.

![A search result showing the matching passage from the paper's full text, with the search terms highlighted](docs/images/matching-passage.png)

### Summarize the results

A short AI overview describes the themes and collections on the current page of results.

### Chat with the collections

A research assistant searches the catalog and the full text, then answers with links to the pages it used. People can start from a question, or take a search and selected results into the conversation. It is instructed to answer only from your collections, and to say when they don't hold enough evidence.

![The chat answering "What did Paul Berg say about his early research?" with a link to the pages of his oral history](docs/images/chat.png)

### Open the collections to other AI tools

A built-in [Model Context Protocol](https://modelcontextprotocol.io) server lets AI clients such as Claude Code search the catalog and read its passages.

## Made for libraries and archives

- **Many kinds of material.** The included harvester indexes PDFs, OCR text, audio and video captions, and photographs, which a vision model describes.
- **Respect for access restrictions.** Restricted passages are hidden by default from excerpts, the chat and AI clients. You decide who may see them.
- **Your choice of models.** Use any OpenAI-compatible API, whether hosted or running on your own hardware.
- **Still your Blacklight application.** Searchlight is a Rails engine. Your catalog, facets and Solr index stay at the center, and you can change the interface text, the assistant's instructions and the metadata it uses.

## Try it

[The demo](harvester/demo/README.md) indexes 30 public items from the Stanford Digital Repository and searches them on your laptop, with the language models running locally.

## Documentation

**Set up**

- [Installation](docs/installation.md): requirements, and adding Searchlight to a Blacklight application
- [Configuration](docs/configuration.md): models, chat, access, interface text and all the settings

**Index your content**

- [Harvester](harvester/README.md): fetching, extracting, embedding and publishing your material, and connecting your own repository
- [The Solr index](docs/solr-index.md): the documents and fields Searchlight expects
- [Stanford source](docs/stanford.md): the reference implementation for a repository

**Learn more**

- [How searching works](docs/searching.md): how a search strategy is chosen and run
- [Development](docs/development.md): running the test suite and working on Searchlight

## License

Apache 2.0. See [LICENSE](LICENSE).
