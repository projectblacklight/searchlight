# frozen_string_literal: true

module Searchlight
  # Decides whether a user may read restricted chunks: those indexed with public_bsi: false. Users
  # who may not get search excerpts, chat evidence and MCP results drawn only from public chunks.
  #
  # Applications subclass this and name their class in config.searchlight.chunk_policy. The policy is
  # built with the controller's #searchlight_authorization_context, { user: current_user } by default.
  # The constructor and rule match Action Policy's, so an ActionPolicy::Base subclass that defines
  # #view_restricted? works as well.
  class ChunkPolicy
    attr_reader :user

    def initialize(user:)
      @user = user
    end

    # @return [Boolean] whether the user may read restricted chunks
    def view_restricted?
      false
    end
  end
end
