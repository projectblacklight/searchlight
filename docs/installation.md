# Installation

## Requirements

- Ruby 4.0, Rails 8.1, Blacklight 9.3
- Solr 10.1
- An OpenAI-compatible API (for example a [LiteLLM](https://github.com/BerriAI/litellm) proxy) for embeddings and chat completions

## Add Searchlight to your application

Add the gem to your Gemfile:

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

## Next steps

1. [Connect Searchlight to an LLM](configuration.md#connecting-to-an-llm). The search, summary and chat features all need one.
2. [Fill the index](../harvester/README.md) with the harvester. If you index some other way, write the documents described in [The Solr index](solr-index.md).
3. [Name your collection](configuration.md#naming-your-collection), and see [Configuration](configuration.md) for everything else you can change.
