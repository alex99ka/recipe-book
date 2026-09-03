"""FastAPI app: Hebrew recipe web form (CRUD) + device-facing bitmap API.

Run with: uvicorn app:app --host 0.0.0.0 --port 8000
"""
from pathlib import Path
from typing import Optional

import anthropic
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

import ai
import db
import render

BASE_DIR = Path(__file__).parent

app = FastAPI(title="TRMNL Recipe Book")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# Simple in-memory bitmap cache, keyed by (recipe_id, low_battery). Invalidated on any edit/delete.
_bitmap_cache: dict[tuple[int, bool], bytes] = {}


def _clear_cache():
    _bitmap_cache.clear()


@app.on_event("startup")
def startup():
    db.init_db()


# ---------- Web form (recipe management) ----------

@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/recipes")


@app.get("/recipes", response_class=HTMLResponse)
def recipes_list(request: Request):
    recipes = db.list_recipes()
    return templates.TemplateResponse("recipes_list.html", {"request": request, "recipes": recipes})


@app.get("/recipes/new", response_class=HTMLResponse)
def recipe_new_form(request: Request):
    return templates.TemplateResponse("recipe_form.html", {"request": request, "recipe": None})


@app.post("/recipes")
def recipe_create(
    title_he: str = Form(...),
    title_en: str = Form(...),
    servings: str = Form(""),
    time_minutes: str = Form(""),
    ingredients_he: str = Form(...),
    ingredients_en: str = Form(...),
    steps_he: str = Form(...),
    steps_en: str = Form(...),
):
    db.create_recipe(
        title_he, title_en, servings, time_minutes,
        ingredients_he, ingredients_en, steps_he, steps_en,
    )
    _clear_cache()
    return RedirectResponse("/recipes", status_code=303)


@app.get("/recipes/{recipe_id}/edit", response_class=HTMLResponse)
def recipe_edit_form(request: Request, recipe_id: int, created: Optional[int] = None):
    recipe = db.get_recipe(recipe_id)
    return templates.TemplateResponse(
        "recipe_form.html", {"request": request, "recipe": recipe, "created": bool(created)}
    )


@app.post("/recipes/{recipe_id}/edit")
def recipe_update(
    recipe_id: int,
    title_he: str = Form(...),
    title_en: str = Form(...),
    servings: str = Form(""),
    time_minutes: str = Form(""),
    ingredients_he: str = Form(...),
    ingredients_en: str = Form(...),
    steps_he: str = Form(...),
    steps_en: str = Form(...),
):
    db.update_recipe(
        recipe_id, title_he, title_en, servings, time_minutes,
        ingredients_he, ingredients_en, steps_he, steps_en,
    )
    _clear_cache()
    return RedirectResponse("/recipes", status_code=303)


@app.post("/recipes/{recipe_id}/delete")
def recipe_delete(recipe_id: int):
    db.delete_recipe(recipe_id)
    _clear_cache()
    return RedirectResponse("/recipes", status_code=303)


# ---------- AI-assisted import (paste / drag-drop / clipboard image -> Claude) ----------

@app.get("/recipes/import", response_class=HTMLResponse)
def recipe_import_form(request: Request):
    return templates.TemplateResponse("recipe_import.html", {"request": request, "error": None})


@app.post("/recipes/import")
async def recipe_import(
    request: Request,
    raw_text: str = Form(""),
    image: Optional[UploadFile] = File(None),
):
    image_bytes = None
    image_media_type = None
    if image is not None and image.filename:
        image_bytes = await image.read()
        image_media_type = image.content_type or "image/jpeg"

    text = raw_text.strip() or None
    if not text and not image_bytes:
        return templates.TemplateResponse(
            "recipe_import.html",
            {"request": request, "error": "לא התקבל טקסט או תמונה. הדביקו מתכון או צרפו קובץ."},
        )

    try:
        result = ai.extract_bilingual_recipe(
            raw_text=text, image_bytes=image_bytes, image_media_type=image_media_type
        )
    except anthropic.AuthenticationError:
        error = "מפתח ה-API של Claude שגוי או נדחה. בדקו את ANTHROPIC_API_KEY בקובץ server/.env."
        return templates.TemplateResponse("recipe_import.html", {"request": request, "error": error})
    except TypeError as e:
        if "authentication method" in str(e):
            error = "מפתח ה-API של Claude חסר. הגדירו ANTHROPIC_API_KEY בקובץ server/.env (ראו server/.env.example)."
            return templates.TemplateResponse("recipe_import.html", {"request": request, "error": error})
        raise
    except Exception as e:
        return templates.TemplateResponse(
            "recipe_import.html", {"request": request, "error": str(e)}
        )

    recipe_id = db.create_recipe(
        title_he=result.title_he,
        title_en=result.title_en,
        servings=result.servings,
        time_minutes=result.time_minutes,
        ingredients_he="\n".join(result.ingredients_he),
        ingredients_en="\n".join(result.ingredients_en),
        steps_he="\n".join(result.steps_he),
        steps_en="\n".join(result.steps_en),
        source_text=text,
    )
    _clear_cache()
    return RedirectResponse(f"/recipes/{recipe_id}/edit?created=1", status_code=303)


@app.get("/recipes/{recipe_id}/preview")
def recipe_preview(recipe_id: int):
    recipe = db.get_recipe(recipe_id)
    png_bytes = render.render_recipe_png(dict(recipe))
    return Response(content=png_bytes, media_type="image/png")


# ---------- Device-facing API ----------

def _get_bitmap(recipe_id: int, low_battery: bool) -> bytes:
    key = (recipe_id, low_battery)
    if key not in _bitmap_cache:
        recipe = db.get_recipe(recipe_id)
        _bitmap_cache[key] = render.render_recipe_bitmap(dict(recipe), low_battery=low_battery)
    return _bitmap_cache[key]


@app.get("/device/next")
def device_next(battery_mv: int | None = None):
    recipes = db.list_recipes()
    if not recipes:
        return Response(status_code=204)
    ids = [r["id"] for r in recipes]
    current = db.get_state("current_recipe_id")
    if current is not None and int(current) in ids:
        idx = (ids.index(int(current)) + 1) % len(ids)
    else:
        idx = 0
    next_id = ids[idx]
    db.set_state("current_recipe_id", next_id)
    low_battery = battery_mv is not None and battery_mv < 3300
    bitmap = _get_bitmap(next_id, low_battery)
    return Response(content=bitmap, media_type="image/bmp")


@app.get("/device/current")
def device_current(battery_mv: int | None = None):
    recipes = db.list_recipes()
    if not recipes:
        return Response(status_code=204)
    current = db.get_state("current_recipe_id")
    ids = [r["id"] for r in recipes]
    recipe_id = int(current) if current is not None and int(current) in ids else ids[0]
    low_battery = battery_mv is not None and battery_mv < 3300
    bitmap = _get_bitmap(recipe_id, low_battery)
    return Response(content=bitmap, media_type="image/bmp")
