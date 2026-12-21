import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from searchlight_harvest.core import StageError, TransientStageError
from searchlight_harvest.download import SourceFile
from searchlight_harvest.extract_image import (
    ImageDescriptionStrategy,
    describe_image,
    description_context,
)
from searchlight_harvest.extract_text import REUSE_MARKER, TextExtractor
from searchlight_harvest.source import Derivative
from searchlight_harvest.stages import StageSignatures
from tests.fake_source import FakeSource
from tests.support import descriptor, llm_settings, write_selection

JPEG = b"\xff\xd8\xff\xe0jpeg"
METADATA = {
    "title_display_tesi": ["R/V Proteus on maiden voyage, 1969"],
    "topic_ssim": ["R/V Proteus (Ship)", "Oceanography"],
    "geographic_ssim": ["California"],
    "language_ssim": ["English"],
}


def image_version(version_dir: Path, metadata: dict = METADATA) -> Path:
    write_selection(
        version_dir,
        *(
            descriptor(
                f"{name}.jp2",
                page=page,
                derivative=Derivative(f"{name}.jpg", "full"),
            )
            for page, name in enumerate(("first", "second"), 1)
        ),
    )
    version_dir.joinpath("metadata.json").write_text(json.dumps(metadata))
    files = version_dir / "files"
    files.mkdir()
    for name in ("first", "second"):
        files.joinpath(f"{name}.jpg").write_bytes(JPEG)
    return version_dir


def test_prompt_context_is_the_mapped_title_and_subjects():
    assert description_context(METADATA) == {
        "title": "R/V Proteus on maiden voyage, 1969",
        "subjects": ["R/V Proteus (Ship)", "Oceanography", "California"],
    }


def test_describes_each_image_as_its_own_page(tmp_path):
    version_dir = image_version(tmp_path)
    llm = llm_settings(vision_model="vision-1")
    assert StageSignatures(FakeSource(), llm)("extract", version_dir) == (
        "image-description-vision-1-prompt-v3"
    )

    with patch(
        "searchlight_harvest.extract_image.describe_image",
        side_effect=lambda image, prompt, llm: f"About {image.stem}",
    ) as describe:
        output = TextExtractor(llm).run(version_dir, "files")

    assert output.joinpath("first.md").read_text() == "About first"
    assert json.loads(output.joinpath("pages.json").read_text()) == {
        "first.md": {"page": 1, "source_file": "first.jp2"},
        "second.md": {"page": 2, "source_file": "second.jp2"},
    }
    prompt = describe.call_args.args[1]
    assert "R/V Proteus on maiden voyage, 1969" in prompt
    assert "Oceanography; California" in prompt


def test_reuse_requires_the_same_prompt_metadata(tmp_path):
    extractor = TextExtractor(llm_settings())
    first = image_version(tmp_path / "fp1")
    first.joinpath("markdown").mkdir()
    first.joinpath("markdown", REUSE_MARKER).write_text(
        json.dumps(extractor._provenance(first, "files"))
    )

    # Metadata the prompt does not read may change.
    same = image_version(tmp_path / "fp2", {**METADATA, "language_ssim": ["French"]})
    assert extractor.reusable_output(same, "files") == first / "markdown"

    retitled = image_version(
        tmp_path / "fp3", {**METADATA, "title_display_tesi": ["New title"]}
    )
    assert extractor.reusable_output(retitled, "files") is None


def test_strategy_requires_an_api_key(tmp_path):
    image = tmp_path / "first.jpg"
    image.write_bytes(JPEG)
    strategy = ImageDescriptionStrategy(replace(llm_settings(), api_key=None))

    with pytest.raises(StageError, match="SEARCHLIGHT_LLM_API_KEY"):
        strategy.extract(
            [SourceFile(image, descriptor("first.jp2"))], tmp_path, METADATA
        )


def describe(tmp_path, response):
    image = tmp_path / "first.jpg"
    image.write_bytes(JPEG)
    with patch(
        "searchlight_harvest.extract_image.requests.post", return_value=response
    ) as post:
        text = describe_image(image, "Describe it", llm_settings(vision_model="v"))
    return text, post


def test_sends_the_image_to_an_openai_compatible_chat_api(tmp_path):
    response = Mock(status_code=200, headers={}, text="")
    response.json.return_value = {
        "choices": [{"message": {"content": "A ship at anchor.\n"}}]
    }

    text, post = describe(tmp_path, response)

    assert text == "A ship at anchor."
    assert post.call_args.args[0] == "https://llm.example/v1/chat/completions"
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer secret"
    request = post.call_args.kwargs["json"]
    assert request["model"] == "v"
    image, prompt = request["messages"][0]["content"]
    assert image["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert prompt == {"type": "text", "text": "Describe it"}


def test_rate_limit_is_transient(tmp_path):
    response = Mock(status_code=429, headers={"Retry-After": "12"}, text="slow down")

    with pytest.raises(TransientStageError) as raised:
        describe(tmp_path, response)
    assert raised.value.retry_after == 12.0


def test_response_without_text_fails(tmp_path):
    response = Mock(status_code=200, headers={}, text="")
    response.json.return_value = {
        "choices": [{"message": {"content": None}, "finish_reason": "content_filter"}]
    }

    with pytest.raises(StageError, match="finish_reason=content_filter"):
        describe(tmp_path, response)
