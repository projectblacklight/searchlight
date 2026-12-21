# frozen_string_literal: true

require_relative 'record'

module Searchlight
  module Sources
    module Stanford
      # A Traject reader for a directory of Cocina JSON files, named by the
      # TRAJECT_INPUT_DIR environment variable.
      class JsonDirectoryReader
        include Enumerable

        def initialize(input_stream, settings)
          @input_stream = input_stream
          @settings = settings
        end

        def each
          return enum_for(:each) unless block_given?

          Dir.glob(File.join(ENV.fetch('TRAJECT_INPUT_DIR'), '*.json')).each do |filename|
            yield Record.new(File.read(filename))
          end
        end
      end
    end
  end
end
