# frozen_string_literal: true

require 'rails/generators'

# Builds the engine_cart test application: Blacklight, then Searchlight, configured for an index
# built with the Stanford source.
class TestAppGenerator < Rails::Generators::Base
  source_root File.expand_path('../../../spec/test_app_templates', __dir__)

  def run_blacklight_generator
    generate 'blacklight:install', '--skip-solr'
  end

  def run_searchlight_generator
    generate 'searchlight:install'
  end

  def install_test_catalog_controller
    copy_file 'catalog_controller.rb', 'app/controllers/catalog_controller.rb', force: true
  end

  def include_stanford_document
    inject_into_file 'app/models/solr_document.rb', after: "include Blacklight::Solr::Document\n" do
      "  include Searchlight::Sources::Stanford::Document\n"
    end
  end

  def add_seed_task
    copy_file 'searchlight_test.rake', 'lib/tasks/searchlight_test.rake'
  end

  def raise_on_missing_translations
    uncomment_lines 'config/environments/test.rb', /raise_on_missing_translations/
  end

  def configure_test_llm
    initializer 'searchlight_test.rb', <<~RUBY
      # frozen_string_literal: true

      # Specs stub every request to this API. Other environments read the SEARCHLIGHT_* variables.
      if Rails.env.test?
        Rails.application.config.searchlight.llm.api_base = 'http://llm.test/v1'
        Rails.application.config.searchlight.llm.api_key = 'test-key'
        Rails.application.config.searchlight.llm.chat_model = 'test-chat-model'
      end
    RUBY
  end
end
