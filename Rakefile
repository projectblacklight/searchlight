# frozen_string_literal: true

require 'bundler/setup'
require 'bundler/gem_tasks'
require 'rspec/core/rake_task'
require 'rubocop/rake_task'
require 'engine_cart/rake_task'

ENV['ENGINE_CART_RAILS_OPTIONS'] ||= '--skip-git --skip-keeps --skip-action-mailbox --skip-action-text --skip-active-storage ' \
                                     '--skip-action-cable --skip-rubocop --skip-brakeman --skip-ci --skip-kamal ' \
                                     '--skip-thruster --skip-solid --skip-docker --skip-devcontainer --skip-jbuilder'

RSpec::Core::RakeTask.new(:spec)
RuboCop::RakeTask.new(:rubocop)

desc 'Lint the ERB templates with Herb'
task :herb do # rubocop:disable Rails/RakeEnvironment -- an engine has no :environment task
  sh 'npm run --silent lint:erb'
end

desc 'Run rubocop and Herb'
task lint: %i[rubocop herb]

SOLR_URL = ENV.fetch('SOLR_URL', "http://127.0.0.1:#{ENV.fetch('SOLR_PORT', '8983')}/solr/searchlight")

def solr_up?
  system('curl', '--silent', '--fail', '--output', File::NULL, "#{SOLR_URL}/admin/ping")
end

# Runs the block with the docker compose Solr running, starting (and afterwards stopping) it
# unless it is already up.
def with_solr
  return yield if solr_up?

  begin
    system('docker compose up --detach --wait solr', exception: true)
    sleep 1 until solr_up?
    yield
  ensure
    system('docker compose stop solr', exception: true)
  end
end

namespace :searchlight do
  desc 'Index the test fixtures into Solr'
  task fixtures: ['engine_cart:generate'] do
    within_test_app do
      system('bin/rails searchlight_test:seed', exception: true)
    end
  end

  desc 'Run the test application against the documents already in Solr, at http://localhost:3000'
  task demo: ['engine_cart:generate'] do
    with_solr do
      within_test_app do
        system('bin/dev')
      end
    end
  end

  desc 'Run the test application, with Solr and the fixtures, at http://localhost:3000'
  task server: ['engine_cart:generate'] do
    with_solr do
      Rake::Task['searchlight:fixtures'].invoke
      within_test_app do
        system('bin/dev')
      end
    end
  end
end

desc 'Generate the test application, index the fixtures, and run the specs'
task ci: ['engine_cart:generate'] do
  with_solr do
    Rake::Task['searchlight:fixtures'].invoke
    Rake::Task['spec'].invoke
  end
end

task default: %i[lint ci]
