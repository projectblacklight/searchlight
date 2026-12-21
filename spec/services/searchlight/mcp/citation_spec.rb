# frozen_string_literal: true

RSpec.describe Searchlight::Mcp::Citation do
  def citation(**)
    described_class.for(controller: searchlight_controller, document_id: 'abc123', title: 'Frog papers', **)
  end

  it 'opens the record at the file and page a passage starts on' do
    expect(citation(filename: 'transcript.pdf', pages: [7])).to eq(
      label: 'Frog papers, p. 7', url: 'http://test.host/catalog/abc123?filename=transcript.pdf&page=7'
    )
  end

  it 'names the range of a passage that crosses a page break' do
    expect(citation(filename: 'transcript.pdf', pages: [6, 7])).to eq(
      label: 'Frog papers, pp. 6–7', url: 'http://test.host/catalog/abc123?filename=transcript.pdf&page=6'
    )
  end

  it 'cites the record itself for a passage without pages' do
    expect(citation(filename: 'captions.vtt')).to eq(label: 'Frog papers', url: 'http://test.host/catalog/abc123')
  end

  it 'writes the citation as a Markdown link' do
    expect(described_class.markdown(label: 'Frog papers, p. 7', url: '/catalog/abc123?page=7'))
      .to eq('[Frog papers, p. 7](/catalog/abc123?page=7)')
  end
end
