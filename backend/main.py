from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from db import get_connection, init_db

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_HTML = BASE_DIR.parent / "frontend" / "index.html"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Recipe & Meal Planner API", lifespan=lifespan)

raw_origins = os.getenv("ALLOWED_ORIGINS", "")
allow_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class IngredientIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    quantity: float = Field(..., gt=0)
    unit: str = Field(..., min_length=1, max_length=30)


class RecipeCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    category: str = Field(default="Lunch", max_length=40)
    prep_mins: int = Field(default=15, ge=1, le=600)
    instructions: str = Field(default="")
    is_favorite: bool = False
    ingredients: list[IngredientIn] = Field(default_factory=list)


class MealPlanAssign(BaseModel):
    recipe_id: int = Field(..., gt=0)
    day_of_week: str = Field(..., pattern="^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)$")
    meal_slot: str = Field(..., pattern="^(Breakfast|Lunch|Dinner)$")


@app.get("/")
def serve_frontend():
    if FRONTEND_HTML.exists():
        return FileResponse(FRONTEND_HTML)
    return {"status": "ok", "docs": "/docs"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/recipes")
def list_recipes(category: str | None = None, favorite: bool | None = None):
    query = "SELECT * FROM recipes WHERE 1=1"
    params: list = []
    if category:
        query += " AND LOWER(category) = LOWER(?)"
        params.append(category)
    if favorite is not None:
        query += " AND is_favorite = ?"
        params.append(1 if favorite else 0)
    query += " ORDER BY id DESC"

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        recipes = []
        for r in rows:
            ing_rows = conn.execute(
                "SELECT id, name, quantity, unit FROM ingredients WHERE recipe_id = ? ORDER BY id",
                (r["id"],),
            ).fetchall()
            recipes.append(
                {
                    "id": r["id"],
                    "title": r["title"],
                    "category": r["category"],
                    "prep_mins": r["prep_mins"],
                    "instructions": r["instructions"],
                    "is_favorite": bool(r["is_favorite"]),
                    "ingredients": [dict(i) for i in ing_rows],
                }
            )
        return recipes


@app.post("/recipes", status_code=201)
def create_recipe(payload: RecipeCreate):
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO recipes (title, category, prep_mins, instructions, is_favorite)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                payload.title.strip(),
                payload.category.strip(),
                payload.prep_mins,
                payload.instructions.strip(),
                1 if payload.is_favorite else 0,
            ),
        )
        recipe_id = cur.lastrowid
        for ing in payload.ingredients:
            conn.execute(
                """
                INSERT INTO ingredients (recipe_id, name, quantity, unit)
                VALUES (?, ?, ?, ?)
                """,
                (recipe_id, ing.name.strip().lower(), ing.quantity, ing.unit.strip().lower()),
            )
        conn.commit()
        return {"id": recipe_id, "title": payload.title.strip()}


@app.patch("/recipes/{recipe_id}/favorite")
def toggle_favorite(recipe_id: int):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT is_favorite FROM recipes WHERE id = ?", (recipe_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Recipe not found")
        next_val = 0 if row["is_favorite"] else 1
        conn.execute(
            "UPDATE recipes SET is_favorite = ? WHERE id = ?", (next_val, recipe_id)
        )
        conn.commit()
        return {"id": recipe_id, "is_favorite": bool(next_val)}


@app.delete("/recipes/{recipe_id}")
def delete_recipe(recipe_id: int):
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Recipe not found")
        return {"deleted": True, "id": recipe_id}


@app.get("/meal-plan")
def get_meal_plan():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT mp.id, mp.day_of_week, mp.meal_slot, mp.recipe_id, r.title, r.category
            FROM meal_plan mp
            JOIN recipes r ON mp.recipe_id = r.id
            """
        ).fetchall()
        return [dict(r) for r in rows]


@app.post("/meal-plan", status_code=201)
def assign_meal_plan(payload: MealPlanAssign):
    with get_connection() as conn:
        recipe = conn.execute(
            "SELECT id FROM recipes WHERE id = ?", (payload.recipe_id,)
        ).fetchone()
        if not recipe:
            raise HTTPException(status_code=404, detail="Recipe not found")
        conn.execute(
            """
            INSERT INTO meal_plan (recipe_id, day_of_week, meal_slot)
            VALUES (?, ?, ?)
            ON CONFLICT(day_of_week, meal_slot)
            DO UPDATE SET recipe_id = excluded.recipe_id
            """,
            (payload.recipe_id, payload.day_of_week, payload.meal_slot),
        )
        conn.commit()
        return {"status": "saved", **payload.model_dump()}


@app.get("/grocery-list")
def get_grocery_list():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT
              LOWER(TRIM(i.name)) AS name,
              LOWER(TRIM(i.unit)) AS unit,
              ROUND(SUM(i.quantity), 2) AS total_qty
            FROM meal_plan mp
            JOIN ingredients i ON mp.recipe_id = i.recipe_id
            GROUP BY LOWER(TRIM(i.name)), LOWER(TRIM(i.unit))
            ORDER BY name ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]
