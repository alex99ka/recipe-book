"""Claude API integration: translates a Mealie recipe (any source language)
into natural Hebrew for the kitchen e-ink display.

Recipe entry/editing itself now happens in Mealie (manual entry, its own
URL-scraper, etc.) — this module's only job is the Hebrew translation Mealie
doesn't provide.
"""
import base64
import json
import os
from typing import List, Literal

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
    "an empty string for it rather than inventing a value.\n\n"
    "When an ingredient line calls for garlic clove(s) that are crushed, "
    "minced, chopped, or grated — 'a clove of crushed garlic', 'שן שום "
    "כתושה', or any paraphrase of that — append a teaspoon equivalent in "
    "parentheses at the end of the line, at 0.5 teaspoon per clove: 'שן שום "
    "כתושה (0.5 כפיות שום כתוש)' for one clove, 'שיני שום כתושות (1 כפית שום "
    "כתוש)' for two. Use the singular 'כפית' only when the amount is exactly "
    "1; use the plural 'כפיות' for every other amount, including fractions "
    "like 0.5. Leave a garlic line as-is — no parenthetical — when it names "
    "garlic powder, a jarred garlic paste, a whole head of garlic, or a "
    "clove with no stated preparation (just 'a clove of garlic')."
)


class ParsedRecipe(BaseModel):
    title: str
    ingredients: List[str]
    steps: List[str]
    servings: str
    total_time: str


PARSE_PROMPT = (
    "You extract a structured recipe from messy input — pasted text, or text "
    "pulled out of a PDF, which may carry page numbers, headers, footers and "
    "broken line wrapping. Return the recipe's title, one entry per "
    "ingredient, and one entry per preparation step.\n\n"
    "Rejoin lines that a PDF split mid-sentence, and drop anything that is not "
    "part of the recipe: page numbers, running headers, adverts, blog "
    "preamble, comments. Keep the original language of the recipe — do NOT "
    "translate here; a later step handles Hebrew. Keep quantities and units "
    "exactly as written. If servings or total time are not stated, return an "
    "empty string for them rather than guessing. If the input does not look "
    "like a recipe at all, return an empty title and empty lists."
)


def parse_recipe(text: str) -> ParsedRecipe:
    """Turn free text (or PDF-extracted text) into a structured recipe."""
    response = client.messages.parse(
        model=MODEL,
        max_tokens=4096,
        system=PARSE_PROMPT,
        messages=[{"role": "user", "content": text[:100_000]}],
        output_format=ParsedRecipe,
    )
    return response.parsed_output


def parse_recipe_image(image_bytes: bytes, media_type: str) -> ParsedRecipe:
    """Turn a photo of a recipe — handwritten or printed — into a structured recipe."""
    response = client.messages.parse(
        model=MODEL,
        max_tokens=4096,
        system=PARSE_PROMPT + (
            "\n\nThe input is a photo of a recipe, possibly handwritten. Read it "
            "as carefully as you can, including cramped or unclear handwriting."
        ),
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {
                "type": "base64", "media_type": media_type,
                "data": base64.standard_b64encode(image_bytes).decode("utf-8"),
            }},
        ]}],
        output_format=ParsedRecipe,
    )
    return response.parsed_output


class ExtractedRecipes(BaseModel):
    recipes: List[ParsedRecipe]


EXTRACT_PROMPT = (
    "You extract complete recipes from a cookbook's raw text. The text comes "
    "from a PDF, so expect broken line wrapping, page numbers, running headers, "
    "photo captions and table-of-contents listings mixed in.\n\n"
    "Return every complete recipe you find. A complete recipe has a title AND "
    "an ingredient list AND preparation steps. Be strict about this:\n"
    "- A table of contents is a list of titles with page numbers and no "
    "ingredients. Never return those as recipes.\n"
    "- An introduction, a chapter heading, an author's note or a section on "
    "'types of tofu' or 'getting to know spices' is not a recipe.\n"
    "- If a recipe is cut off because the text ends mid-way, skip it rather "
    "than inventing the missing part. It will be picked up from the "
    "neighbouring chunk.\n\n"
    "Keep the original language and keep quantities and units exactly as "
    "written — do not translate and do not convert here; later steps handle "
    "that. Rejoin lines the PDF split mid-sentence. If servings or total time "
    "are not stated, return empty strings. Return an empty list if the text "
    "contains no complete recipes at all."
)


def extract_recipes(text: str) -> list[ParsedRecipe]:
    """Pull every complete recipe out of a chunk of cookbook text."""
    response = client.messages.parse(
        model=MODEL,
        max_tokens=16000,
        system=EXTRACT_PROMPT,
        messages=[{"role": "user", "content": text[:200_000]}],
        output_format=ExtractedRecipes,
    )
    return response.parsed_output.recipes


class RecipeMetadata(BaseModel):
    category: str
    tags: List[str]


