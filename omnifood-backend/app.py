import os
import sqlite3
import jwt
import requests
import anthropic
import hmac
import hashlib
import secrets
import hashlib
from flask_cors import CORS
from functools import wraps
from dotenv import load_dotenv
from flask_limiter import Limiter
from google.oauth2 import id_token
from datetime import datetime, timedelta, UTC
from flask import Flask, json, request, jsonify
from flask_limiter.util import get_remote_address
from google.auth.transport import requests as google_requests
from emails import send_welcome, send_payment_receipt, send_weekly_plan
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ai_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else None

# ================= CONFIG =================
SECRET_KEY         = os.getenv("SECRET_KEY", "fallback_secret")
ADMIN_EMAIL        = os.getenv("ADMIN_EMAIL", "admin@omnifood.com")
ADMIN_PASSWORD     = os.getenv("ADMIN_PASSWORD", "admin123")
PAYSTACK_SECRET    = os.getenv("PAYSTACK_SECRET_KEY", "")
PAYSTACK_PUBLIC    = os.getenv("PAYSTACK_PUBLIC_KEY", "")
PRICE_STARTER      = int(os.getenv("PRICE_STARTER", 39900))
PRICE_COMPLETE     = int(os.getenv("PRICE_COMPLETE", 64900))

app = Flask(__name__)
CORS(app)

DB = "database.db"

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://"
)


