import os
import re
import threading
import time
import requests
from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)
from twilio.rest import Client

# Credentials & App URL (environment variables ya yahan set karein)
BOT_TOKEN = os.getenv("BOT_TOKEN", "8956324188:AAGUN0nz6YLVi_DQP8v1K8elcjehVRGk0ws")
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "YAHAN_ACCOUNT_SID_DALEIN")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "YAHAN_AUTH_TOKEN_DALEIN")
TWILIO_FROM_NUMBER = os.getenv("TWILIO_FROM_NUMBER", "+1234567890")

# Apna deployed URL set karein, jaise "https://my-sms-bot.onrender.com"
APP_URL = (os.getenv("APP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
PING_INTERVAL_SECONDS = int(os.getenv("PING_INTERVAL_SECONDS", "600"))

PHONE_PATTERN = re.compile(r"^\+[1-9]\d{6,14}$")

# Conversation states
ASK_NUMBERS, ASK_MESSAGE, CONFIRM_SEND = range(3)

# Flask web app
web_app = Flask(__name__)


@web_app.route("/")
def home():
    return "Telegram SMS Bot Web Service is running.", 200


@web_app.route("/health")
def health():
    return "OK", 200


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Single SMS", callback_data="mode_single"),
                InlineKeyboardButton("Bulk SMS", callback_data="mode_bulk"),
            ],
            [
                InlineKeyboardButton("Help / Info", callback_data="info_help"),
            ],
        ]
    )


def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Cancel", callback_data="flow_cancel")]]
    )


def confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Send Now", callback_data="flow_confirm"),
                InlineKeyboardButton("Cancel", callback_data="flow_cancel"),
            ]
        ]
    )


def send_sms_via_twilio(to_number: str, message_body: str) -> str:
    if (
        "YAHAN_" in TWILIO_ACCOUNT_SID
        or "YAHAN_" in TWILIO_AUTH_TOKEN
        or "YAHAN_" in TWILIO_FROM_NUMBER
    ):
        raise ValueError("Kripya pehle Twilio credentials aur FROM_NUMBER set karein.")

    client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
    msg = client.messages.create(
        body=message_body,
        from_=TWILIO_FROM_NUMBER,
        to=to_number,
    )
    return msg.sid


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text(
        "Namaste! Main aapka SMS Bot hoon.\n"
        "Shuru karne ke liye neeche se option chunein:",
        reply_markup=main_menu_keyboard(),
    )


async def info_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "Kaise kaam karta hai:\n"
        "1. Single SMS ya Bulk SMS button dabayein.\n"
        "2. Country code ke saath number(s) bhejein (jaise +919876543210).\n"
        "3. Apna message likhein aur Send Now dabayein.\n\n"
        "Note: Sirf unhi numbers ko bhejein jinhone permission di ho.",
        reply_markup=main_menu_keyboard(),
    )


async def start_single_sms(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data["sms_mode"] = "single"

    await query.edit_message_text(
        "Single SMS ke liye 1 mobile number bhejein (country code ke saath):\n"
        "Example: `+919876543210`",
        parse_mode="Markdown",
        reply_markup=cancel_keyboard(),
    )
    return ASK_NUMBERS


async def start_bulk_sms(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data["sms_mode"] = "bulk"

    await query.edit_message_text(
        "Bulk SMS ke liye comma (`,`) se alag karke numbers bhejein:\n"
        "Example: `+919876543210, +919876543211`",
        parse_mode="Markdown",
        reply_markup=cancel_keyboard(),
    )
    return ASK_NUMBERS


async def receive_numbers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = context.user_data.get("sms_mode", "single")
    raw_text = update.message.text.strip