METADATA_PROMPT = (
    "You label recipes for a Hebrew home recipe book. Given a recipe, return "
    "one category and a few tags, all in Hebrew.\n\n"
    "The category is the course or role of the dish — for example 'מנה "
    "עיקרית', 'מנה ראשונה', 'קינוח', 'סלט', 'מרק', 'ארוחת בוקר', 'תוספת', "
    "'מאפה'. Return exactly one.\n\n"
    "Tags describe the recipe in ways someone would search for later: cuisine "
    "('איטלקי', 'אסייתי', 'מזרח תיכוני'), main ingredient ('עוף', 'בקר', "
    "'דגים', 'ירקות', 'פסטה'), and useful properties ('צמחוני', 'טבעוני', "
    "'ללא גלוטן', 'חריף', 'מהיר', 'לילדים', 'לשבת'). Return 3-6 tags, most "
    "important first, and only ones that genuinely apply — do not pad the "
    "list. Use these exact common terms where they fit, rather than inventing "
    "near-synonyms, so tags stay consistent across recipes."
)


def suggest_metadata(title: str, ingredients: list[str], steps: list[str]) -> RecipeMetadata:
    """Propose a category and tags for a recipe. Suggestions only — the user
    can edit them afterwards, so being slightly wrong is cheap."""
    prompt = "Title: {t}\n\nIngredients:\n{i}\n\nSteps:\n{s}".format(
        t=title,
        i="\n".join(f"- {line}" for line in ingredients[:40]),
        s="\n".join(f"- {line}" for line in steps[:20]),
    )
    response = client.messages.parse(
        model=MODEL,
        max_tokens=1024,
        system=METADATA_PROMPT,
        messages=[{"role": "user", "content": prompt}],
        output_format=RecipeMetadata,
    )
    return response.parsed_output


class PhotoQuery(BaseModel):
    query: str
    keywords: List[str]


# Haiku, not Opus: naming a dish in English is the simplest job in this file,
# and a stock photo is a nice-to-have that should never cost real money.
PHOTO_MODEL = "claude-haiku-4-5-20251001"

PHOTO_PROMPT = (
    "You help find a stock photograph of a finished dish. Given a recipe "
    "title (usually Hebrew) and a few of its ingredients, return an English "
    "search phrase and a list of check words.\n\n"
    "'query' is what to type into a stock photo site: 2-5 English words "
    "naming the finished dish as a photographer would label it — "
    "'beet kubbeh dumpling soup', 'chocolate bundt cake', 'tofu gyoza "
    "dumplings'. Describe the cooked dish on a plate, never the process or "
    "the raw ingredients.\n\n"
    "'keywords' are 2-5 lowercase single English words that a correct "
    "photo's caption would almost certainly contain — the dish name, its "
    "form, its defining ingredient ('kubbeh', 'beet', 'dumpling', 'soup'). "
    "They are used to reject an unrelated photo, so choose words that are "
    "specific to this dish but still likely to appear in plain English "
    "captions. Avoid words so generic they would match any food photo "
    "('food', 'dish', 'meal', 'plate', 'delicious', 'homemade', 'fresh')."
)


def photo_search_query(title: str, ingredients: list[str]) -> PhotoQuery:
    """An English stock-photo query for a (usually Hebrew) recipe, plus words
    to check the result against.

    Stock photo sites index English, and while Pexels does translate Hebrew
    queries well for common dishes, it degrades silently on regional ones —
    'קובה סלק' returns photographs of cherries. Naming the dish in English
    first both searches better and gives us something to verify the result
    against.
    """
    prompt = "Title: {t}\n\nIngredients:\n{i}".format(
        t=title,
        i="\n".join(f"- {line}" for line in ingredients[:15]),
    )
    response = client.messages.parse(
        model=PHOTO_MODEL,
        max_tokens=256,
        system=PHOTO_PROMPT,
        messages=[{"role": "user", "content": prompt}],
        output_format=PhotoQuery,
    )
    return response.parsed_output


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


# The app in Russian or English. The source is the stored Hebrew, which is
# already metric and already says what the cook needs, so this is a plain
# translation; Sonnet does it well for a fraction of Opus.
LANG_MODEL = "claude-sonnet-5-5"
LANG_NAMES = {"ru": "Russian", "en": "English", "he": "Hebrew"}


class LangTranslation(BaseModel):
    title: str
    ingredients: List[str]
    steps: List[str]
    servings: str
    time: str


class Titles(BaseModel):
    titles: List[str]


def _lang_prompt(lang: str) -> str:
    return (
        f"You translate recipes from Hebrew into natural, idiomatic {LANG_NAMES[lang]} "
        "for a home cooking app. Output exactly one ingredient line per input "
        "ingredient and exactly one step per input step, in the same order: never "
        "add, remove, split, or merge items. Keep every number and unit's value as "
        "it is (they are already metric); only translate the words, including unit "
        "names. Servings: just the count or range ('4', '4-6'). Time: a short "
        "natural phrase. Return an empty string for any value that is empty."
    )


