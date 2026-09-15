"""Claude API integration: translates a Mealie recipe (any source language)
into natural Hebrew for the kitchen e-ink display.

Recipe entry/editing itself now happens in Mealie (manual entry, its own
URL-scraper, etc.) — this module's only job is the Hebrew translation Mealie
doesn't provide.
"""
import os
from typing import List

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

MODEL = "claude-opus-5"

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment


class HebrewTranslation(BaseModel):
    title_he: str
    ingredients_he: List[str]
    steps_he: List[str]


SYSTEM_PROMPT = (
    "You translate recipes into Hebrew for a kitchen e-ink display. The "
    "source may be in any language. Produce natural, idiomatic Hebrew (not "
    "a literal word-for-word translation), preserving quantities and units "
    "exactly. Output exactly one ingredient line per input ingredient and "
    "exactly one step per input step, in the same order — never add, "
    "remove, split, or merge items."
)


def translate_to_hebrew(title: str, ingredients: list[str], steps: list[str]) -> HebrewTranslation:
    prompt = "Title: {title}\n\nIngredients:\n{ingredients}\n\nSteps:\n{steps}".format(
        title=title,
        ingredients="\n".join(f"- {line}" for line in ingredients),
        steps="\n".join(f"{i + 1}. {line}" for i, line in enumerate(steps)),
    )
    response = client.messages.parse(
        model=MODEL,
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
        output_format=HebrewTranslation,
    )
    return response.parsed_output
