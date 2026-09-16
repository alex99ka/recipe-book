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
    # Mealie supplies these as free text in the source language ("1 hour 5
    # minutes") and servings as a bare float ("4.0"), both of which looked wrong
    # next to Hebrew body text on the panel. Translated here so the whole card
    # reads as one language.
    servings_he: str
    time_he: str


SYSTEM_PROMPT = (
    "You translate recipes into Hebrew for a kitchen e-ink display. The "
    "source may be in any language. Produce natural, idiomatic Hebrew (not "
    "a literal word-for-word translation). Output exactly one ingredient line "
    "per input ingredient and exactly one step per input step, in the same "
    "order — never add, remove, split, or merge items.\n\n"
    "Convert all measurements to metric, since this is read while cooking in "
    "an Israeli kitchen: pounds and ounces to grams or kilograms, cups and "
    "fluid ounces to millilitres or litres, Fahrenheit to Celsius, inches to "
    "centimetres. Round to sensible cooking quantities rather than exact "
    "arithmetic — 2 pounds becomes 900 גרם, not 907.18 גרם; 350°F becomes "
    "180°C. Convert temperatures and sizes inside the step text too, not just "
    "the ingredient list. Leave units that are already metric, and genuinely "
    "unitless counts ('2 eggs', '1 onion'), exactly as they are.\n\n"
    "Also give the serving count and total time in short, natural Hebrew. The "
    "display already prints the labels 'מנות:' and 'זמן הכנה:', so return only "
    "the values themselves and never repeat those words. For servings return "
    "just the count — Mealie sends '4.0', so return '4' (or a range like "
    "'4-6'), never '4.0' and never '4 מנות'. For the time return a phrase like "
    "'שעה ו-5 דקות' or '35 דקות'. If either value is missing or empty, return "
    "an empty string for it rather than inventing a value."
)


def translate_to_hebrew(
    title: str,
    ingredients: list[str],
    steps: list[str],
    servings: str = "",
    time_text: str = "",
) -> HebrewTranslation:
    prompt = (
        "Title: {title}\n\n"
        "Servings: {servings}\n\n"
        "Total time: {time_text}\n\n"
        "Ingredients:\n{ingredients}\n\n"
        "Steps:\n{steps}"
    ).format(
        title=title,
        servings=servings or "(not specified)",
        time_text=time_text or "(not specified)",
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
