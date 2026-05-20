# Omnifood Backend (Flask + SQLite)

This is a small Flask API used by the Omnifood frontend for user accounts and meal plans.

## Endpoints (summary)

- `/` – Health check (`GET`), returns a simple text message.
- `/signup` – Create a user (`POST`, JSON body with `name`, `email`, `password`, `diet`, `dislikes` (list), `plan`).
- `/login` – Log in an existing user (`POST`, JSON body with `email`, `password`). Returns basic user info.
- `/generate-meal-plan/<user_id>` – Generate a meal plan based on the user's diet and dislikes (`GET` to preview, `POST` to generate and save a plan).
- `/meal-plans/<user_id>` – List recent meal plans for a user (`GET`).
- `/meal-plans/<user_id>/<plan_id>` – Get a specific meal plan (`GET`).
- `/meal-plans/<user_id>/<plan_id>/reuse` – Duplicate an existing plan as a new one (`POST`).
- `/me` – Get the current user's profile (`GET`, expects `?user_id=<id>` query param).
- `/users/<user_id>` – Update user profile (`PATCH`, JSON body can include `diet`, `dislikes` (list), `plan`).

## Database

- SQLite file: `database.db` in this folder.
- Tables:
  - `users` – stores basic account, diet preferences, and plan type.
  - `meal_plans` – stores generated meal plans per user.
- Schema is automatically created and lightly migrated when the app starts.

If the database file ever gets into a bad state, you can repair or recreate it:

```bash
cd omnifood-backend
python init_db.py
```

## Setup & Running Locally

1. **Create a virtual environment (recommended)**

   ```bash
   cd omnifood-backend
   python -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

2. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

3. **Run the backend**

   ```bash
   python app.py
   ```

   By default it runs in debug mode on `http://127.0.0.1:5000` with CORS open to any origin.

## Notes

- Meal data is loaded from `meals.json` in this folder.
- The schema initialization is idempotent, so it's safe to start the app or run `init_db.py` multiple times.
