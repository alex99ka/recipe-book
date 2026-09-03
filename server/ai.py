"""Claude API integration: turns any pasted or photographed recipe into a
structured bilingual (Hebrew + English) recipe, regardless of the input's
original language or format.
"""
import base64
from typing import List, Optional

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

MODEL = "claude-opus-5"

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment


class BilingualRecipe(BaseModel):
    title_he: str
    title_en: str
    servings: str
    time_minutes: str
    ingredients_he: List[str]
    ingredients_en: List[str]
    steps_he: List[str]
    steps_en: List[str]


SYSTEM_PROMPT = (
    "You extract recipes into a structured bilingual format for a kitchen e-ink display. "
    "The input may be in any language, in any format (a pasted block of text, a photo of a "
    "handwritten or printed recipe, a screenshot), and may be messy or incomplete. "
    "Produce a clean, complete recipe in both Hebrew and English: translate faithfully, "
    "keep ingredient quantities and units consistent between the two languages, and write "
    "natural, idiomatic Hebrew rather than a literal word-for-word translation. If servings "
    "or prep time aren't stated, make a reasonable estimate from the recipe itself. The "
    "ingredient and step lists must have the same number of items in both languages, in the "
    "same order."
)


def extract_bilingual_recipe(
    raw_text: Optional[str] = None,
    image_bytes: Optional[bytes] = None,
    image_media_type: Optional[str] = None,
) -> BilingualRecipe:
    if not raw_text and not image_bytes:
        raise ValueError("Provide raw_text or an image")

    content = []
    if image_bytes:
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": image_media_type or "image/jpeg",
                "data": base64.standard_b64encode(image_bytes).decode("utf-8"),
            },
        })
    content.append({
        "type": "text",
        "text": raw_text if raw_text else "Extract the recipe shown in this image.",
    })

    response = client.messages.parse(
        model=MODEL,
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": content}],
        output_format=BilingualRecipe,
    )
    return response.parsed_output
