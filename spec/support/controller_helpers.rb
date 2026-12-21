# frozen_string_literal: true

# The controller the chat and MCP services are given, for building record URLs and deciding access.
module ControllerHelpers
  def searchlight_controller
    @searchlight_controller ||= Searchlight::ChatsController.new.tap do |controller|
      controller.request = ActionDispatch::TestRequest.create
    end
  end

  RSpec.configure { |config| config.include self }
end
