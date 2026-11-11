
import telebot
from telebot import types
import sqlite3
import os
import sys

TOKEN = os.getenv("BOT_TOKEN")

# Bu yerga Telegram ID raqamingizni yozasiz
OWNER_ID =8293463399

if not TOKEN:
    print("BOT_TOKEN topilmadi!")
    sys.exit()

bot = telebot.TeleBot(TOKEN)
CHANNELS = [
    "@animeUzRu_news"
]
from telebot import apihelper

apihelper.SESSION_TIME_TO_LIVE = 300

def check_subscription(user_id):
    for channel in CHANNELS:
        try:
            member = bot.get_chat_member(channel, user_id)

            if member.status not in ["member", "administrator", "creator"]:
                if not (member.status == "restricted" and member.is_member):
                    return False

        except Exception as e:
            print(f"Obuna tekshirish xatosi ({channel}): {e}")
            return False

    return True


def subscription_menu(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=1)

    markup.add(
        types.InlineKeyboardButton(
            "1-kanal 📢",
            url="https://t.me/AnimeVerseManga"
        ),
        types.InlineKeyboardButton(
            "2-kanal 📢",
            url="https://t.me/animeUzRu_news"
        ),
        types.InlineKeyboardButton(
            "♻️ Tekshirish",
            callback_data="check_sub"
        )
    )

    bot.send_message(
        chat_id,
        "⚠️ Avval homiy kanallarga a'zo bo'ling!",
        reply_markup=markup
    )


def welcome_user(chat_id):
    bot.send_message(
        chat_id,
        "🎬 AnimeVerseUz_RuBot ga xush kelibsiz!\n\n"
        "📩 Anime kodini yuboring va kerakli tilni tanlang.\n\n"
        "🇺🇿 O‘zbekcha | 🇷🇺 Русский"
    )
DB = "videos.db"
admin_state = {}

def init_db():
    conn = sqlite3.connect(DB)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            code TEXT PRIMARY KEY,
            uz TEXT NOT NULL,
            ru TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


init_db()

@bot.message_handler(commands=['start'])
def start(message):
    uid = message.from_user.id

    if uid == OWNER_ID:
        welcome_user(message.chat.id)
        return

    if check_subscription(uid):
        welcome_user(message.chat.id)
    else:
        subscription_menu(message.chat.id)


@bot.message_handler(commands=['id'])
def get_id(message):
    bot.reply_to(
        message,
        f"🆔 Sizning Telegram ID: {message.from_user.id}"
    )


@bot.message_handler(commands=['add'])
def add_video(message):
    if message.from_user.id != OWNER_ID:
        return

    admin_state[message.from_user.id] = {
        "step": "code"
    }

    bot.reply_to(
        message,
        "📝 Video uchun kod yuboring.\n"
        "Masalan: 69"
    )


@bot.message_handler(commands=['cancel'])
def cancel(message):
    admin_state.pop(message.from_user.id, None)
    bot.reply_to(message, "❌ Amal bekor qilindi.")


@bot.message_handler(content_types=['video'])
def receive_video(message):
    uid = message.from_user.id

    if uid != OWNER_ID:
        return

    state = admin_state.get(uid)

    if not state:
        return

    step = state.get("step")

    if step == "uz":
        state["uz"] = message.video.file_id
        state["step"] = "ru"

        bot.reply_to(
            message,
            "🇷🇺 Endi RUSCHA ovozlashtirilgan videoni yuboring."
        )

    elif step == "ru":
        code = state["code"]
        ru_id = message.video.file_id
        uz_id = state["uz"]

        conn = sqlite3.connect(DB)
        conn.execute(
            "INSERT OR REPLACE INTO videos VALUES (?, ?, ?)",
            (code, uz_id, ru_id)
        )
        conn.commit()
        conn.close()

        admin_state.pop(uid, None)

        bot.reply_to(
            message,
            f"✅ Video muvaffaqiyatli saqlandi!\n\n"
            f"🔢 Kod: {code}\n"
            "🇺🇿 O‘zbekcha: tayyor\n"
            "🇷🇺 Ruscha: tayyor"
        )


@bot.message_handler(content_types=['text'])
def text_handler(message):
    uid = message.from_user.id
    text = message.text.strip()

    if uid != OWNER_ID and not check_subscription(uid):
        subscription_menu(message.chat.id)
        return

    if text.startswith('/'):
        return

    state = admin_state.get(uid)
    if uid == OWNER_ID and state and state.get("step") == "code":
        if not text or len(text) > 30:
            bot.reply_to(message, "❌ Kod 1-30 belgidan iborat bo‘lsin.")
            return

        state["code"] = text
        state["step"] = "uz"

        bot.reply_to(
            message,
            "🇺🇿 Endi O‘ZBEKCHA ovozlashtirilgan videoni yuboring."
        )
        return

    conn = sqlite3.connect(DB)
    result = conn.execute(
        "SELECT code FROM videos WHERE code = ?",
        (text,)
    ).fetchone()
    conn.close()

    if not result:
        bot.reply_to(message, "❌ Bunday kod topilmadi.")
        return

    markup = types.InlineKeyboardMarkup(row_width=2)

    markup.add(
        types.InlineKeyboardButton(
            "🇺🇿 O‘zbekcha",
            callback_data=f"lang:uz:{text}"
        ),
        types.InlineKeyboardButton(
            "🇷🇺 Русский",
            callback_data=f"lang:ru:{text}"
        )
    )

    bot.send_message(
        message.chat.id,
        "🎬 Anime topildi!\n\n"
        "Kerakli ovozlashtirish tilini tanlang:\n"
        "Выберите нужный язык озвучки:",
        reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith("lang:"))
def send_video(call):
    try:
        if call.from_user.id != OWNER_ID:
            if not check_subscription(call.from_user.id):
                bot.answer_callback_query(
                    call.id,
                    "❌ Avval kanallarga obuna bo‘ling!",
                    show_alert=True
                )
                subscription_menu(call.message.chat.id)
                return

        _, lang, code = call.data.split(":", 2)

        conn = sqlite3.connect(DB)
        result = conn.execute(
            "SELECT uz, ru FROM videos WHERE code = ?",
            (code,)
        ).fetchone()
        conn.close()

        if not result:
            bot.answer_callback_query(
                call.id,
                "Video topilmadi!"
            )
            return

        file_id = result[0] if lang == "uz" else result[1]

        bot.answer_callback_query(call.id, "Video yuborilmoqda...")

        caption = (
            "🇺🇿 O‘zbekcha ovozlashtirish"
            if lang == "uz"
            else "🇷🇺 Русская озвучка"
        )

        bot.send_video(
            call.message.chat.id,
            file_id,
            caption=caption
        )

    except Exception as e:
        print("Xatolik:", e)
        bot.answer_callback_query(
            call.id,
            "❌ Videoni yuborishda xatolik!"
        )


print("AnimeVerseUz_RuBot ishga tushdi!")
bot.infinity_polling(skip_pending=True)

