# frozen_string_literal: true

RSpec.describe Searchlight::Controller do
  before do
    allow(Searchlight.config).to receive(:chunk_policy).and_return('AccessHelpers::LoggedInChunkPolicy')
  end

  it 'builds the configured chunk policy for the current user' do
    controller = Class.new(ActionController::Base) do
      include Searchlight::Controller

      def current_user = 'reader'
    end.new

    expect(controller.send(:searchlight_chunk_policy)).to be_view_restricted
  end

  it 'builds the policy without a user in an application without authentication' do
    controller = Class.new(ActionController::Base) { include Searchlight::Controller }.new

    expect(controller.send(:searchlight_chunk_policy).user).to be_nil
  end
end
