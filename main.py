import asyncio
import logging
import os
from collections import defaultdict

from openai import AsyncOpenAI
from telegram import (InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
                      ReplyKeyboardMarkup, Update)
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, PicklePersistence, filters)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # keeps the token out of logs

BOT_TOKEN = os.environ["BOT_TOKEN"]
AI_API_KEY = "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"  # apnar Groq key boshan (repo PRIVATE rakhben)
AI_MODEL = "openai/gpt-oss-120b"
client = AsyncOpenAI(api_key=AI_API_KEY, base_url="https://api.groq.com/openai/v1")
locks = defaultdict(asyncio.Lock)

CUSTOM, SUGGESTED, SETTINGS = "✍️ Custom Story", "✨ Suggested Story", "⚙️ Settings"

# Button colors: primary = blue, success = green, danger = red
MENU = ReplyKeyboardMarkup(
    [[KeyboardButton(CUSTOM, style="primary"), KeyboardButton(SUGGESTED, style="success")],
     [KeyboardButton(SETTINGS, style="danger")]],
    resize_keyboard=True, is_persistent=True)


def inline(text, data, color):
    return InlineKeyboardButton(text, callback_data=data, style=color)


SETTINGS_KB = InlineKeyboardMarkup([
    [inline("🌐 Language", "language", "primary")],
    [inline("📏 Story line", "lines", "success")],
    [inline("♻️ Reset", "reset", "danger")]])
LANGUAGE_KB = InlineKeyboardMarkup([
    [inline("Bangla", "lang:Bangla", "primary")],
    [inline("Banglish", "lang:Banglish", "success")],
    [inline("English", "lang:English", "danger")]])
CONFIRM_KB = InlineKeyboardMarkup([[
    inline("✅ Yes, reset", "reset_yes", "danger"),
    inline("❌ No", "reset_no", "success")]])


def system_prompt(data):
    notes = "\n".join(f"- {n}" for n in data.get("notes", [])) or "-"
    if data.get("mode") == "suggested":
        style = "Create a good original story yourself, with a clear plot and interesting characters."
    else:
        style = ("Write ONLY what the user asked for. Do not add new characters, events, twists "
                 "or places on your own.")
    return (
        f"You are a story writer. {style}\n"
        f"User's requests, oldest first (newer overrides older):\n{notes}\n"
        "If the user asks for a change, apply it. Never repeat older scenes.\n"
        f"Write in {data.get('language', 'Banglish')} (Banglish means Bengali in English letters).\n"
        f"Length: exactly {data.get('lines', 15)} lines, one short sentence per line.\n"
        "Give Some Exclusive Story's."
    )


async def tell(update, context, request, fresh=False):
    message = update.effective_message
    data = context.user_data
    async with locks[update.effective_user.id]:
        history = [] if fresh else data.get("history", [])[-6:]
        while history and sum(len(m["content"]) for m in history) > 5000:
            history = history[1:]
        history = history + [{"role": "user", "content": request}]
        await message.chat.send_action("typing")
        try:
            result = await client.chat.completions.create(
                model=AI_MODEL,
                temperature=0.9 if data.get("mode") == "suggested" else 0.4,
                messages=[{"role": "system", "content": system_prompt(data)}] + history,
            )
            story = result.choices[0].message.content
            if not story:
                raise ValueError("empty reply")
        except Exception:
            logging.exception("AI request failed")
            await message.reply_text("AI theke reply ashe ni. Ektu pore abar try korun.")
            return
        data["history"] = history + [{"role": "assistant", "content": story}]
        for i in range(0, len(story), 4000):
            await message.reply_text(story[i:i + 4000], reply_markup=MENU)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["step"] = None
    name = update.effective_user.first_name
    await update.message.reply_text(
        f"Welcome {name}! 📖\nAmi apnar Story Bot. Nicher button theke shuru korun.",
        reply_markup=MENU)


async def force(update, context):
    data = context.user_data
    data["step"] = None
    if not data.get("notes"):
        data["mode"] = "suggested"
    await tell(update, context, "Start the story now.", fresh=True)


async def text(update, context):
    data = context.user_data
    message = update.message
    value = message.text.strip()

    if value == CUSTOM:
        data["step"] = "custom"
        await message.reply_text("Apni kemon story chan? Genre, character, ja ja chan sob likhun.")
    elif value == SUGGESTED:
        data.update(step=None, mode="suggested", notes=[])
        await tell(update, context, "Suggest and write a good story for me.", fresh=True)
    elif value == SETTINGS:
        data["step"] = None
        await message.reply_text("⚙️ Settings", reply_markup=SETTINGS_KB)
    elif data.get("step") == "lines":
        if value.isdecimal() and 1 <= int(value) <= 100:
            data.update(step=None, lines=int(value))
            await message.reply_text(f"✅ Ekhon theke {int(value)} line er story hobe.", reply_markup=MENU)
        else:
            await message.reply_text("1 theke 100 er moddhe ekta number likhun.")
    elif data.get("step") == "custom":
        data.update(step=None, mode="custom", notes=[value[:1500]])
        await tell(update, context, value[:1500], fresh=True)
    elif data.get("history"):
        notes = data.get("notes", [])
        data["notes"] = notes[:1] + (notes[1:] + [value[:300]])[-10:]
        await tell(update, context, value[:1500])
    else:
        await message.reply_text("Age ekta button select korun.", reply_markup=MENU)


async def button(update, context):
    query = update.callback_query
    await query.answer()
    data = context.user_data
    action = query.data
    data["step"] = None
    if action == "language":
        await query.edit_message_text("Language select korun:", reply_markup=LANGUAGE_KB)
    elif action.startswith("lang:"):
        data["language"] = action.split(":")[1]
        await query.edit_message_text(f"✅ Language: {data['language']}")
    elif action == "lines":
        data["step"] = "lines"
        await query.edit_message_text("Koto line er story chan? (1-100 er moddhe number likhun)")
    elif action == "reset":
        await query.edit_message_text("Sotti ki sob settings reset korben?", reply_markup=CONFIRM_KB)
    elif action == "reset_yes":
        data.clear()
        await query.edit_message_text("✅ Sob settings reset hoyeche.")
    elif action == "reset_no":
        await query.edit_message_text("Reset cancel kora hoyeche.")


def main():
    persistence = PicklePersistence(filepath=os.getenv("DATA_PATH", "bot_data.pkl"))
    app = Application.builder().token(BOT_TOKEN).persistence(persistence).concurrent_updates(True).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("force", force))
    app.add_handler(CallbackQueryHandler(button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text))
    app.run_polling()


if __name__ == "__main__":
    main()
