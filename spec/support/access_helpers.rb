# frozen_string_literal: true

# Stand-ins for the application authorization that Searchlight::Controller connects to.
module AccessHelpers
  # An application policy: users who are logged in may read restricted chunks.
  class LoggedInChunkPolicy < Searchlight::ChunkPolicy
    def view_restricted?
      user.present?
    end
  end

  # The application uses LoggedInChunkPolicy, and a user is logged in.
  def sign_in
    allow(Searchlight.config).to receive(:chunk_policy).and_return('AccessHelpers::LoggedInChunkPolicy')
    allow_any_instance_of(ApplicationController).to receive(:searchlight_authorization_context).and_return(user: 'reader')
  end

  # The application has a login page.
  def offer_login
    allow_any_instance_of(ApplicationController).to receive(:searchlight_login_url) do |_controller, return_to:|
      "/login?#{{ return_to: }.to_query}"
    end
  end

  RSpec.configure do |config|
    config.include AccessHelpers, type: :request
    config.include AccessHelpers, type: :system
  end
end
