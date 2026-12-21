from __future__ import annotations

import base64
from pathlib import Path

import requests

from .core import StageError, TransientStageError
from .download import SourceFile
from .llm import LlmSettings, http_error_message, retry_after_seconds
from .stages import image_extract_signature

# Fields of the mapped metadata that name what an image may show.
TITLE_FIELD = "title_display_tesi"
SUBJECT_FIELDS = ("topic_ssim", "geographic_ssim", "era_ssim")

# Changing this prompt requires a new prompt version in image_extract_signature.
DESCRIPTION_PROMPT = """\
Describe this image from a digital repository so that people can find it \
with a text search.

Catalog title: {title}
Catalog subjects: {subjects}

Use the catalog title and subjects only to name things that are visible in the \
image, such as a named ship or place. Do not state anything from them that the \
image itself does not show.

Write one to three short paragraphs of plain prose, without a preamble or \
headings. Start with what is depicted, then cover the medium:
- what is depicted: the setting, objects, and any people, with what they are \
doing and how many there are. For a portrait, say how the person is posed and \
framed (for example, a head-and-shoulders view facing the camera) and describe \
what can be seen of them, such as clothing, eyeglasses, hair, facial hair, \
expression, and anything they hold;
- the medium and format, including the mount and any labels, captions, or \
inscriptions on it and where they are placed, such as a black-and-white \
photographic print on a card mount with a typed label below it.
Describe both: what the image shows and how it is physically presented.

Do not guess the identity of any person; refer to someone by name only when a \
caption or label in the image names them. Do not guess anyone's age, race, \
ethnicity, or other characteristics that cannot be seen directly. Do not \
speculate beyond what is visible.

If the image contains legible text, such as a caption, sign, or label, end with \
a line that starts with "Visible text:" followed by a verbatim transcription. \
Leave that line out if there is no legible text."""


def _values(value: object) -> list[str]:
    return [str(item) for item in (value if isinstance(value, list) else [value])]


def description_context(metadata: dict) -> dict:
    """The mapped metadata the prompt reads: the title and subjects."""
    titles = _values(metadata.get(TITLE_FIELD, []))
    return {
        "title": titles[0] if titles else "",
        "subjects": [
            subject
            for name in SUBJECT_FIELDS
            for subject in _values(metadata.get(name, []))
        ],
    }


def description_prompt(context: dict) -> str:
    return DESCRIPTION_PROMPT.format(
        title=context["title"] or "(none)",
        subjects="; ".join(context["subjects"]) or "(none)",
    )


def describe_image(image: Path, prompt: str, llm: LlmSettings) -> str:
    """Ask the vision model for a searchable description of one image."""
    encoded = base64.b64encode(image.read_bytes()).decode("ascii")
    try:
        response = requests.post(
            llm.url("chat/completions"),
            headers=llm.headers(),
            json={
                "model": llm.vision_model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/jpeg;base64,{encoded}"
                                },
                            },
                            {"type": "text", "text": prompt},
                        ],
                    }
                ],
            },
            timeout=180,
        )
    except (requests.Timeout, requests.ConnectionError) as exc:
        raise TransientStageError(str(exc)) from exc
    if response.status_code == 429 or response.status_code >= 500:
        raise TransientStageError(
            http_error_message(response), retry_after=retry_after_seconds(response)
        )
    if response.status_code != 200:
        raise StageError(http_error_message(response))
    try:
        choice = response.json()["choices"][0]
        text = (choice["message"].get("content") or "").strip()
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise StageError(
            f"Image description response had no text for {image.name}: "
            f"{response.text[:500]}"
        ) from exc
    if not text:
        raise StageError(
            f"Image description was empty for {image.name} "
            f"(finish_reason={choice.get('finish_reason')})"
        )
    return text


class ImageDescriptionStrategy:
    """Describe image derivatives with a vision model, one page per image."""

    def __init__(self, llm: LlmSettings) -> None:
        self.llm = llm
        self.signature = image_extract_signature(llm)

    def context(self, metadata: dict) -> dict:
        """The metadata the prompt reads, so reuse can account for it."""
        return description_context(metadata)

    def extract(
        self, files: list[SourceFile], output: Path, metadata: dict
    ) -> dict[str, dict[str, object]]:
        prompt = description_prompt(self.context(metadata))
        extracted: dict[str, dict[str, object]] = {}
        for source in files:
            target = output / f"{source.path.stem}.md"
            temporary = target.with_suffix(".md.tmp")
            temporary.write_text(
                describe_image(source.path, prompt, self.llm), encoding="utf-8"
            )
            temporary.replace(target)
            extracted[target.name] = {
                "page": source.file.page,
                "source_file": source.file.filename,
            }
        return extracted
