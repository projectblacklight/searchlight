# frozen_string_literal: true

# Structured log lines for Searchlight's LLM, embedding, MCP, and Solr requests. The query
# embedding and first Solr request of each request are also kept in Searchlight::Current, so the
# results page can report them.

ActiveSupport::Notifications.subscribe('llm_request.searchlight') do |event|
  payload = event.payload
  error_class, error_message = payload[:exception]
  log_data = {
    event: event.name,
    outcome: error_class ? 'error' : 'success',
    duration_ms: event.duration.round(1),
    **payload.slice(:first_content_token_ms, :model, :operation, :input_count, :input_characters,
                    :instruction_present, :dimensions, :http_status, :request_id, :response_id,
                    :prompt_tokens, :completion_tokens, :total_tokens, :finish_reason, :stream_complete),
    error_class: error_class,
    error_message: error_message
  }.compact

  Rails.logger.public_send(error_class ? :warn : :info, log_data.to_json)
end

ActiveSupport::Notifications.subscribe('start_mcp_tool.searchlight') do |event|
  Rails.logger.info({ event: event.name, **event.payload.slice(:tool_name, :input, :request_id) }.compact.to_json)
end

ActiveSupport::Notifications.subscribe('mcp_tool.searchlight') do |event|
  payload = event.payload
  error_class = payload[:exception]&.first
  failed = error_class || payload[:tool_error]
  log_data = {
    event: event.name,
    outcome: failed ? 'error' : 'success',
    duration_ms: event.duration.round(1),
    **payload.slice(:tool_name, :input, :results, :request_id),
    error_class: error_class
  }.compact

  Rails.logger.public_send(failed ? :warn : :info, log_data.to_json)
end

ActiveSupport::Notifications.subscribe('query_embedding.searchlight') do |event|
  error_class = event.payload[:exception]&.first
  # The results page reports the first lookup, which is the one the catalog search made.
  Searchlight::Current.embedding_lookup ||= { duration_ms: event.duration, cached: event.payload[:cached] } unless error_class

  Rails.logger.public_send(
    error_class ? :warn : :info,
    {
      event: event.name,
      outcome: error_class ? 'error' : 'success',
      duration_ms: event.duration.round(1),
      cached: event.payload[:cached],
      error_class: error_class
    }.compact.to_json
  )
end

ActiveSupport::Notifications.subscribe('solr_request.blacklight') do |event|
  error_class = event.payload[:exception]&.first
  qtime_ms = event.payload[:response]&.dig('responseHeader', 'QTime')
  # The results page reports the first request, which is the catalog search itself.
  Searchlight::Current.solr_request ||= { duration_ms: event.duration, qtime_ms: qtime_ms } unless error_class
end
