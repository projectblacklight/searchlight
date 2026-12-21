# frozen_string_literal: true

require 'spec_helper'

RSpec.describe 'Show pages' do
  it 'shows an image record its description' do
    get '/catalog/fk789lm0123'

    description = response.parsed_body.at_css('dd.blacklight-image_description')
    expect(description.at_css('p').text).to eq('A wide lake with rowboats along the shore and hills behind.')
  end

  it 'shows no image description on a text record' do
    get '/catalog/bc123df4567'

    expect(response.parsed_body.at_css('.blacklight-image_description')).to be_nil
  end
end
