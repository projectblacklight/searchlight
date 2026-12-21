# frozen_string_literal: true

RSpec.describe Searchlight::ChunkPolicy do
  it 'keeps restricted chunks from everyone' do
    expect(described_class.new(user: 'reader')).not_to be_view_restricted
  end

  it 'is the default policy' do
    expect(Searchlight.chunk_policy).to eq described_class
  end
end