# ================= DATABASE =================
def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    db = get_db()
    c = db.cursor()

    c.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        email TEXT UNIQUE,
        password TEXT,
        diet TEXT,
        allergies TEXT,
        dislikes TEXT,
        goal TEXT,
        calorie_target INTEGER DEFAULT 2000,
        role TEXT DEFAULT 'user',
        is_subscribed INTEGER DEFAULT 0,
        plan TEXT DEFAULT 'free',
        referral_code TEXT UNIQUE,
        referred_by TEXT
    )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS password_resets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL,
            used INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS meals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        diet TEXT NOT NULL,
        calories INTEGER NOT NULL,
        category TEXT NOT NULL,
        protein INTEGER DEFAULT 0,
        carbs INTEGER DEFAULT 0,
        fat INTEGER DEFAULT 0,
        ingredients TEXT DEFAULT '',
        instructions TEXT DEFAULT '',
        prep_time INTEGER DEFAULT 0,
        image_url TEXT DEFAULT ''
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS plans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS plan_meals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        plan_id INTEGER NOT NULL,
        meal_id INTEGER NOT NULL,
        FOREIGN KEY(plan_id) REFERENCES plans(id),
        FOREIGN KEY(meal_id) REFERENCES meals(id)
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        amount REAL NOT NULL,
        plan TEXT NOT NULL,
        status TEXT DEFAULT 'pending',
        reference TEXT UNIQUE,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS generation_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )
    """)

    db.commit()
    db.close()


# ================= AUTH =================
def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        token = request.headers.get("Authorization", "")
        if token.startswith("Bearer "):
            token = token.split(" ")[1]
        if not token:
            return jsonify({"error": "Missing token"}), 401
        try:
            decoded = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
            request.user = decoded
        except jwt.ExpiredSignatureError:
            return jsonify({"error": "Token expired"}), 401
        except Exception:
            return jsonify({"error": "Invalid token"}), 401
        return f(*args, **kwargs)
    return wrapper


def require_admin(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if request.user.get("role") != "admin":
            return jsonify({"error": "Unauthorized"}), 403
        return f(*args, **kwargs)
    return wrapper


# ================= HELPERS =================
def make_token(payload):
    payload["exp"] = datetime.now(UTC) + timedelta(days=1)
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")


def check_generation_limit(user_id, plan, referred_by=None):
    """
    Free users: 1/week normally, 2/week with referral.
    Paid users: unlimited.
    """
    if plan in ("Starter", "Complete"):
        return True

    db    = get_db()
    c     = db.cursor()
    c.execute("""
        SELECT COUNT(*) FROM generation_log
        WHERE user_id=?
        AND created_at >= datetime('now', '-7 days')
    """, (user_id,))
    count = c.fetchone()[0]
    db.close()

    weekly_limit = 2 if referred_by else 1
    return count < weekly_limit


def log_generation(user_id):
    db = get_db()
    c  = db.cursor()
    c.execute("INSERT INTO generation_log (user_id) VALUES (?)", (user_id,))
    db.commit()
    db.close()


# ================= REGISTER =================
@app.route("/register", methods=["POST"])
def register():
    data     = request.get_json()
    name     = data.get("name", "").strip()
    email    = data.get("email", "").strip().lower()
    password = data.get("password", "").strip()
    diet     = data.get("diet", "")
    goal     = data.get("goal", "")
    dislikes = ",".join(data.get("dislikes", []))

    if not name or not email or not password:
        return jsonify({"error": "All fields required"}), 400

    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters"}), 400

    # Generate unique referral code
    import random, string
    ref_code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))

    db = get_db()
    c  = db.cursor()

    try:
        c.execute("""
            INSERT INTO users (name, email, password, diet, goal, dislikes, referral_code)
            VALUES (?,?,?,?,?,?,?)
        """, (name, email, generate_password_hash(password), diet, goal, dislikes, ref_code))

        db.commit()

        # Send welcome email (non-blocking)
        try:
            send_welcome(name, email)
        except Exception as e:
            print(f"[Welcome email error] {e}")

        user_id = c.lastrowid

        token = make_token({"user_id": user_id, "role": "user"})

        return jsonify({
            "message": "Account created successfully",
            "token": token,
            "user": {
                "id":   user_id,
                "name": name,
                "email": email,
                "role": "user"
            }
        }), 201

    except sqlite3.IntegrityError:
        return jsonify({"error": "Email already exists"}), 409
    finally:
        db.close()


# ================= LOGIN =================
@app.route("/login", methods=["POST"])
@limiter.limit("10 per minute")
def login():
    data = request.get_json()
    email    = data.get("email", "").strip().lower()
    password = data.get("password", "").strip()

    # Admin check — credentials from .env, not hardcoded
    if email == ADMIN_EMAIL.lower() and password == ADMIN_PASSWORD:
        token = make_token({"user_id": 0, "role": "admin"})
        return jsonify({
            "token": token,
            "user":  {"id": 0, "name": "Administrator", "email": email, "role": "admin"}
        })

    db = get_db()
    c  = db.cursor()
    c.execute("SELECT * FROM users WHERE email=?", (email,))
    user = c.fetchone()
    db.close()

    if not user:
        return jsonify({"error": "User not found"}), 404

    if not check_password_hash(user["password"], password):
        return jsonify({"error": "Wrong password"}), 401

    token = make_token({"user_id": user["id"], "role": user["role"]})

    return jsonify({
        "token": token,
        "user":  {
            "id":    user["id"],
            "name":  user["name"],
            "email": user["email"],
            "role":  user["role"]
        }
    })


# ================= USER =================
@app.route("/user/<int:user_id>", methods=["GET"])
@require_auth
def get_user(user_id):
    if request.user.get("user_id") != user_id:
        return jsonify({"error": "Unauthorized"}), 403
    db = get_db()
    c  = db.cursor()
    c.execute("""
        SELECT id, name, email, diet, goal, dislikes,
               is_subscribed, plan, calorie_target, referral_code
        FROM users WHERE id=?
    """, (user_id,))
    user = c.fetchone()
    db.close()

    if not user:
        return jsonify({"error": "User not found"}), 404

    return jsonify({
        "id":             user["id"],
        "name":           user["name"],
        "email":          user["email"],
        "diet":           user["diet"],
        "goal":           user["goal"],
        "dislikes":       user["dislikes"].split(",") if user["dislikes"] else [],
        "is_subscribed":  bool(user["is_subscribed"]),
        "plan":           user["plan"] or "free",
        "calorie_target": user["calorie_target"] or 2000,
        "referral_code":  user["referral_code"] or ""
    })


@app.route("/users/<int:user_id>", methods=["PATCH"])
@require_auth
def update_user(user_id):
    if request.user.get("user_id") != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    data     = request.get_json()
    name     = data.get("name", "").strip()
    diet     = data.get("diet", "")
    goal     = data.get("goal", "")
    dislikes = ",".join(data.get("dislikes", []))
    calorie  = data.get("calorie_target", 2000)

    db = get_db()
    c  = db.cursor()
    c.execute("""
        UPDATE users SET name=?, diet=?, goal=?, dislikes=?, calorie_target=?
        WHERE id=?
    """, (name, diet, goal, dislikes, calorie, user_id))
    db.commit()
    db.close()

    return jsonify({"message": "Profile updated"})


# ================= PAYSTACK =================
@app.route("/payment/initialize", methods=["POST"])
@require_auth
def initialize_payment():
    data = request.get_json()

    plan = data.get("plan", "Starter")
    email = data.get("email", "")
    user_id = request.user.get("user_id")

    if not email:
        return jsonify({"error": "Email required"}), 400

    amount = PRICE_COMPLETE if plan == "Complete" else PRICE_STARTER

    headers = {
        "Authorization": f"Bearer {PAYSTACK_SECRET}",
        "Content-Type": "application/json"
    }

    payload = {
        "email": email,
        "amount": amount,
        "currency": "GHS",
        "metadata": {
            "user_id": user_id,
            "plan": plan
        },
        "callback_url": f"{os.getenv('APP_URL')}/confirmation.html"
    }

    try:
        res = requests.post(
            "https://api.paystack.co/transaction/initialize",
            json=payload,
            headers=headers,
            timeout=10
        )

        body = res.json()

        if not body.get("status"):
            return jsonify({"error": body.get("message")}), 400

        reference = body["data"]["reference"]

        db = get_db()
        c = db.cursor()

        c.execute("""
            INSERT INTO payments
            (user_id, amount, plan, status, reference)
            VALUES (?, ?, ?, 'pending', ?)
        """, (
            user_id,
            amount / 100,
            plan,
            reference
        ))

        db.commit()
        db.close()

        return jsonify({
            "authorization_url": body["data"]["authorization_url"],
            "reference": reference,
            "public_key": PAYSTACK_PUBLIC
        })

    except requests.RequestException:
        return jsonify({"error": "Paystack unavailable"}), 503


@app.route("/payment/verify", methods=["POST"])
@require_auth
def verify_payment():
    data = request.get_json()
    reference = data.get("reference")

    if not reference:
        return jsonify({"error": "Reference required"}), 400

    headers = {
        "Authorization": f"Bearer {PAYSTACK_SECRET}"
    }

    try:
        res = requests.get(
            f"https://api.paystack.co/transaction/verify/{reference}",
            headers=headers,
            timeout=10
        )

        body = res.json()

        if not body.get("status"):
            return jsonify({"error": "Verification failed"}), 400

        tx = body["data"]

        if tx["status"] != "success":
            return jsonify({"error": "Payment not successful"}), 400

        meta = tx["metadata"]
        user_id = meta["user_id"]
        plan = meta["plan"]

        db = get_db()
        c = db.cursor()

        c.execute("""
            UPDATE payments
            SET status='paid'
            WHERE reference=?
        """, (reference,))

        c.execute("""
            UPDATE users
            SET is_subscribed=1,
                plan=?
            WHERE id=?
        """, (plan, user_id))

        db.commit()

        c.execute("SELECT name,email FROM users WHERE id=?", (user_id,))
        user = c.fetchone()

        if user:
            try:
                send_payment_receipt(
                    user["name"],
                    user["email"],
                    plan,
                    tx["amount"] / 100,
                    reference
                )
            except:
                pass

        db.close()

        return jsonify({
            "message": "Payment verified",
            "plan": plan
        })

    except requests.RequestException:
        return jsonify({"error": "Paystack unavailable"}), 503

# ================= PAYSTACK WEBHOOK =================
@app.route("/payment/webhook", methods=["POST"])
def paystack_webhook():

    signature = request.headers.get("x-paystack-signature")

    expected = hmac.new(
        PAYSTACK_SECRET.encode(),
        request.data,
        hashlib.sha512
    ).hexdigest()

    if signature != expected:
        return "Invalid signature", 401

    event = request.get_json()

    if event["event"] != "charge.success":
        return "ok", 200

    data = event["data"]

    reference = data["reference"]
    user_id = data["metadata"]["user_id"]
    plan = data["metadata"]["plan"]

    db = get_db()
    c = db.cursor()

    c.execute("""
        UPDATE payments
        SET status='paid'
        WHERE reference=?
    """, (reference,))

    c.execute("""
        UPDATE users
        SET is_subscribed=1,
            plan=?
        WHERE id=?
    """, (plan, user_id))

    db.commit()
    db.close()

    return "ok", 200


# ================= MEAL PLANS =================
@app.route("/meal-plans/<int:user_id>", methods=["GET"])
def get_meal_plans(user_id):
    db = get_db()
    c  = db.cursor()

    c.execute("""
        SELECT id, created_at FROM plans
        WHERE user_id=? ORDER BY created_at DESC
    """, (user_id,))
    plans = c.fetchall()

    result = []
    for plan in plans:
        c.execute("""
            SELECT m.id, m.name, m.diet, m.calories,
                   m.category, m.protein, m.carbs, m.fat
            FROM plan_meals pm
            JOIN meals m ON pm.meal_id = m.id
            WHERE pm.plan_id=?
        """, (plan["id"],))
        meals = c.fetchall()
        total_cal = sum(m["calories"] for m in meals if m["calories"])

        result.append({
            "id":             plan["id"],
            "created_at":     plan["created_at"],
            "meal_count":     len(meals),
            "total_calories": total_cal,
            "meals": [dict(m) for m in meals]
        })

    db.close()
    return jsonify(result)

def generate_with_ai(user):
    """
    Calls Claude to generate a personalised 7-day meal plan.
    Returns a list of 7 meal dicts or raises an exception.
    """
    import json as _json

    diet     = user["diet"]     or "Balanced"
    goal     = user["goal"]     or "eat healthier"
    dislikes = user["dislikes"] or "none"
    calories = user["calorie_target"] or 2000
    daily_cal = round(calories / 3)  # per-meal target

    prompt = f"""You are a professional nutritionist and chef.
