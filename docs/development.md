# Development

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
