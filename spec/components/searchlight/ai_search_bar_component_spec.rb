# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Searchlight::AiSearchBarComponent, type: :component do
  let(:input_group) { page.find('.ai-search-query-form .input-group') }

  it "renders Blacklight's search button, and nothing before the question" do
    render_inline(described_class.new)

    expect(input_group).to have_css('input#ai-question:first-child')
    expect(input_group).to have_css('button#ai-question-submit .blacklight-icons-search')
  end

  it 'renders prepended content before the question' do
    render_inline(described_class.new) do |component|
      component.with_prepend { '<i class="icon"></i>'.html_safe }
    end

    expect(input_group).to have_css('i.icon:first-child + input#ai-question')
  end

  it 'renders a replacement for the button' do
    render_inline(described_class.new) do |component|
      component.with_search_button { '<button type="submit">Ask</button>'.html_safe }
    end

    expect(input_group).to have_button(count: 1)
    expect(input_group).to have_button('Ask')
  end
end
