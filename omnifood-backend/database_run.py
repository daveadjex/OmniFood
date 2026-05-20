import sqlite3
conn = sqlite3.connect('database.db')

# New columns on users
for col in [
    'ALTER TABLE users ADD COLUMN calorie_target INTEGER DEFAULT 2000',
    'ALTER TABLE users ADD COLUMN plan TEXT DEFAULT \"free\"',
    'ALTER TABLE users ADD COLUMN referral_code TEXT',
    'ALTER TABLE users ADD COLUMN referred_by TEXT',
]:
    try:
        conn.execute(col)
    except Exception as e:
        print(f'Skipped: {e}')

# New columns on meals
for col in [
    'ALTER TABLE meals ADD COLUMN protein INTEGER DEFAULT 0',
    'ALTER TABLE meals ADD COLUMN carbs INTEGER DEFAULT 0',
    'ALTER TABLE meals ADD COLUMN fat INTEGER DEFAULT 0',
    'ALTER TABLE meals ADD COLUMN ingredients TEXT DEFAULT \"\"',
    'ALTER TABLE meals ADD COLUMN instructions TEXT DEFAULT \"\"',
    'ALTER TABLE meals ADD COLUMN prep_time INTEGER DEFAULT 0',
    'ALTER TABLE meals ADD COLUMN image_url TEXT DEFAULT \"\"',
]:
    try:
        conn.execute(col)
    except Exception as e:
        print(f'Skipped: {e}')

# New tables
conn.execute('''CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    created_at TEXT DEFAULT (datetime(\"now\")),
    FOREIGN KEY(user_id) REFERENCES users(id)
)''')
conn.execute('''CREATE TABLE IF NOT EXISTS plan_meals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL,
    meal_id INTEGER NOT NULL,
    FOREIGN KEY(plan_id) REFERENCES plans(id),
    FOREIGN KEY(meal_id) REFERENCES meals(id)
)''')
conn.execute('''CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    plan TEXT NOT NULL,
    status TEXT DEFAULT \"pending\",
    reference TEXT UNIQUE,
    created_at TEXT DEFAULT (datetime(\"now\")),
    FOREIGN KEY(user_id) REFERENCES users(id)
)''')
conn.execute('''CREATE TABLE IF NOT EXISTS generation_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    created_at TEXT DEFAULT (datetime(\"now\")),
    FOREIGN KEY(user_id) REFERENCES users(id)
)''')

conn.commit()
conn.close()
print('Migration complete')
