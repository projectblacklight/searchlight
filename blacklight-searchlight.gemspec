# frozen_string_literal: true

require_relative 'lib/searchlight/version'

Gem::Specification.new do |spec|
  spec.name        = 'blacklight-searchlight'
  spec.version     = Searchlight::VERSION
  spec.authors     = ['Project Blacklight']
  spec.summary     = 'Semantic search, AI chat, and an MCP server for Blacklight applications'
  spec.description = 'A Blacklight engine that adds hybrid lexical/vector search, matching excerpts, ' \
                     'AI result summaries, a retrieval-augmented chat, and a Model Context Protocol endpoint ' \
                     'over a Solr index of chunked, embedded documents.'
  spec.homepage    = 'https://github.com/projectblacklight/searchlight'
  spec.license     = 'Apache-2.0'
  spec.required_ruby_version = '>= 4.0'

  spec.metadata['source_code_uri'] = spec.homepage
  spec.metadata['rubygems_mfa_required'] = 'true'

  spec.files = Dir['{app,config,lib,solr,vendor}/**/*', 'LICENSE', 'README.md']

  spec.add_dependency 'blacklight', '~> 9.3'
  spec.add_dependency 'commonmarker', '~> 3.1'
  spec.add_dependency 'importmap-rails', '~> 2.2'
  spec.add_dependency 'mcp', '~> 1.14'
  spec.add_dependency 'rails', '~> 8.1'
  spec.add_dependency 'rsolr', '~> 3.0'
  spec.add_dependency 'stimulus-rails', '~> 1.3'
  spec.add_dependency 'turbo-rails', '~> 2.0'
end
