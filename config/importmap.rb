# frozen_string_literal: true

pin 'searchlight', to: 'searchlight/index.js'
pin 'searchlight/translation', to: 'searchlight/translation.js'
pin_all_from File.expand_path('../app/javascript/searchlight/controllers', __dir__), under: 'searchlight/controllers'
pin 'dompurify', to: 'dompurify.js' # @3.5.2
pin 'marked', to: 'marked.js' # @18.4.2