Generate a 7-day personalised meal plan for a user with these details:
- Diet type: {diet}
- Fitness goal: {goal.replace("_", " ")}
- Foods to avoid: {dislikes}
- Daily calorie target: {calories} kcal (roughly {daily_cal} kcal per meal)

Return ONLY a valid JSON array of exactly 7 meal objects.
Each object must have these exact keys:
  name         (string)
  diet         (string — must match the user's diet type above)
  calories     (integer)
  category     (one of: Breakfast, Lunch, Dinner, Snack)
  protein      (integer, grams)
  carbs        (integer, grams)
  fat          (integer, grams)
  prep_time    (integer, minutes)
  ingredients  (array of strings, e.g. ["200g chicken breast", "1 tbsp olive oil"])
  instructions (string, 2-4 concise sentences describing how to prepare it)

Rules:
- Vary the categories across the 7 days (mix Breakfast, Lunch, Dinner)
- Keep calories within 15% of the per-meal target
- Do not include any of the disliked foods
- Be specific with ingredient quantities
- Return ONLY the JSON array, no explanation, no markdown fences
"""

    message = ai_client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}]
    )

    raw  = message.content[0].text.strip()

    # Strip markdown fences if model adds them anyway
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()

    meals = _json.loads(raw)

    if not isinstance(meals, list) or len(meals) == 0:
        raise ValueError("AI returned empty or invalid meal list")

    return meals[:7]


@app.route("/generate-meal-plan/<int:user_id>", methods=["POST"])
@require_auth
@limiter.limit("20 per hour")
def generate_meal_plan(user_id):
    if request.user.get("user_id") != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    db = get_db()
    c  = db.cursor()

    c.execute("""
        SELECT name, diet, goal, dislikes,
            calorie_target, plan, referred_by
        FROM users WHERE id=?
    """, (user_id,))
    user = c.fetchone()


    if not user:
        db.close()
        return jsonify({"error": "User not found"}), 404

    if not check_generation_limit(user_id, user["plan"], user["referred_by"]):
        db.close()
        return jsonify({
            "error":  "Free plan limit reached",
            "detail": "Free users can generate 1 plan per week. Upgrade for unlimited plans."
        }), 429

    # ── Try AI generation first ──────────────────────────────────────
    ai_meals = None

    if ai_client:
        try:
            ai_meals = generate_with_ai(user)
        except Exception as e:
            print(f"[AI generation failed, falling back to DB] {e}")
            ai_meals = None

    # ── Fallback: pull from database ─────────────────────────────────
    if not ai_meals:
        diet = user["diet"]
        if diet:
            c.execute("""
                SELECT id, name, diet, calories, category,
                       protein, carbs, fat, ingredients,
                       instructions, prep_time
                FROM meals WHERE diet=?
                ORDER BY RANDOM() LIMIT 7
            """, (diet,))
        else:
            c.execute("""
                SELECT id, name, diet, calories, category,
                       protein, carbs, fat, ingredients,
                       instructions, prep_time
                FROM meals ORDER BY RANDOM() LIMIT 7
            """)
        rows = c.fetchall()
        ai_meals = [dict(r) for r in rows]

    # ── Save plan ─────────────────────────────────────────────────────
    c.execute("INSERT INTO plans (user_id) VALUES (?)", (user_id,))
    plan_id = c.lastrowid

    saved = []
    for meal in ai_meals:
        # AI meals won't have a DB id — insert them as new meals
        if not meal.get("id"):
            c.execute("""
                INSERT INTO meals
                    (name, diet, calories, category,
                     protein, carbs, fat,
                     ingredients, instructions, prep_time)
                VALUES (?,?,?,?,?,?,?,?,?,?)
            """, (
                meal.get("name", ""),
                meal.get("diet",  user["diet"] or "Balanced"),
                meal.get("calories", 0),
                meal.get("category", "Lunch"),
                meal.get("protein",  0),
                meal.get("carbs",    0),
                meal.get("fat",      0),
                json.dumps(meal.get("ingredients", [])),
                meal.get("instructions", ""),
                meal.get("prep_time", 0)
            ))
            meal["id"] = c.lastrowid

        c.execute("""
            INSERT INTO plan_meals (plan_id, meal_id)
            VALUES (?, ?)
        """, (plan_id, meal["id"]))

        saved.append(meal)

    log_generation(user_id)
    db.commit()
    db.close()

    return jsonify({"plan_id": plan_id, "meals": saved}), 201

# ================= ADMIN =================
@app.route("/admin/dashboard", methods=["GET"])
@require_auth
@require_admin
def admin_dashboard():
    db = get_db()
    c  = db.cursor()

    c.execute("SELECT COUNT(*) FROM users")
    total_users = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM meals")
    total_meals = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM payments WHERE status='paid'")
    total_payments = c.fetchone()[0]

    c.execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE status='paid'")
    total_revenue = c.fetchone()[0]

    db.close()

    return jsonify({
        "items": [
            {"type": "users",    "count": total_users},
            {"type": "meals",    "count": total_meals},
            {"type": "payments", "count": total_payments},
            {"type": "revenue",  "count": round(total_revenue, 2)}
        ],
        "page": 1, "total_pages": 1
    })


@app.route("/admin/users", methods=["GET"])
@require_auth
@require_admin
def admin_users():
    page   = int(request.args.get("page", 1))
    limit  = int(request.args.get("limit", 10))
    search = request.args.get("search", "").strip()
    offset = (page - 1) * limit

    db = get_db()
    c  = db.cursor()

    if search:
        c.execute("SELECT COUNT(*) FROM users WHERE name LIKE ? OR email LIKE ?",
                  (f"%{search}%", f"%{search}%"))
        total = c.fetchone()[0]
        c.execute("""
            SELECT id, name, email, is_subscribed, plan
            FROM users WHERE name LIKE ? OR email LIKE ?
            ORDER BY id DESC LIMIT ? OFFSET ?
        """, (f"%{search}%", f"%{search}%", limit, offset))
    else:
        c.execute("SELECT COUNT(*) FROM users")
        total = c.fetchone()[0]
        c.execute("""
            SELECT id, name, email, is_subscribed, plan
            FROM users ORDER BY id DESC LIMIT ? OFFSET ?
        """, (limit, offset))

    users = c.fetchall()
    db.close()

    return jsonify({
        "items": [dict(u) for u in users],
        "total": total,
        "page":  page,
        "total_pages": max(1, -(-total // limit))
    })


@app.route("/admin/users/<int:user_id>/upgrade", methods=["PATCH"])
@require_auth
@require_admin
def upgrade_user(user_id):
    data = request.get_json(silent=True) or {}
    plan = data.get("plan", "Starter")

    db = get_db()
    c  = db.cursor()

    c.execute("SELECT is_subscribed FROM users WHERE id=?", (user_id,))
    user = c.fetchone()
    if not user:
        db.close()
        return jsonify({"error": "User not found"}), 404

    c.execute("UPDATE users SET is_subscribed=1, plan=? WHERE id=?", (plan, user_id))
    db.commit()
    db.close()

    return jsonify({"message": f"User upgraded to {plan}"})


@app.route("/admin/users/<int:user_id>/ban", methods=["PATCH"])
@require_auth
@require_admin
def ban_user(user_id):
    db = get_db()
    c  = db.cursor()
    c.execute("DELETE FROM users WHERE id=?", (user_id,))
    db.commit()
    db.close()
    return jsonify({"message": "User deleted"})


@app.route("/admin/meals", methods=["GET"])
@require_auth
@require_admin
def admin_get_meals():
    page   = int(request.args.get("page", 1))
    limit  = int(request.args.get("limit", 10))
    search = request.args.get("search", "").strip()
    offset = (page - 1) * limit

    db = get_db()
    c  = db.cursor()

    if search:
        c.execute("SELECT COUNT(*) FROM meals WHERE name LIKE ?", (f"%{search}%",))
        total = c.fetchone()[0]
        c.execute("""
            SELECT id, name, diet, calories, category
            FROM meals WHERE name LIKE ?
            ORDER BY id ASC LIMIT ? OFFSET ?
        """, (f"%{search}%", limit, offset))
    else:
        c.execute("SELECT COUNT(*) FROM meals")
        total = c.fetchone()[0]
        c.execute("""
            SELECT id, name, diet, calories, category
            FROM meals ORDER BY id ASC LIMIT ? OFFSET ?
        """, (limit, offset))

    meals = c.fetchall()
    db.close()

    return jsonify({
        "items": [dict(m) for m in meals],
        "total": total,
        "page":  page,
        "total_pages": max(1, -(-total // limit))
    })


@app.route("/admin/meals", methods=["POST"])
@require_auth
@require_admin
def add_meal():
    data = request.get_json()
    db   = get_db()
    c    = db.cursor()
    c.execute("""
        INSERT INTO meals (name, diet, calories, category)
        VALUES (?, ?, ?, ?)
    """, (data["name"], data["diet"], data["calories"], data["category"]))
    db.commit()
    db.close()
    return jsonify({"message": "Meal added"}), 201


@app.route("/admin/meals/<int:id>", methods=["PUT"])
@require_auth
@require_admin
def update_meal(id):
    data = request.get_json()
    db   = get_db()
    c    = db.cursor()
    c.execute("""
        UPDATE meals SET name=?, diet=?, calories=?, category=?
        WHERE id=?
    """, (data["name"], data["diet"], data["calories"], data["category"], id))
    db.commit()
    db.close()
    return jsonify({"message": "Meal updated"})


@app.route("/admin/meals/<int:id>", methods=["DELETE"])
@require_auth
@require_admin
def delete_meal(id):
    db = get_db()
    c  = db.cursor()
    c.execute("DELETE FROM meals WHERE id=?", (id,))
    db.commit()
    db.close()
    return jsonify({"message": "Deleted"})


@app.route("/admin/payments", methods=["GET"])
@require_auth
@require_admin
def admin_payments():
    page   = int(request.args.get("page", 1))
    limit  = int(request.args.get("limit", 10))
    search = request.args.get("search", "").strip()
    offset = (page - 1) * limit

    db = get_db()
    c  = db.cursor()

    if search:
        c.execute("""
            SELECT COUNT(*) FROM payments p
            JOIN users u ON p.user_id = u.id
            WHERE u.name LIKE ? OR u.email LIKE ?
        """, (f"%{search}%", f"%{search}%"))
        total = c.fetchone()[0]
        c.execute("""
            SELECT p.id, p.user_id, u.name, u.email,
                   p.amount, p.plan, p.status, p.created_at
            FROM payments p JOIN users u ON p.user_id = u.id
            WHERE u.name LIKE ? OR u.email LIKE ?
            ORDER BY p.created_at DESC LIMIT ? OFFSET ?
        """, (f"%{search}%", f"%{search}%", limit, offset))
    else:
        c.execute("SELECT COUNT(*) FROM payments")
        total = c.fetchone()[0]
        c.execute("""
            SELECT p.id, p.user_id, u.name, u.email,
                   p.amount, p.plan, p.status, p.created_at
            FROM payments p JOIN users u ON p.user_id = u.id
            ORDER BY p.created_at DESC LIMIT ? OFFSET ?
        """, (limit, offset))

    payments = c.fetchall()
    db.close()

    return jsonify({
        "items": [dict(p) for p in payments],
        "total": total,
        "page":  page,
        "total_pages": max(1, -(-total // limit))
    })

# ================= SHOPPING LIST =================
@app.route("/shopping-list/<int:user_id>", methods=["GET"])
@require_auth
def get_shopping_list(user_id):
    if request.user.get("user_id") != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    plan_id = request.args.get("plan_id")

    db = get_db()
    c  = db.cursor()

    # Get the most recent plan if no plan_id given
    if plan_id:
        c.execute("""
            SELECT pm.meal_id, m.name, m.ingredients, m.category
            FROM plan_meals pm
            JOIN meals m ON pm.meal_id = m.id
            WHERE pm.plan_id = ?
        """, (plan_id,))
    else:
        c.execute("""
            SELECT id FROM plans
            WHERE user_id = ?
            ORDER BY created_at DESC LIMIT 1
        """, (user_id,))
        latest = c.fetchone()
        if not latest:
            db.close()
            return jsonify({"items": {}, "plan_id": None})

        plan_id = latest["id"]
        c.execute("""
            SELECT pm.meal_id, m.name, m.ingredients, m.category
            FROM plan_meals pm
            JOIN meals m ON pm.meal_id = m.id
            WHERE pm.plan_id = ?
        """, (plan_id,))

    meals = c.fetchall()
    db.close()

    # Consolidate all ingredients across all meals
    # Group by inferred category
    CATEGORIES = {
        "produce":   ["tomato","lettuce","spinach","kale","onion","garlic","pepper",
                      "carrot","broccoli","cucumber","lemon","lime","avocado","banana",
                      "apple","berry","berries","mushroom","potato","sweet potato",
                      "zucchini","cabbage","celery","ginger","herb","parsley","cilantro",
                      "basil","mint","thyme","rosemary","spring onion","leek"],
        "proteins":  ["chicken","beef","pork","fish","salmon","tuna","shrimp","egg",
                      "tofu","tempeh","lentil","chickpea","bean","turkey","lamb",
                      "tilapia","sardine","prawn","duck","venison"],
        "dairy":     ["milk","cheese","yogurt","butter","cream","ghee","feta",
                      "mozzarella","parmesan","cheddar","ricotta"],
        "grains":    ["rice","pasta","bread","oat","flour","quinoa","barley","corn",
                      "tortilla","noodle","couscous","bulgur","cereal","granola"],
        "pantry":    ["oil","salt","pepper","sugar","honey","vinegar","sauce","stock",
                      "broth","cumin","turmeric","paprika","cinnamon","soy","coconut",
                      "almond","cashew","peanut","walnut","seed","spice","seasoning",
                      "baking","mustard","ketchup","mayo","syrup","jam","nut"],
    }

    def infer_category(ingredient_text):
        lower = ingredient_text.lower()
        for cat, keywords in CATEGORIES.items():
            for kw in keywords:
                if kw in lower:
                    return cat
        return "other"

    grouped = {
        "produce":  [],
        "proteins": [],
        "dairy":    [],
        "grains":   [],
        "pantry":   [],
        "other":    []
    }

    seen = set()

    for meal in meals:
        try:
            import json as _json
            ingredients = _json.loads(meal["ingredients"]) if meal["ingredients"] else []
        except Exception:
            ingredients = []

        for ing in ingredients:
            key = ing.strip().lower()
            if key in seen:
                continue
            seen.add(key)
            cat = infer_category(ing)
            grouped[cat].append({
                "text":    ing,
                "meal":    meal["name"],
                "checked": False
            })

    # Remove empty categories
    result = {k: v for k, v in grouped.items() if v}

    return jsonify({"items": result, "plan_id": plan_id})


# ================= MEAL SWAP =================
@app.route("/meal-swap/<int:user_id>", methods=["POST"])
@require_auth
def meal_swap(user_id):
    if request.user.get("user_id") != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    data    = request.get_json()
    plan_id = data.get("plan_id")
    meal_id = data.get("meal_id")   # the meal to replace

    if not plan_id or not meal_id:
        return jsonify({"error": "plan_id and meal_id required"}), 400

    db = get_db()
    c  = db.cursor()

    # Get the user's diet and the current meal's category
    c.execute("SELECT diet FROM users WHERE id=?", (user_id,))
    user = c.fetchone()

    c.execute("SELECT diet, category FROM meals WHERE id=?", (meal_id,))
    current_meal = c.fetchone()

    if not current_meal:
        db.close()
        return jsonify({"error": "Meal not found"}), 404

    diet     = user["diet"]     if user     else None
    category = current_meal["category"]

    # Get all meal IDs already in this plan
    c.execute("""
        SELECT meal_id FROM plan_meals WHERE plan_id=?
    """, (plan_id,))
    used_ids = [r["meal_id"] for r in c.fetchall()]
    used_ids_str = ",".join(str(i) for i in used_ids) if used_ids else "0"

    # Find a replacement — same category, same diet, not already in plan
    if diet:
        c.execute(f"""
            SELECT id, name, diet, calories, category,
                   protein, carbs, fat, ingredients,
                   instructions, prep_time
            FROM meals
            WHERE category=? AND diet=?
            AND id NOT IN ({used_ids_str})
            ORDER BY RANDOM() LIMIT 1
        """, (category, diet))
    else:
        c.execute(f"""
            SELECT id, name, diet, calories, category,
                   protein, carbs, fat, ingredients,
                   instructions, prep_time
            FROM meals
            WHERE category=?
            AND id NOT IN ({used_ids_str})
            ORDER BY RANDOM() LIMIT 1
        """, (category,))

    replacement = c.fetchone()

    # Fallback: same diet, any category
    if not replacement and diet:
        c.execute(f"""
            SELECT id, name, diet, calories, category,
                   protein, carbs, fat, ingredients,
                   instructions, prep_time
            FROM meals
            WHERE diet=?
            AND id NOT IN ({used_ids_str})
            ORDER BY RANDOM() LIMIT 1
        """, (diet,))
        replacement = c.fetchone()

    # Last resort: any meal not in the plan
    if not replacement:
        c.execute(f"""
            SELECT id, name, diet, calories, category,
                   protein, carbs, fat, ingredients,
                   instructions, prep_time
            FROM meals
            WHERE id NOT IN ({used_ids_str})
            ORDER BY RANDOM() LIMIT 1
        """)
        replacement = c.fetchone()

    if not replacement:
        db.close()
        return jsonify({"error": "No replacement meal available"}), 404

    # Update plan_meals
    c.execute("""
        UPDATE plan_meals SET meal_id=?
        WHERE plan_id=? AND meal_id=?
    """, (replacement["id"], plan_id, meal_id))

    db.commit()
    db.close()

    return jsonify({"meal": dict(replacement)})

# ================= NUTRITION =================
@app.route("/nutrition/<int:user_id>", methods=["GET"])
@require_auth
def get_nutrition(user_id):
    if request.user.get("user_id") != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    plan_id = request.args.get("plan_id")

    db = get_db()
    c  = db.cursor()

    if not plan_id:
        c.execute("""
            SELECT id FROM plans
            WHERE user_id=?
            ORDER BY created_at DESC LIMIT 1
        """, (user_id,))
        latest = c.fetchone()
        if not latest:
            db.close()
            return jsonify({"days": [], "totals": {}, "plan_id": None})
        plan_id = latest["id"]

    c.execute("""
        SELECT m.name, m.calories, m.protein,
               m.carbs, m.fat, m.category
        FROM plan_meals pm
        JOIN meals m ON pm.meal_id = m.id
        WHERE pm.plan_id = ?
        ORDER BY pm.id ASC
    """, (plan_id,))
    meals = c.fetchall()

    # Get user's calorie target
    c.execute("SELECT calorie_target FROM users WHERE id=?", (user_id,))
    u = c.fetchone()
    calorie_target = u["calorie_target"] if u else 2000

    db.close()

    DAYS = ["Monday","Tuesday","Wednesday",
            "Thursday","Friday","Saturday","Sunday"]

    days = []
    for i, meal in enumerate(meals):
        days.append({
            "day":      DAYS[i] if i < 7 else f"Day {i+1}",
            "name":     meal["name"],
            "calories": meal["calories"] or 0,
            "protein":  meal["protein"]  or 0,
            "carbs":    meal["carbs"]    or 0,
            "fat":      meal["fat"]      or 0,
            "category": meal["category"]
        })

    total_cal     = sum(d["calories"] for d in days)
    total_protein = sum(d["protein"]  for d in days)
    total_carbs   = sum(d["carbs"]    for d in days)
    total_fat     = sum(d["fat"]      for d in days)
    total_macros  = total_protein + total_carbs + total_fat

    return jsonify({
        "plan_id":        plan_id,
        "calorie_target": calorie_target,
        "days":           days,
        "totals": {
            "calories":       total_cal,
            "protein":        total_protein,
            "carbs":          total_carbs,
            "fat":            total_fat,
            "avg_per_day":    round(total_cal / 7) if days else 0,
            "protein_pct":    round((total_protein * 4 / (total_cal or 1)) * 100),
            "carbs_pct":      round((total_carbs   * 4 / (total_cal or 1)) * 100),
            "fat_pct":        round((total_fat     * 9 / (total_cal or 1)) * 100),
            "protein_ratio":  round(total_protein / total_macros * 100) if total_macros else 0,
            "carbs_ratio":    round(total_carbs   / total_macros * 100) if total_macros else 0,
            "fat_ratio":      round(total_fat     / total_macros * 100) if total_macros else 0
        }
    })

# ================= REFERRAL =================
@app.route("/referral/apply", methods=["POST"])
@require_auth
def apply_referral():
    user_id = request.user.get("user_id")
    data    = request.get_json()
    code    = data.get("code", "").strip().upper()

    if not code:
        return jsonify({"error": "Code required"}), 400

    db = get_db()
    c  = db.cursor()

    # Check user hasn't already used a referral
    c.execute("SELECT referred_by, is_subscribed FROM users WHERE id=?", (user_id,))
    me = c.fetchone()

    if not me:
        db.close()
        return jsonify({"error": "User not found"}), 404

    if me["referred_by"]:
        db.close()
        return jsonify({"error": "You have already used a referral code"}), 400

    if me["is_subscribed"]:
        db.close()
        return jsonify({"error": "Referral only available for free users"}), 400

    # Find the owner of the code — can't refer yourself
    c.execute("""
        SELECT id, name FROM users
        WHERE referral_code=? AND id != ?
    """, (code, user_id))
    referrer = c.fetchone()

    if not referrer:
        db.close()
        return jsonify({"error": "Invalid referral code"}), 404

    # Give the new user one free extra generation this week
    c.execute("""
        UPDATE users SET referred_by=? WHERE id=?
    """, (code, user_id))

    # Give the referrer a free generation bonus too
    c.execute("""
        INSERT INTO generation_log (user_id, created_at)
        VALUES (?, datetime('now', '-8 days'))
    """, (referrer["id"],))
    # Inserting with a date 8 days ago effectively resets their weekly count

    db.commit()
    db.close()

    return jsonify({
        "message": f"Referral applied! You and {referrer['name']} each get a bonus generation."
    })


@app.route("/referral/stats/<int:user_id>", methods=["GET"])
@require_auth
def referral_stats(user_id):
    if request.user.get("user_id") != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    db = get_db()
    c  = db.cursor()

    c.execute("""
        SELECT referral_code FROM users WHERE id=?
    """, (user_id,))
    u = c.fetchone()

    if not u:
        db.close()
        return jsonify({"error": "User not found"}), 404

    code = u["referral_code"] or ""

    # Count how many people used this code
    c.execute("""
        SELECT COUNT(*) FROM users WHERE referred_by=?
    """, (code,))
    total_referrals = c.fetchone()[0]

    # Count how many of those converted to paid
    c.execute("""
        SELECT COUNT(*) FROM users
        WHERE referred_by=? AND is_subscribed=1
    """, (code,))
    converted = c.fetchone()[0]

    db.close()

    return jsonify({
        "code":             code,
        "total_referrals":  total_referrals,
        "converted":        converted,
        "share_url":        f"{os.getenv('APP_URL', '')}/register.html?ref={code}"
    })


# ================= PLAN LIMITS =================
@app.route("/plan/status/<int:user_id>", methods=["GET"])
@require_auth
def plan_status(user_id):
    if request.user.get("user_id") != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    db = get_db()
    c  = db.cursor()

    c.execute("""
        SELECT plan, is_subscribed, referred_by
        FROM users WHERE id=?
    """, (user_id,))
    u = c.fetchone()

    if not u:
        db.close()
        return jsonify({"error": "User not found"}), 404

    plan          = u["plan"] or "free"
    is_subscribed = bool(u["is_subscribed"])
    has_referral  = bool(u["referred_by"])

    # Count generations this week
    c.execute("""
        SELECT COUNT(*) FROM generation_log
        WHERE user_id=?
        AND created_at >= datetime('now', '-7 days')
    """, (user_id,))
    used_this_week = c.fetchone()[0]

    db.close()

    # Free users get 1/week normally, 2/week if they used a referral
    weekly_limit   = 2 if has_referral else 1
    is_paid        = plan in ("Starter", "Complete")
    generations_left = None if is_paid else max(0, weekly_limit - used_this_week)

    # Plan features
    FEATURES = {
        "free": {
            "label":            "Free",
            "meals_per_day":    1,
            "generations":      f"{weekly_limit}/week",
            "shopping_list":    True,
            "nutrition":        True,
            "email_delivery":   False,
            "meal_swap":        True,
            "ai_generation":    False,
        },
        "Starter": {
            "label":            "Starter",
            "meals_per_day":    1,
            "generations":      "Unlimited",
            "shopping_list":    True,
            "nutrition":        True,
            "email_delivery":   True,
            "meal_swap":        True,
            "ai_generation":    True,
        },
        "Complete": {
            "label":            "Complete",
            "meals_per_day":    2,
            "generations":      "Unlimited",
            "shopping_list":    True,
            "nutrition":        True,
            "email_delivery":   True,
            "meal_swap":        True,
            "ai_generation":    True,
        }
    }

    features = FEATURES.get(plan, FEATURES["free"])

    return jsonify({
        "plan":              plan,
        "is_subscribed":     is_subscribed,
        "used_this_week":    used_this_week,
        "weekly_limit":      weekly_limit if not is_paid else None,
        "generations_left":  generations_left,
        "has_referral":      has_referral,
        "features":          features
    })

# ================= GOOGLE AUTH =================
@app.route("/auth/google", methods=["POST"])
def google_auth():
    data     = request.get_json()
    credential = data.get("credential", "")

    if not credential:
        return jsonify({"error": "No credential provided"}), 400

    if not GOOGLE_CLIENT_ID:
        return jsonify({"error": "Google auth not configured"}), 500

    try:
        # Verify the token with Google
        id_info = id_token.verify_oauth2_token(
            credential,
            google_requests.Request(),
            GOOGLE_CLIENT_ID
        )
    except ValueError as e:
        return jsonify({"error": f"Invalid token: {e}"}), 401

    google_id = id_info.get("sub")
    email     = id_info.get("email", "").lower()
    name      = id_info.get("name", "")

    if not email:
        return jsonify({"error": "Could not get email from Google"}), 400

    db = get_db()
    c  = db.cursor()

    # Check if user already exists
    c.execute("SELECT * FROM users WHERE email=?", (email,))
    user = c.fetchone()

    if user:
        # Existing user — log them in
        token = make_token({"user_id": user["id"], "role": user["role"]})
        db.close()

        return jsonify({
            "token": token,
            "user": {
                "id":    user["id"],
                "name":  user["name"],
                "email": user["email"],
                "role":  user["role"]
            },
            "is_new": False
        })

    else:
        # New user — create account
        import random, string
        ref_code = ''.join(
            random.choices(string.ascii_uppercase + string.digits, k=8)
        )

        # Google users get a random unguessable password
        # (they will always log in via Google, never need it)
        random_password = ''.join(
            random.choices(string.ascii_letters + string.digits, k=32)
        )

        try:
            c.execute("""
                INSERT INTO users
                    (name, email, password, diet, goal, referral_code)
                VALUES (?,?,?,?,?,?)
            """, (
                name,
                email,
                generate_password_hash(random_password),
                "",
                "",
                ref_code
            ))
            db.commit()
            user_id = c.lastrowid

            # Send welcome email
            try:
                send_welcome(name, email)
            except Exception as e:
                print(f"[Welcome email error] {e}")

            token = make_token({"user_id": user_id, "role": "user"})
            db.close()

            return jsonify({
                "token": token,
                "user": {
                    "id":    user_id,
                    "name":  name,
                    "email": email,
                    "role":  "user"
                },
                "is_new": True
            }), 201

        except sqlite3.IntegrityError:
            db.close()
            return jsonify({"error": "Account already exists"}), 409

# ================= PASSWORD RESET =================
@app.route("/auth/forgot-password", methods=["POST"])
@limiter.limit("3 per hour")
def forgot_password():
    data  = request.get_json()
    email = data.get("email", "").strip().lower()

    if not email:
        return jsonify({"error": "Email required"}), 400

    db = get_db()
    c  = db.cursor()

    c.execute("SELECT id, name FROM users WHERE email=?", (email,))
    user = c.fetchone()

    # Always return success — never reveal if email exists
    if not user:
        db.close()
        return jsonify({"message": "If that email exists, a reset link has been sent."})

    # Invalidate any existing unused tokens for this user
    c.execute("""
        UPDATE password_resets SET used=1
        WHERE user_id=? AND used=0
    """, (user["id"],))

    # Generate a secure token
    raw_token  = secrets.token_urlsafe(48)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    expires_at = (datetime.now(UTC) + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")

    c.execute("""
        INSERT INTO password_resets (user_id, token_hash, expires_at)
        VALUES (?, ?, ?)
    """, (user["id"], token_hash, expires_at))

    db.commit()
    db.close()

    # Send reset email
    reset_url = f"{os.getenv('APP_URL', 'http://127.0.0.1:5500')}/reset-password.html?token={raw_token}"

    try:
        from emails import send_password_reset
        send_password_reset(user["name"], email, reset_url)
        print(f"[RESET EMAIL] Sent to {email}")
    except Exception as e:
        print(f"[RESET EMAIL ERROR] {type(e).__name__}: {e}")

    return jsonify({"message": "If that email exists, a reset link has been sent."})


@app.route("/auth/reset-password", methods=["POST"])
@limiter.limit("5 per hour")
def reset_password():
    data         = request.get_json()
    raw_token    = data.get("token", "").strip()
    new_password = data.get("password", "").strip()

    if not raw_token or not new_password:
        return jsonify({"error": "Token and password required"}), 400

    if len(new_password) < 8:
        return jsonify({"error": "Password must be at least 8 characters"}), 400

    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()

    db = get_db()
    c  = db.cursor()

    c.execute("""
        SELECT pr.id, pr.user_id, pr.expires_at, pr.used
        FROM password_resets pr
        WHERE pr.token_hash=?
    """, (token_hash,))
    reset = c.fetchone()

    if not reset:
        db.close()
        return jsonify({"error": "Invalid or expired reset link"}), 400

    if reset["used"]:
        db.close()
        return jsonify({"error": "This reset link has already been used"}), 400

    # Check expiry
    expires_at = datetime.strptime(reset["expires_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    if datetime.now(UTC) > expires_at:
        db.close()
        return jsonify({"error": "Reset link has expired. Please request a new one."}), 400

    # Update password and mark token used
    c.execute("""
        UPDATE users SET password=? WHERE id=?
    """, (generate_password_hash(new_password), reset["user_id"]))

    c.execute("""
        UPDATE password_resets SET used=1 WHERE id=?
    """, (reset["id"],))

    db.commit()
    db.close()

    return jsonify({"message": "Password updated successfully. You can now log in."})

# ================= RUN =================
if __name__ == "__main__":
    init_db()
    app.run(debug=True)