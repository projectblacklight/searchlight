# frozen_string_literal: true

source 'https://rubygems.org'

gemspec path: File.expand_path(__dir__)

group :development, :test do
  gem 'capybara', '~> 3.40'
  gem 'engine_cart', '~> 2.7'
  gem 'rspec-rails', '~> 8.0'
  gem 'rubocop', '~> 1.93'
  gem 'rubocop-capybara', '~> 3.1'
  gem 'rubocop-rails', '~> 2.38'
  gem 'rubocop-rspec', '~> 3.11'
  gem 'rubocop-rspec_rails', '~> 2.34'
  gem 'selenium-webdriver', '~> 4.55'
  gem 'webmock', '~> 6.0'
end

# BEGIN ENGINE_CART BLOCK
# engine_cart: 2.7.0
# engine_cart stanza: 2.5.0
# the below comes from engine_cart, a gem used to test this Rails engine gem in the context of a Rails app.
file = File.expand_path('Gemfile',
                        ENV['ENGINE_CART_DESTINATION'] || ENV['RAILS_ROOT'] || File.expand_path('.internal_test_app',
                                                                                                File.dirname(__FILE__)))
if File.exist?(file)
  begin
    eval_gemfile file
  rescue Bundler::GemfileError => e
    Bundler.ui.warn '[EngineCart] Skipping Rails application dependencies:'
    Bundler.ui.warn e.message
  end
else
  Bundler.ui.warn "[EngineCart] Unable to find test application dependencies in #{file}, using placeholder dependencies"

  if ENV['RAILS_VERSION']
    if ENV['RAILS_VERSION'] == 'edge'
      gem 'rails', github: 'rails/rails'
      ENV['ENGINE_CART_RAILS_OPTIONS'] = '--edge --skip-turbolinks'
    else
      gem 'rails', ENV['RAILS_VERSION']
    end
  end
end
# END ENGINE_CART BLOCK
