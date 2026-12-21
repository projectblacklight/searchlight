# frozen_string_literal: true

namespace :searchlight_test do
  desc 'Replace the Solr index contents with the Searchlight test fixtures'
  task seed: :environment do
    fixtures = File.expand_path('../../../spec/fixtures/solr_documents.json', __dir__)
    solr = Blacklight.default_index.connection
    solr.delete_by_query('*:*')
    solr.update(data: File.read(fixtures), headers: { 'Content-Type' => 'application/json' }, params: { commit: true })
  end
end
