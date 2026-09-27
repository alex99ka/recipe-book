"""Claude API integration: translates a Mealie recipe (any source language)
into natural Hebrew for the kitchen e-ink display.

Recipe entry/editing itself now happens in Mealie (manual entry, its own
URL-scraper, etc.) — this module's only job is the Hebrew translation Mealie
doesn't provide.
"""
import base64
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


# --------------------------------------------------------------------- receipts

class ParsedReceipt(BaseModel):
    vendor: str
    vendor_aliases: List[str]
    amount: str
    purchased_on: str
    category: str
    is_warranty: bool
    warranty_months: int
    text: str


# Haiku again, for the same reason as the photo query: reading a shop receipt
# is not hard, and this runs on every single upload.
RECEIPT_MODEL = "claude-haiku-4-5-20251001"

RECEIPT_PROMPT = (
    "You read a household receipt or invoice and return its details. The "
    "document is usually Hebrew and Israeli, sometimes English, and may be a "
    "photograph taken at an angle, a scan, or an emailed PDF.\n\n"
    "'vendor' is the shop or supplier's name as a person would say it, without "
    "the company suffix or branch number — 'אלקטרה', not 'אלקטרה שיווק בע\"מ "
    "סניף 12'.\n\n"
    "'vendor_aliases' is how else that same shop is written: its name in the "
    "other language (Hebrew if the receipt is English, English if it is "
    "Hebrew), and any common alternative spelling. Use the name the chain "
    "actually trades under in each language, not a letter-by-letter "
    "transliteration — IKEA is 'איקאה', Super-Pharm is 'סופר-פארם', שופרסל is "
    "'Shufersal'. Include the form a credit-card statement would print if it "
    "differs. Return an empty list for a small independent business with no "
    "second name.\n\n"
    "'amount' is the final total actually paid, digits only, a dot for the "
    "decimal separator, no currency symbol ('1299.90'). Take the total "
    "including VAT — not the pre-VAT subtotal, and not any single line item. "
    "If several totals appear, take the one labelled as the total to pay.\n\n"
    "'purchased_on' is the transaction date as YYYY-MM-DD. Israeli receipts "
    "write dates day-first, so 03/04/2026 is 3 April, never 4 March.\n\n"
    "'category' must be copied exactly from the list of categories given in "
    "the user message, or left empty if none of them fit. Never invent a "
    "category that is not in that list.\n\n"
    "'is_warranty' is true only when the document actually grants a warranty "
    "or guarantee on the item bought — it says אחריות, warranty or guarantee. "
    "A plain grocery receipt is not a warranty. 'warranty_months' is the "
    "stated length in months (a '3 year warranty' is 36); use 0 when a "
    "warranty exists but no period is stated, and 0 when there is none.\n\n"
    "'text' is every readable word on the document — line items, address, "
    "invoice numbers — as plain lines. This is what makes the receipt "
    "searchable later, so favour completeness over tidiness, and transcribe "
    "what is there rather than correcting or summarising it.\n\n"
    "Return an empty string for any field you cannot read. Never guess a price "
    "or a date: a blank field is corrected in one tap, while a confidently "
    "wrong total is trusted and stays wrong forever."
)


def parse_receipt(text: str = "", image: tuple[bytes, str] | None = None,
                  categories: list[str] | None = None) -> ParsedReceipt:
    """Read a receipt's fields and its full text.

    Takes either already-extracted text (a PDF or DOCX that carries its own) or
    an image (a photo, or a scan with no text layer) — receipt_text.extract
    decides which of the two a given upload is, so the cheap path stays cheap.
    """
    listing = "\n".join(f"- {c}" for c in (categories or []))
    body = (f"Categories to choose from:\n{listing}\n\n"
            + (f"Receipt text:\n{text[:20_000]}" if text
               else "The receipt is the attached image."))
    content: list[dict] = [{"type": "text", "text": body}]
    if image is not None:
        data, media_type = image
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": media_type,
            "data": base64.standard_b64encode(data).decode("utf-8"),
        }})
    response = client.messages.parse(
        model=RECEIPT_MODEL,
        max_tokens=4096,
        system=RECEIPT_PROMPT,
        messages=[{"role": "user", "content": content}],
        output_format=ParsedReceipt,
    )
    return response.parsed_output


class VendorAliases(BaseModel):
    aliases: List[str]


ALIAS_PROMPT = (
    "You are given the name of a shop, chain or supplier, usually Israeli. "
    "Return the other ways that same business is written, so that someone "
    "searching in either language finds it.\n\n"
    "Include its name in the other language (Hebrew if you were given "
    "English, English if you were given Hebrew) and any common alternative "
    "spelling, including the form a credit-card statement tends to print. Use "
    "the name the business actually trades under in each language rather than "
    "a letter-by-letter transliteration: IKEA is 'איקאה', Super-Pharm is "
    "'סופר-פארם', שופרסל is 'Shufersal'.\n\n"
    "Return an empty list for a small independent business that has no second "
    "name, and never invent one — a wrong alias makes unrelated receipts "
    "match each other, which is worse than no alias at all. Do not repeat the "
    "name you were given."
)


def vendor_aliases(vendor: str) -> list[str]:
    """Other spellings of a shop's name, for search.

    Its own call rather than part of parse_receipt, because a vendor typed by
    hand never goes through the receipt reader — and it is small enough that
    running it on a rename costs nothing worth counting.
    """
    if not (vendor or "").strip():
        return []
    response = client.messages.parse(
        model=RECEIPT_MODEL,
        max_tokens=256,
        system=ALIAS_PROMPT,
        messages=[{"role": "user", "content": vendor.strip()}],
        output_format=VendorAliases,
    )
    return [a for a in response.parsed_output.aliases if a.strip()]
