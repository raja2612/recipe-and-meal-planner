from pathlib import Path
import sys
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import db
import main


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    test_db = tmp_path / "test_meal_planner.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    monkeypatch.setattr(db, "SCHEMA_PATH", BACKEND_DIR / "schema.sql")
    db.init_db()

    with TestClient(main.app) as test_client:
        yield test_client


def test_recipe_creation_and_listing(client: TestClient):
    payload = {
        "title": "Egg Bhurji",
        "category": "Breakfast",
        "prep_mins": 15,
        "instructions": "Scramble with onions and spices.",
        "is_favorite": False,
        "ingredients": [
            {"name": "Eggs", "quantity": 4, "unit": "pcs"},
            {"name": "Onion", "quantity": 1, "unit": "pcs"},
        ],
    }

    res = client.post("/recipes", json=payload)
    assert res.status_code == 201
    recipe_id = res.json()["id"]

    recipes = client.get("/recipes").json()
    assert len(recipes) == 1
    assert recipes[0]["id"] == recipe_id
    assert recipes[0]["is_favorite"] is False
    assert recipes[0]["ingredients"] == [
        {"id": 1, "name": "eggs", "quantity": 4.0, "unit": "pcs"},
        {"id": 2, "name": "onion", "quantity": 1.0, "unit": "pcs"},
    ]


def test_favorite_toggling_and_404(client: TestClient):
    missing = client.patch("/recipes/9999/favorite")
    assert missing.status_code == 404

    recipe_id = client.post(
        "/recipes",
        json={"title": "Sprout Salad", "category": "Lunch", "prep_mins": 10},
    ).json()["id"]

    assert client.patch(f"/recipes/{recipe_id}/favorite").json()["is_favorite"] is True
    assert client.patch(f"/recipes/{recipe_id}/favorite").json()["is_favorite"] is False


def test_meal_plan_upsert_and_404(client: TestClient):
    missing = client.post(
        "/meal-plan",
        json={"recipe_id": 1234, "day_of_week": "Mon", "meal_slot": "Lunch"},
    )
    assert missing.status_code == 404

    r1 = client.post("/recipes", json={"title": "Oats Bowl", "category": "Breakfast"}).json()["id"]
    r2 = client.post("/recipes", json={"title": "Paneer Wrap", "category": "Breakfast"}).json()["id"]

    assert client.post("/meal-plan", json={"recipe_id": r1, "day_of_week": "Tue", "meal_slot": "Breakfast"}).status_code == 201
    assert client.post("/meal-plan", json={"recipe_id": r2, "day_of_week": "Tue", "meal_slot": "Breakfast"}).status_code == 201

    plan = client.get("/meal-plan").json()
    assert len(plan) == 1
    assert plan[0]["recipe_id"] == r2


def test_grocery_aggregation_across_planned_meals(client: TestClient):
    r_eggs = client.post(
        "/recipes",
        json={
            "title": "Boiled Eggs",
            "category": "Breakfast",
            "ingredients": [
                {"name": " Eggs ", "quantity": 3, "unit": "pcs"},
                {"name": "Salt", "quantity": 0.5, "unit": "tsp"},
            ],
        },
    ).json()["id"]
    r_omelette = client.post(
        "/recipes",
        json={
            "title": "Masala Omelette",
            "category": "Dinner",
            "ingredients": [
                {"name": "eggs", "quantity": 2, "unit": "pcs"},
                {"name": "salt", "quantity": 0.25, "unit": "tsp"},
            ],
        },
    ).json()["id"]

    client.post("/meal-plan", json={"recipe_id": r_eggs, "day_of_week": "Mon", "meal_slot": "Breakfast"})
    client.post("/meal-plan", json={"recipe_id": r_omelette, "day_of_week": "Mon", "meal_slot": "Dinner"})

    items = client.get("/grocery-list").json()
    assert items == [
        {"name": "eggs", "unit": "pcs", "total_qty": 5.0},
        {"name": "salt", "unit": "tsp", "total_qty": 0.75},
    ]


def test_recipe_query_filters(client: TestClient):
    r_fav = client.post(
        "/recipes",
        json={"title": "Chicken Bowl", "category": "Lunch", "is_favorite": True},
    ).json()["id"]
    client.post(
        "/recipes",
        json={"title": "Upma", "category": "Breakfast", "is_favorite": False},
    )

    by_cat = client.get("/recipes", params={"category": "lunch"}).json()
    assert [r["id"] for r in by_cat] == [r_fav]

    by_fav = client.get("/recipes", params={"favorite": True}).json()
    assert [r["id"] for r in by_fav] == [r_fav]

    combined = client.get("/recipes", params={"category": "Breakfast", "favorite": False}).json()
    assert len(combined) == 1
    assert combined[0]["title"] == "Upma"


def test_invalid_payloads_return_422(client: TestClient):
    # Empty title + non-positive ingredient quantity
    bad_recipe = client.post(
        "/recipes",
        json={
            "title": "",
            "ingredients": [{"name": "rice", "quantity": 0, "unit": "cups"}],
        },
    )
    assert bad_recipe.status_code == 422

    # Invalid day_of_week and meal_slot patterns
    bad_plan = client.post(
        "/meal-plan",
        json={"recipe_id": 1, "day_of_week": "Monday", "meal_slot": "Brunch"},
    )
    assert bad_plan.status_code == 422


def test_delete_recipe_cascades_ingredients_and_meal_plan(client: TestClient):
    assert client.delete("/recipes/9999").status_code == 404

    recipe_id = client.post(
        "/recipes",
        json={
            "title": "Dal Tadka",
            "category": "Dinner",
            "ingredients": [{"name": "toor dal", "quantity": 1, "unit": "cup"}],
        },
    ).json()["id"]
    client.post("/meal-plan", json={"recipe_id": recipe_id, "day_of_week": "Wed", "meal_slot": "Dinner"})

    res = client.delete(f"/recipes/{recipe_id}")
    assert res.status_code == 200
    assert res.json() == {"deleted": True, "id": recipe_id}

    assert client.get("/recipes").json() == []
    assert client.get("/meal-plan").json() == []
    assert client.get("/grocery-list").json() == []

    with db.get_connection() as conn:
        ing_count = conn.execute("SELECT COUNT(*) AS c FROM ingredients").fetchone()["c"]
        plan_count = conn.execute("SELECT COUNT(*) AS c FROM meal_plan").fetchone()["c"]
    assert ing_count == 0
    assert plan_count == 0
