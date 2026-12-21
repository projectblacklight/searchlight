# frozen_string_literal: true

# Stand-ins for the application authorization that Searchlight::Controller's hooks connect to.
module AccessHelpers
  # The current user may view restricted chunks.
  def sign_in
    allow_any_instance_of(ApplicationController).to receive(:can_view_restricted_chunks?).and_return(true)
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
