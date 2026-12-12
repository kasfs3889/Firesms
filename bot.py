import io
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
import qrcode
import requests
from flask import Flask
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

# ================= CONFIG & ENV =================
BOT_TOKEN = os.getenv("BOT_TOKEN", "8956324188:AAHN8LRhhowTFhemtA816-EZNPPE3uf7l3s")
MAIN_ADMIN_ID = int(os.getenv("MAIN_ADMIN_ID", "0"))  # Optional: apna numeric Telegram ID daalein
APP_URL = (os.getenv("APP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
PING_INTERVAL_SECONDS = int(os.getenv("PING_INTERVAL_SECONDS", "600"))
DB_PATH = os.getenv("DB_PATH", "bot_data.db")

COLOR_BADGES = {
    "red": "🔴",
    "green": "🟢",
    "blue": "🔵",
    "default": "⚪",
}

SUBSCRIPTION_PLANS = {
    "starter": {
        "name": "⚡️ STARTER PLAN",
        "price_label": "$100 USDT",
        "duration_label": "7 Days",
        "days": 7,
        "upi_inr": "8500",
    },
    "pro": {
        "name": "❤️‍🔥 PRO PLAN",
        "price_label": "$200 USDT",
        "duration_label": "30 Days",
        "days": 30,
        "upi_inr": "17000",
    },
    "power": {
        "name": "💎 POWER PLAN",
        "price_label": "$250 USDT",
        "duration_label": "60 Days",
        "days": 60,
        "upi_inr": "21250",
    },
    "ultimate": {
        "name": "🧹 ULTIMATE PLAN",
        "price_label": "$300 USDT",
        "duration_label": "365 Days",
        "days": 365,
        "upi_inr": "25500",
    },
    "lifetime": {
        "name": "🏆 LIFETIME PLAN",
        "price_label": "$500 USDT",
        "duration_label": "Lifetime",
        "days": None,
        "upi_inr": "42500",
    },
}

# Conversation states
(
    ADMIN_PASS_INPUT,
    SET_ADMIN_PASS_INPUT,
    EDIT_PAGE_TEXT,
    ADD_BTN_TITLE,
    ADD_BTN_TARGET_PAGE,
    ADD_BTN_URL,
    SET_UPI_INPUT,
    PAY_WAIT_PROOF,
) = range(8)


# ================= DATABASE =================
def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS pages (
            slug TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            buttons_json TEXT NOT NULL DEFAULT '[]'
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS subscriptions (
            user_id INTEGER PRIMARY KEY,
            plan_key TEXT NOT NULL,
            plan_name TEXT NOT NULL,
            expires_at TEXT
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS payment_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            plan_key TEXT NOT NULL,
            utr TEXT NOT NULL,
            photo_file_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL
        )
        """
    )

    # Default admin password
    cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", ("admin_pass", "admin123"))
    cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", ("upi_id", ""))

    # Default Home Page
    home_buttons = [
        {"title": "💎 Subscription Plans", "color": "blue", "type": "page", "target": "plans"},
        {"title": "👨‍💻 Official Admin", "color": "green", "type": "url", "target": "https://t.me/Sneaky_Pro"},
    ]
    cur.execute(
        "INSERT OR IGNORE INTO pages (slug, title, body, buttons_json) VALUES (?, ?, ?, ?)",
        (
            "home",
            "Home Page",
            "👑 <b>Welcome!</b>\n\nNeeche diye gaye buttons se apna option chunein.",
            json.dumps(home_buttons),
        ),
    )

    # Default Plans Page
    plans_text = (
        "👑 <b>PREMIUM SUBSCRIPTION PLANS</b>\n\n"
        "⚡️ <b>STARTER PLAN</b>\n$100 USDT | 7 Days\n\n"
        "❤️‍🔥 <b>PRO PLAN</b>\n$200 USDT | 30 Days\n\n"
        "💎 <b>POWER PLAN</b>\n$250 USDT | 60 Days\n\n"
        "🧹 <b>ULTIMATE PLAN</b>\n$300 USDT | 365 Days\n\n"
        "🏆 <b>LIFETIME PLAN</b>\n$500 USDT | Lifetime\n\n"
        "👨‍💻 <b>OFFICIAL ADMIN</b>\n@Sneaky_Pro\n\n"
        "⚡️ Fast Verification | Premium Support"
    )
    plans_buttons = [
        {"title": "⚡️ STARTER PLAN ($100 | 7d)", "color": "default", "type": "plan", "target": "starter"},
        {"title": "❤️‍🔥 PRO PLAN ($200 | 30d)", "color": "red", "type": "plan", "target": "pro"},
        {"title": "💎 POWER PLAN ($250 | 60d)", "color": "blue", "type": "plan", "target": "power"},
        {"title": "🧹 ULTIMATE PLAN ($300 | 365d)", "color": "green", "type": "plan", "target": "ultimate"},
        {"title": "🏆 LIFETIME PLAN ($500 | Lifetime)", "color": "green", "type": "plan", "target": "lifetime"},
        {"title": "⬅️ Back to Home", "color": "default", "type": "page", "target": "home"},
    ]
    cur.execute(
        "INSERT OR IGNORE INTO pages (slug, title, body, buttons_json) VALUES (?, ?, ?, ?)",
        ("plans", "Subscription Plans", plans_text, json.dumps(plans_buttons)),
    )

    conn.commit()
    conn.close()


def get_setting(key: str, default: str = "") -> str:
    conn = get_conn()
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def set_setting(key: str, value: str):
    conn = get_conn()
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()
    conn.close()


def list_pages() -> list[dict]:
    conn = get_conn()
    rows = conn.execute("SELECT slug, title, body, buttons_json FROM pages ORDER BY slug").fetchall()
    conn.close()
    result = []
    for r in rows:
        result.append(
            {
                "slug": r["slug"],
                "title": r["title"],
                "body": r["body"],
                "buttons": json.loads(r["buttons_json"] or "[]"),
            }
        )
    return result


def get_page(slug: str) -> dict | None:
    conn = get_conn()
    r = conn.execute("SELECT slug, title, body, buttons_json FROM pages WHERE slug = ?", (slug,)).fetchone()
    conn.close()
    if not r:
        return None
    return {
        "slug": r["slug"],
        "title": r["title"],
        "body": r["body"],
        "buttons": json.loads(r["buttons_json"] or "[]"),
    }


def upsert_page(slug: str, title: str, body: str, buttons: list[dict]):
    conn = get_conn()
    conn.execute(
        """
        INSERT INTO pages (slug, title, body, buttons_json)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
            title = excluded.title,
            body = excluded.body,
            buttons_json = excluded.buttons_json
        """,
        (slug, title, body, json.dumps(buttons)),
    )
    conn.commit()
    conn.close()


def delete_page(slug: str) -> bool:
    if slug == "home":
        return False
    conn = get_conn()
    cur = conn.execute("DELETE FROM pages WHERE slug = ?", (slug,))
    conn.commit()
    conn.close()
    return cur.rowcount > 0


def activate_subscription(user_id: int, plan_key: str) -> str:
    plan = SUBSCRIPTION_PLANS[plan_key]
    if plan["days"] is None:
        expires_str = "Lifetime"
    else:
        exp_dt = datetime.now(timezone.utc) + timedelta(days=plan["days"])
        expires_str = exp_dt.strftime("%Y-%m-%d %H:%M UTC")

    conn = get_conn()
    conn.execute(
        """
        INSERT INTO subscriptions (user_id, plan_key, plan_name, expires_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            plan_key = excluded.plan_key,
            plan_name = excluded.plan_name,
            expires_at = excluded.expires_at
        """,
        (user_id, plan_key, plan["name"], expires_str),
    )
    conn.commit()
    conn.close()
    return expires_str


def get_active_subscription(user_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute(
        "SELECT plan_key, plan_name, expires_at FROM subscriptions WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    if row["expires_at"] != "Lifetime":
        try:
            exp_dt = datetime.strptime(row["expires_at"], "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > exp_dt:
                return None
        except Exception:
            pass
    return dict(row)


# ================= HELPERS
