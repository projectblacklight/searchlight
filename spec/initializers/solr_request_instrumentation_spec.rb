# frozen_string_literal: true

require 'spec_helper'

RSpec.describe 'solr request instrumentation' do
  def instrument(qtime:, error: nil)
    ActiveSupport::Notifications.instrument('solr_request.blacklight', path: 'select') do |payload|
      raise error if error

      payload[:response] = { 'responseHeader' => { 'QTime' => qtime } }
    end
  end

  it 'records the first request in the request cycle for the results page' do
    instrument(qtime: 812)
    instrument(qtime: 4)

    expect(Searchlight::Current.solr_request).to include(qtime_ms: 812, duration_ms: a_kind_of(Float))
  end

  it 'does not record a failed request' do
    expect { instrument(qtime: 1, error: RuntimeError) }.to raise_error(RuntimeError)

    expect(Searchlight::Current.solr_request).to be_nil
  end
end
