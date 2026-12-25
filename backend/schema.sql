PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS recipes (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  title       TEXT NOT NULL,
  category    TEXT DEFAULT 'Lunch',
  prep_mins   INTEGER DEFAULT 15,
  instructions TEXT DEFAULT '',
  is_favorite INTEGER DEFAULT 0,
  created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ingredients (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  recipe_id   INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  name        TEXT NOT NULL,
  quantity    REAL NOT NULL CHECK (quantity > 0),
  unit        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meal_plan (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  recipe_id   INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  day_of_week TEXT NOT NULL,
  meal_slot   TEXT NOT NULL,
  UNIQUE(day_of_week, meal_slot)
);
