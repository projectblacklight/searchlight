# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Searchlight::RecordChunks do
  subject(:record_chunks) { described_class.new(controller: searchlight_controller) }

  it "returns the text of a record's file chunks, without its metadata chunk" do
    expect(record_chunks.texts('fk789lm0123')).to eq(['A wide lake with rowboats along the shore and hills behind.'])
  end

  it 'leaves out restricted chunks for a user who may not read them' do
    expect(record_chunks.texts('dg456hj7890').size).to eq(1)
  end

  it 'includes restricted chunks for a user who may read them' do
    allow(Searchlight.config).to receive(:chunk_policy).and_return('AccessHelpers::LoggedInChunkPolicy')
    allow(searchlight_controller).to receive(:searchlight_authorization_context).and_return(user: 'reader')

    expect(record_chunks.texts('dg456hj7890').size).to eq(2)
  end
end
