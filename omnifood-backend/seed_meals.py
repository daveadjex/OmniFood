import json
import sqlite3

DB = "database.db"
JSON_FILE = "meals.json"

def seed():
    with open(JSON_FILE, "r") as f:
        meals = json.load(f)["meals"]

    conn = sqlite3.connect(DB)
    c = conn.cursor()

    inserted = 0
    skipped = 0

    for meal in meals:
        name     = meal.get("name", "").strip()
        diet     = meal.get("diet", "").strip()
        calories = meal.get("calories", 0)
        category = meal.get("category", "").strip()

        if not name or not diet or not category:
            print(f"  Skipped (missing fields): {meal}")
            skipped += 1
            continue

        c.execute("""
            INSERT INTO meals (name, diet, calories, category)
            VALUES (?, ?, ?, ?)
        """, (name, diet, int(calories), category))

        inserted += 1

    conn.commit()
    conn.close()

    print(f"\nDone — {inserted} meals inserted, {skipped} skipped.")

if __name__ == "__main__":
    seed()