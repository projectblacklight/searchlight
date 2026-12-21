# frozen_string_literal: true

module Searchlight
  # A magnifying glass with a sparkle, marking controls that use AI.
  class AiIconComponent < ViewComponent::Base
    def initialize(classes:)
      @classes = classes
      super()
    end
  end
end
