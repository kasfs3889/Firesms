import csv
import io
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

# Naya Bot Token + baaki credentials (environment variables ya yahan set karein)
BOT_TOKEN = os.getenv("BOT_TOKEN", "8956324188:AAHN8LRhhowTFhemtA816-EZNPPE3uf7l3s")
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "YAHAN_ACCOUNT_SID_DALEIN")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "YAHAN_AUTH_TOKEN_DALEIN")
TWILIO_FROM_NUMBER = os.getenv("TWILIO_FROM_NUMBER", "+1234567890")

APP_URL = (os.getenv("APP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
PING_INTERVAL_SECONDS = int(os.getenv("PING_INTERVAL_SECONDS", "600"))

# Phone number regex (+countrycode ke saath, jaise +919876543210)
PHONE_PATTERN = re.compile(r"^\+[1-9]\d{6,14}$")
# File ke andar se possible phone tokens nikalne ke liye
TOKEN_SPLIT_PATTERN = re.compile(r"[\s,;|]+")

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
                InlineKeyboardButton("Bulk SMS (Text / File)", callback_data="mode_bulk"),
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


def normalize_and_validate_numbers(raw_tokens: list[str]) -> tuple[list[str], list[str]]:
    """Numbers ko clean/validate karta hai aur duplicate valid numbers hatata hai."""
    valid_numbers: list[str] = []
    invalid_numbers: list[str] = []
    seen = set()

    for token in raw_tokens:
        cleaned = token.strip().strip("'\"")
        if not cleaned:
            continue
        if PHONE_PATTERN.match(cleaned):
            if cleaned not in seen:
                seen.add(cleaned)
                valid_numbers.append(cleaned)
        else:
            invalid_numbers.append(cleaned)

    return valid_numbers, invalid_numbers


def extract_numbers_from_file_bytes(file_bytes: bytes, filename: str) -> list[str]:
    """TXT ya CSV file ke bytes se phone tokens nikalta hai."""
    text = file_bytes.decode("utf-8-sig", errors="ignore")
    lower_name = (filename or "").lower()
    tokens: list[str] = []

    if lower_name.endswith(".csv"):
        reader = csv.reader(io.StringIO(text))
        for row in reader:
            for cell in row:
                for part in TOKEN_SPLIT_PATTERN.split(cell.strip()):
                    if part:
                        tokens.append(part)
    else:
        for part in TOKEN_SPLIT_PATTERN.split(text.strip()):
            if part:
                tokens.append(part)

    return tokens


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
        "2. Numbers type karein ya .txt / .csv file upload karein (jaise +919876543210).\n"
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
        "Bulk SMS ke liye:\n"
        "• Comma se alag karke numbers likhein: `+919876543210, +919876543211`\n"
        "• Ya `.txt` / `.csv` file bhej dein (har number country code ke saath ho).",
        parse_mode="Markdown",
        reply_markup=cancel_keyboard(),
    )
    return ASK_NUMBERS


async def receive_numbers_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = context.user_data.get("sms_mode", "single")
    raw_text = (update.message.text or "").strip()
    raw_tokens = [item for item in TOKEN_SPLIT_PATTERN.split(raw_text) if item]

    valid_numbers, invalid_numbers = normalize_and_validate_numbers(raw_tokens)

    if mode == "single" and len(valid_numbers) != 1:
        await update.message.reply_text(
            "Single SMS ke liye sirf 1 valid number dein (jaise `+919876543210`).",
            parse_mode="Markdown",
            reply_markup=cancel_keyboard(),
        )
        return ASK_NUMBERS

    if not valid_numbers:
        await update.message.reply_text(
            "Koi valid number nahi mila. Country code ke saath number dein (jaise `+919876543210`).",
            parse_mode="Markdown",
            reply_markup=cancel_keyboard(),
        )
        return ASK_NUMBERS

    context.user_data["target_numbers"] = valid_numbers
    context.user_data["invalid_numbers"] = invalid_numbers

    await update.message.reply_text(
        f"{len(valid_numbers)} valid number(s) mil gaye.\n"
        "Ab woh message likhein jo aap bhejna chahte hain:",
        reply_markup=cancel_keyboard(),
    )
    return ASK_MESSAGE


async def receive_numbers_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = context.user_data.get("sms_mode", "bulk")
    doc = update.message.document

    if not doc:
        await update.message.reply_text(
            "Kripya ek `.txt` ya `.csv` file bhejein ya numbers likh kar bhejein.",
            parse_mode="Markdown",
            reply_markup=cancel_keyboard(),
        )
        return ASK_NUMBERS

    filename = doc.file_name or ""
    if not (filename.lower().endswith(".txt") or filename.lower().endswith(".csv")):
        await update.message.reply_text(
            "Sirf `.txt` ya `.csv` file supported hai. Kripya sahi file bhejein:",
            parse_mode="Markdown",
            reply_markup=cancel_keyboard(),
        )
        return ASK_NUMBERS

    tg_file = await doc.get_file()
    file_bytes = bytes(await tg_file.download_as_bytearray())
    raw_tokens = extract_numbers_from_file_bytes(file_bytes, filename)
    valid_numbers, invalid_numbers = normalize_and_validate_numbers(raw_tokens)

    if mode == "single" and len(valid_numbers) != 1:
        await update.message.reply_text(
            "Single SMS ke liye file mein theek 1 valid number hona chahiye.",
            reply_markup=cancel_keyboard(),
        )
        return ASK_NUMBERS

    if not valid_numbers:
        await update.message.reply_text(
            "File mein koi valid number (+countrycode) nahi mila. Kripya doosri file ya numbers bhejein:",
            reply_markup=cancel_keyboard(),
        )
        return ASK_NUMBERS

    context.user_data["target_numbers"] = valid_numbers
    context.user_data["invalid_numbers"] = invalid_numbers

    await update.message.reply_text(
        f"File `{filename}` se {len(valid_numbers)} valid number(s) mil gaye.\n"
        "Ab woh message likhein jo aap bhejna chahte hain:",
        parse_mode="Markdown",
        reply_markup=cancel_keyboard(),
    )
    return ASK_MESSAGE


async def receive_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg_text = (update.message.text or "").strip()
    if not msg_text:
        await update.message.reply_text(
            "Message khaali nahi ho sakta. Kripya text likhein:",
            reply_markup=cancel_keyboard(),
        )
        return ASK_MESSAGE

    context.user_data["message_body"] = msg_text
    numbers = context.user_data.get("target_numbers", [])
    invalid = context.user_data.get("invalid_numbers", [])

    sample_nums = ", ".join(numbers[:10])
    if len(numbers) > 10:
        sample_nums += f" ... (+{len(numbers) - 10} aur)"

    preview_lines = [
        "Kripya details check karein:",
        f"• Total Numbers: {len(numbers)}",
        f"• Sample: {sample_nums}",
        f"• Message: {msg_text}",
    ]
    if invalid:
        preview_lines.append(f"• Skipped invalid tokens: {len(invalid)}")

    await update.message.reply_text(
        "\n".join(preview_lines),
        reply_markup=confirm_keyboard(),
    )
    return CONFIRM_SEND


async def confirm_send(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    numbers = context.user_data.get("target_numbers", [])
    msg_text = context.user_data.get("message_body", "")

    if not numbers or not msg_text:
        context.user_data.clear()
        await query.edit_message_text(
            "Session expire ho gaya. Dobara shuru karein:",
            reply_markup=main_menu_keyboard(),
        )
        return ConversationHandler.END

    await query.edit_message_text(
        f"{len(numbers)} number(s) par SMS bheja ja raha hai..."
    )

    sent_count = 0
    errors = []

    for num in numbers:
        try:
            send_sms_via_twilio(num, msg_text)
            sent_count += 1
        except Exception as exc:
            errors.append(f"{num}: {exc}")
        time.sleep(1.0)

    context.user_data.clear()

    result = f"Complete: {sent_count}/{len(numbers)} SMS bheje gaye."
    if errors:
        shown_errors = errors[:10]
        result += "\nErrors:\n" + "\n".join(shown_errors)
        if len(errors) > 10:
            result += f"\n... (+{len(errors) - 10} aur errors)"

    await query.message.reply_text(result, reply_markup=main_menu_keyboard())
    return ConversationHandler.END


async def flow_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data.clear()
    await query.edit_message_text(
        "Process cancel kar diya gaya.",
        reply_markup=main_menu_keyboard(),
    )
    return ConversationHandler.END


def run_telegram_bot():
    if not BOT_TOKEN or "YAHAN_" in BOT_TOKEN:
        raise ValueError("Kripya apna valid BOT_TOKEN set karein.")

    app = ApplicationBuilder().token(BOT_TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(start_single_sms, pattern="^mode_single$"),
            CallbackQueryHandler(start_bulk_sms, pattern="^mode_bulk$"),
        ],
        states={
            ASK_NUMBERS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_numbers_text),
                MessageHandler(filters.Document.ALL, receive_numbers_file),
                CallbackQueryHandler(flow_cancel, pattern="^flow_cancel$"),
            ],
            ASK_MESSAGE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_message),
                CallbackQueryHandler(flow_cancel, pattern="^flow_cancel$"),
            ],
            CONFIRM_SEND: [
                CallbackQueryHandler(confirm_send, pattern="^flow_confirm$"),
                CallbackQueryHandler(flow_cancel, pattern="^flow_cancel$"),
            ],
        },
        fallbacks=[
            CommandHandler("start", start),
            CallbackQueryHandler(flow_cancel, pattern="^flow_cancel$"),
        ],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv_handler)
    app.add_handler(CallbackQueryHandler(info_help, pattern="^info_help$"))

    print("Telegram bot background thread mein start ho raha hai...")
    app.run_polling(stop_signals=None)


def keep_alive_loop():
    if not APP_URL:
        print("Keep-alive skipped: APP_URL set nahi hai.")
        return

    health_url = f"{APP_URL}/health"
    print(f"Keep-alive active: har {PING_INTERVAL_SECONDS}s mein {health_url} ping hoga.")

    while True:
        time.sleep(PING_INTERVAL_SECONDS)
        try:
            resp = requests.get(health_url, timeout=15)
            print(f"Keep-alive ping status: {resp.status_code}")
        except Exception as exc:
            print(f"Keep-alive ping failed: {exc}")


def start_background_services():
    threading.Thread(target=run_telegram_bot, daemon=True).start()
    threading.Thread(target=keep_alive_loop, daemon=True).start()


start_background_services()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    web_app.run(host="0.0.0.0", port=port)
