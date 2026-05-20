"""
Run this separately to send weekly plan emails every Monday at 8 AM.
Usage: python scheduler.py
"""

import os
import sqlite3
import json
from dotenv import load_dotenv
from apscheduler.schedulers.blocking import BlockingScheduler
from emails import send_weekly_plan

load_dotenv()

DB = "database.db"


def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def send_all_weekly_plans():
    print("[Scheduler] Sending weekly plans...")

    db = get_db()
    c  = db.cursor()

    # Get all subscribed users
    c.execute("""
        SELECT id, name, email FROM users
        WHERE is_subscribed=1
    """)
    users = c.fetchall()

    sent = 0
    for user in users:
        # Get their latest plan
        c.execute("""
            SELECT id FROM plans
            WHERE user_id=?
            ORDER BY created_at DESC LIMIT 1
        """, (user["id"],))
        plan = c.fetchone()

        if not plan:
            continue

        c.execute("""
            SELECT m.name, m.calories, m.protein, m.carbs, m.fat
            FROM plan_meals pm
            JOIN meals m ON pm.meal_id = m.id
            WHERE pm.plan_id=?
            ORDER BY pm.id ASC
        """, (plan["id"],))
        meals = [dict(m) for m in c.fetchall()]

        if not meals:
            continue

        try:
            send_weekly_plan(user["name"], user["email"], meals)
            sent += 1
        except Exception as e:
            print(f"[Error] {user['email']}: {e}")

    db.close()
    print(f"[Scheduler] Done — {sent}/{len(users)} emails sent.")


if __name__ == "__main__":
    scheduler = BlockingScheduler()

    # Every Monday at 8:00 AM
    scheduler.add_job(
        send_all_weekly_plans,
        trigger="cron",
        day_of_week="mon",
        hour=8,
        minute=0
    )

    print("[Scheduler] Running — weekly emails fire every Monday at 8 AM.")
    print("[Scheduler] Press Ctrl+C to stop.")

    # Fire immediately on start for testing
    send_all_weekly_plans()

    scheduler.start()