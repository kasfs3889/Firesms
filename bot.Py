import os
import re
import time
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

# Credentials (environment variables ya yahan set karein)
BOT_TOKEN = os.getenv("BOT_TOKEN", "YAHAN_NAYA_BOT_TOKEN_DALEIN")
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "YAHAN_ACCOUNT_SID_DALEIN")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "YAHAN_AUTH_TOKEN_DALEIN")
TWILIO_FROM_NUMBER = os.getenv("TWILIO_FROM_NUMBER", "+1234567890")

PHONE_PATTERN = re.compile(r"^\+[1-9]\d{6,14}$")

# Conversation states
ASK_NUMBERS, ASK_MESSAGE, CONFIRM_SEND = range(3)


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
    raw_text = update.message.text.strip()

    raw_list = [item.strip() for item in raw_text.split(",") if item.strip()]
    valid_numbers = []
    invalid_numbers = []

    for num in raw_list:
        if PHONE_PATTERN.match(num):
            valid_numbers.append(num)
        else:
            invalid_numbers.append(num)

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
        "Ab woh message likhein jo aap bhejna chahte hain:",
        reply_markup=cancel_keyboard(),
    )
    return ASK_MESSAGE


async def receive_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg_text = update.message.text.strip()
    if not msg_text:
        await update.message.reply_text(
            "Message khaali nahi ho sakta. Kripya text likhein:",
            reply_markup=cancel_keyboard(),
        )
        return ASK_MESSAGE

    context.user_data["message_body"] = msg_text
    numbers = context.user_data.get("target_numbers", [])
    invalid = context.user_data.get("invalid_numbers", [])

    preview_lines = [
        "Kripya details check karein:",
        f"• Numbers ({len(numbers)}): {', '.join(numbers)}",
        f"• Message: {msg_text}",
    ]
    if invalid:
        preview_lines.append(f"• Skipped invalid: {', '.join(invalid)}")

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
        result += "\nErrors:\n" + "\n".join(errors)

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


def main():
    if "YAHAN_" in BOT_TOKEN or not BOT_TOKEN:
        raise ValueError("Kripya apna valid BOT_TOKEN set karein.")

    app = ApplicationBuilder().token(BOT_TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(start_single_sms, pattern="^mode_single$"),
            CallbackQueryHandler(start_bulk_sms, pattern="^mode_bulk$"),
        ],
        states={
            ASK_NUMBERS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_numbers),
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

    print("Interactive SMS Bot chal raha hai...")
    app.run_polling()


if __name__ == "__main__":
    main()
