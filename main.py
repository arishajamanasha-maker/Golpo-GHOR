import asyncio
import logging
import os
from collections import defaultdict
from openai import AsyncOpenAI
from telegram import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, PicklePersistence, filters)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # keeps the token out of logs

BOT_TOKEN = os.environ["BOT_TOKEN"]
AI_API_KEY = "9130772628:AAEPNv8tJmwsUZM3XPP1BozjlbHhV7zYqMs"  # apnar Groq key ei quote er vitore boshan (repo PRIVATE rakhben)
AI_MODEL = "openai/gpt-oss-120b"
client = AsyncOpenAI(api_key=AI_API_KEY, base_url="https://api.groq.com/openai/v1")
locks = defaultdict(asyncio.Lock)

# key: (label, question, button options)
FIELDS = {
    "genre": ("Genre", "Kon genre er story chan?", ["Romance", "Horror", "Fantasy", "Mystery", "Comedy", "Adventure"]),
    "name": ("Character name", "Ei character er name ki rakhte chan?", []),
    "behavior": ("Behavior", "Character er behavior kemon hobe?", ["Friendly", "Cold", "Funny", "Brave", "Mysterious"]),
    "user_role": ("Apnar role", "Story te apni ke? (name / role)", []),
    "setting": ("Setting", "Story ta kothay ghotbe?", ["Village", "City", "School of magic", "Space"]),
    "language": ("Language", "Kon language e story chan?", ["Bangla", "Banglish", "English"]),
}


def keyboard(key):
    options = FIELDS[key][2]
    rows = [[Btn(o, callback_data=f"set:{key}:{o}") for o in options[i:i + 2]]
            for i in range(0, len(options), 2)]
    rows.append([Btn("⏭ Skip", callback_data=f"set:{key}:")])
    return Markup(rows)


async def ask(message, context, key, editing=False):
    context.user_data["step"] = key
    context.user_data["editing"] = editing
    await message.reply_text(f"{FIELDS[key][1]}\n(Button chapun ba nije likhun)", reply_markup=keyboard(key))


def summary(info):
    return "\n".join(f"{v[0]}: {info.get(k) or '-'}" for k, v in FIELDS.items())


async def save_and_next(message, context, key, value):
    data = context.user_data
    info = data.setdefault("info", {})
    if value:
        info[key] = value[:300]
    if data.get("editing"):
        if value:
            data["notes"] = (data.get("notes", []) + [f"{FIELDS[key][0]} is now {value[:300]}"])[-15:]
        data["step"] = None
        await message.reply_text(f"Updated ✅\n\n{summary(info)}\n\nStory te kichu likhun, ba notun kore shuru korte /force")
        return
    keys = list(FIELDS)
    index = keys.index(key) + 1
    if index < len(keys):
        await ask(message, context, keys[index])
    else:
        data["step"] = None
        await message.reply_text(f"Sob set ✅\n\n{summary(info)}\n\nStory shuru korte /force din.")


def system_prompt(info, notes):
    saved = "\n".join(f"- {n}" for n in notes) or "-"
    return (
        "You write a story exactly as the user directs.\n"
        f"Settings:\n{summary(info)}\n"
        f"User's messages, oldest first (newer overrides older and the settings):\n{saved}\n"
        "Write ONLY what the user asked for. Do not add new characters, events, twists, places or "
        "backstory on your own, and never decide the next event. If the request is short, keep the "
        "reply short. If a message asks for a change (name, behavior, genre, style etc.), apply it "
        "from now on, confirm in one line, and do not continue the story unless asked. "
        "Never repeat older scenes. "
        f"Write in {info.get('language') or 'Banglish'} unless the user asks otherwise. "
        "Give Some Exclusive Story's."
    )


async def tell(update, context, user_text, fresh=False):
    message = update.effective_message
    async with locks[update.effective_user.id]:
        history = [] if fresh else context.user_data.get("history", [])
        history = history + [{"role": "user", "content": user_text}]
        await message.chat.send_action("typing")
        try:
            result = await client.chat.completions.create(
                model=AI_MODEL,
                temperature=0.4,
                messages=[{"role": "system", "content": system_prompt(context.user_data.get("info", {}), context.user_data.get("notes", []))}]
                + history[-8:],
            )
            story = result.choices[0].message.content
            if not story:
                raise ValueError("empty reply")
        except Exception:
            logging.exception("AI request failed")
            await message.reply_text("AI theke reply ashe ni. Ektu pore abar try korun.")
            return
        context.user_data["history"] = (history + [{"role": "assistant", "content": story}])[-8:]
        for i in range(0, len(story), 4000):
            await message.reply_text(story[i:i + 4000])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Story Bot e welcome!\n/new - notun setup\n/force - ja info ache ta diye story\n"
        "/change - kono kichu bodlan\n/info - current settings\n/reset - sob muchun")


async def new(update, context):
    context.user_data.clear()
    await ask(update.message, context, "genre")


async def force(update, context):
    context.user_data["step"] = None
    await tell(update, context, "Start the story using only my settings and messages.", fresh=True)


async def change(update, context):
    rows = [[Btn(v[0], callback_data=f"edit:{k}")] for k, v in FIELDS.items()]
    await update.message.reply_text("Ki change korte chan?", reply_markup=Markup(rows))


async def show_info(update, context):
    await update.message.reply_text(summary(context.user_data.get("info", {})))


async def reset(update, context):
    context.user_data.clear()
    await update.message.reply_text("Sob muche fela hoyeche. /new diye shuru korun.")


async def button(update, context):
    query = update.callback_query
    await query.answer()
    action, key, *value = query.data.split(":", 2)
    if action == "edit":
        await ask(query.message, context, key, editing=True)
    elif context.user_data.get("step") == key:  # ignore old buttons
        await query.edit_message_reply_markup(None)
        await save_and_next(query.message, context, key, value[0])


async def text(update, context):
    step = context.user_data.get("step")
    if step:
        await save_and_next(update.message, context, step, update.message.text.strip())
    else:
        context.user_data["notes"] = (context.user_data.get("notes", []) + [update.message.text[:300]])[-15:]
        await tell(update, context, update.message.text)


def main():
    persistence = PicklePersistence(filepath=os.getenv("DATA_PATH", "bot_data.pkl"))
    app = Application.builder().token(BOT_TOKEN).persistence(persistence).concurrent_updates(True).build()
    for name, func in [("start", start), ("new", new), ("force", force),
                       ("change", change), ("info", show_info), ("reset", reset)]:
        app.add_handler(CommandHandler(name, func))
    app.add_handler(CallbackQueryHandler(button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text))
    app.run_polling()


if __name__ == "__main__":
    main()
