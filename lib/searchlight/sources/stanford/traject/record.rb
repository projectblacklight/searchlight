# frozen_string_literal: true

require 'cocina_display'

module Searchlight
  module Sources
    module Stanford
      # A Cocina record as Traject sees it.
      class Record
        def initialize(json)
          @json = json
        end

        def public_cocina
          @public_cocina ||= CocinaDisplay::CocinaRecord.from_json(@json, deep_compact: true)
        end
      end
    end
  end
end
