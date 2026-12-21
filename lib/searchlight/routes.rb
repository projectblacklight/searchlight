# frozen_string_literal: true

module Searchlight
  # Draws Searchlight's routes into the host application:
  #
  #   concern :searchlight, Searchlight::Routes.new
  #   concerns :searchlight
  class Routes
    def call(mapper, _options = {})
      mapper.scope module: :searchlight do
        mapper.post '/mcp', to: 'mcp#index', as: :mcp
        mapper.resource :chat, only: %i[show create]
        mapper.resource :search_summary, only: :create
        mapper.resources :matching_excerpts, only: :index
      end
    end
  end
end
