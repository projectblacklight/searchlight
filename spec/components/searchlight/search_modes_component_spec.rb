# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Searchlight::SearchModesComponent, type: :component do
  subject(:component) { described_class.new(blacklight_config: CatalogController.blacklight_config) }

  around { |example| with_controller_class(CatalogController) { with_request_url('/') { example.run } } }

  it 'renders the toggle and both forms without the navbar' do
    render_inline(component)

    expect(page).to have_no_css('.navbar-search')
    expect(page).to have_checked_field('Search', type: 'radio')
    expect(page).to have_unchecked_field('Ask AI', type: 'radio')
    expect(page).to have_css('[data-search-mode-panel="search"] form input[name="q"]')
    expect(page).to have_css('[data-search-mode-panel="ai"] form[action="/chat"]')
  end

  it 'renders content beside the toggle' do
    render_inline(component) do |modes|
      modes.with_after_toggle { '<p>About the modes</p>'.html_safe }
    end

    expect(page).to have_css('.search-modes > .search-mode-toggle + p', text: 'About the modes')
  end
end
