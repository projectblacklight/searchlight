# frozen_string_literal: true

require 'blacklight'
require 'importmap-rails'
require 'mcp'
require 'rsolr'
require 'commonmarker'
require 'stimulus-rails'
require 'turbo-rails'
require 'searchlight/version'
require 'searchlight/engine'
require 'searchlight/chat_fields'
require 'searchlight/routes'

# Semantic search, AI chat, and an MCP server for Blacklight applications.
module Searchlight
  # @return [ActiveSupport::OrderedOptions] the settings under config.searchlight; see Searchlight::Engine
  def self.config
    Rails.application.config.searchlight
  end

  # @return [Class] the Blacklight controller whose configuration Searchlight searches with
  def self.catalog_controller
    config.catalog_controller.constantize
  end

  # @return [Class] the Searchlight::ChunkPolicy (or compatible) class that decides access to restricted chunks
  def self.chunk_policy
    config.chunk_policy.constantize
  end
end
