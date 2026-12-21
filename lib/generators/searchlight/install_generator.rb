# frozen_string_literal: true

require 'rails/generators'

module Searchlight
  # Adds Searchlight to a Blacklight application: run after blacklight:install.
  class InstallGenerator < Rails::Generators::Base
    source_root File.expand_path('templates', __dir__)

    class_option :controller, type: :string, default: 'catalog', desc: 'The Blacklight catalog controller'
    class_option :search_builder, type: :string, default: 'search_builder', desc: 'The Blacklight search builder'

    desc <<~DESC
      This generator makes the following changes to your application:
       1. Includes Searchlight::Controller in ApplicationController
       2. Includes Searchlight::Catalog in your catalog controller
       3. Includes Searchlight::SearchBuilderBehavior in your search builder
       4. Draws Searchlight's routes
       5. Imports Searchlight's JavaScript and CSS
       6. Copies the Solr configuration to solr/conf and points Blacklight at it
       7. Adds config/initializers/searchlight.rb
    DESC

    def include_controller_behavior
      inject_into_class 'app/controllers/application_controller.rb', 'ApplicationController', <<~RUBY.indent(2)
        # Searchlight's access hooks; see Searchlight::Controller
        include Searchlight::Controller
      RUBY
    end

    def include_catalog_behavior
      # After the configure_blacklight block, so the matching text follows the other index fields.
      insert_into_file "app/controllers/#{options[:controller]}_controller.rb", before: /^end\s*\z/ do
        "\n  include Searchlight::Catalog\n"
      end
    end

    def include_search_builder_behavior
      inject_into_file "app/models/#{options[:search_builder]}.rb", after: "include Blacklight::Solr::SearchBuilderBehavior\n" do
        "  include Searchlight::SearchBuilderBehavior\n"
      end
    end

    def add_routes
      route <<~RUBY
        concern :searchlight, Searchlight::Routes.new
        concerns :searchlight
      RUBY
    end

    def import_javascript
      append_to_file 'app/javascript/application.js', "import \"searchlight\"\n"
    end

    def import_stylesheet
      append_to_file 'app/assets/stylesheets/application.css', "@import url(\"searchlight/searchlight.css\");\n"
    end

    def copy_solr_config
      directory File.expand_path('../../../solr/conf', __dir__), 'solr/conf'
      copy_file 'compose.yaml', 'compose.yaml' unless File.exist?(File.join(destination_root, 'compose.yaml'))
      gsub_file 'config/blacklight.yml', %r{/solr/blacklight-core}, '/solr/searchlight'
    end

    def add_initializer
      copy_file 'searchlight.rb', 'config/initializers/searchlight.rb'
    end
  end
end