def translate_recipe(lang: str, title: str, ingredients: list[str], steps: list[str],
                     servings: str = "", time_text: str = "") -> LangTranslation:
    prompt = (
        f"Title: {title}\n\nServings: {servings or '(empty)'}\n\n"
        f"Total time: {time_text or '(empty)'}\n\n"
        "Ingredients:\n" + "\n".join(f"- {line}" for line in ingredients) + "\n\n"
        "Steps:\n" + "\n".join(f"{i + 1}. {line}" for i, line in enumerate(steps))
    )
    response = client.messages.parse(
        model=LANG_MODEL,
        max_tokens=4096,
        system=_lang_prompt(lang),
        messages=[{"role": "user", "content": prompt}],
        output_format=LangTranslation,
    )
    return response.parsed_output


def translate_titles(lang: str, titles: list[str]) -> list[str]:
    """Recipe names for a list, many in one call; same order, same count."""
    response = client.messages.parse(
        model=LANG_MODEL,
        max_tokens=4096,
        system=(f"Translate each Hebrew recipe name into natural {LANG_NAMES[lang]}. "
                "Return exactly one title per input line, in the same order."),
        messages=[{"role": "user", "content": "\n".join(titles)}],
        output_format=Titles,
    )
    return response.parsed_output.titles


class Texts(BaseModel):
    texts: List[str]


def translate_texts(lang: str, texts: list[str]) -> list[str]:
    """Labels (tags, book names) or longer app text, from any language into
    [lang]; one result per input, in order. Text already in [lang] comes back as is."""
    response = client.messages.parse(
        model=LANG_MODEL,
        max_tokens=8192,
        system=(f"Translate each input text into natural {LANG_NAMES[lang]} for a home "
                "cooking app's interface. They are recipe tags, categories, cookbook and "
                "household names, or release notes. Return exactly one output per input, in "
                "the same order. Keep the meaning and length; keep emoji, numbers and line "
                f"breaks. A text already in {LANG_NAMES[lang]} comes back unchanged. A "
                "person's name stays as it is."),
        messages=[{"role": "user", "content": json.dumps(texts, ensure_ascii=False)}],
        output_format=Texts,
    )
    return response.parsed_output.texts


# The shopping-list app (separate project, Firebase) groups by exactly these
# strings, in this order — keep them in step with CATEGORIES in its
# src/app/models/todo-list.model.ts. It files anything else under "Other".
GroceryCategory = Literal[
    "Fruits & Vegetables", "Meat & Fish", "Dairy & Eggs", "Bakery", "Pantry",
    "Spices & Sauces", "Frozen", "Drinks", "Household", "Other",
]


class GroceryItem(BaseModel):
    name: str
    quantity: str
    category: GroceryCategory


class GroceryList(BaseModel):
    items: List[GroceryItem]


GROCERY_PROMPT = (
    "You turn a recipe's ingredient lines into a shopping list. For each "
    "thing to buy return 'name': what you would look for in the shop, in the "
    "same language as the line, without amounts or preparation words ('בצל' "
    "from '2 בצלים קצוצים דק', 'flour' from '2 cups sifted flour'); "
    "'quantity': the amount as written ('2', '500 גרם'), or an empty string "
    "if there is none; and 'category': the supermarket section it belongs in. "
    "Merge lines that ask for the same thing. Leave out tap water and "
    "anything that is not bought (e.g. 'ice water', 'hot water'). A line "
    "that starts with '×N' (the recipe was multiplied and the line has no "
    "number of its own) means N times that line: '×2 כף מלח' is quantity "
    "'2 כפות'."
)


def grocery_list(ingredients: list[str]) -> GroceryList:
    """Ingredient lines -> categorized shopping items. Haiku: sorting
    groceries into aisles is as simple as naming a dish."""
    response = client.messages.parse(
        model=PHOTO_MODEL,
        max_tokens=8192,
        system=GROCERY_PROMPT,
        messages=[{"role": "user", "content": "\n".join(f"- {x}" for x in ingredients)}],
        output_format=GroceryList,
    )
    return response.parsed_output


class Nutrition(BaseModel):
    calories: float
    protein: float        # grams
    carbs: float          # grams
    fat: float            # grams
    fiber: float          # grams
    sugar: float          # grams
    sodium: float         # milligrams


NUTRITION_PROMPT = (
    "You estimate the nutritional values of ONE serving of a home recipe. "
    "Given the ingredient lines and the number of servings, estimate the whole "
    "dish from standard food composition data (as eaten: raw weights for raw "
    "ingredients, oil for frying mostly absorbed only if deep-fried), then "
    "divide by the servings. If servings is missing, assume a sensible number "
    "for this dish. Lines like 'salt and pepper to taste' count as a small "
    "pinch. Return calories in kcal, sodium in milligrams, everything else in "
    "grams, each rounded to a whole number."
)


def nutrition(ingredients: list[str], servings: str) -> Nutrition:
    """Per-serving estimate. Sonnet: an estimate from common food data, not
    a lab result, so Opus would add cost without adding truth."""
    response = client.messages.parse(
        model=LANG_MODEL,
        max_tokens=4096,         # 1024 cut a fifth of the answers off mid-JSON
        system=NUTRITION_PROMPT,
        messages=[{"role": "user", "content": f"Servings: {servings or '(not stated)'}\n\nIngredients:\n"
                   + "\n".join(f"- {x}" for x in ingredients)}],
        output_format=Nutrition,
    )
    return response.parsed_output
