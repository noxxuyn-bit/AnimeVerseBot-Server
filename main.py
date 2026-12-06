
import telebot
from telebot import types
import sqlite3
import os
from pathlib import Path
import sys
import time
import html
import threading
from flask import Flask, jsonify

from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().parent / '.env', override=True)
TOKEN = os.getenv("BOT_TOKEN")
DB = os.getenv("DATABASE_PATH", "videos.db")
os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)

# Bu yerga Telegram ID raqamingizni yozasiz
OWNER_ID = 8293463399

def init_admins():
    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY
        )
    """)
    cursor.executemany(
        "INSERT OR IGNORE INTO admins (user_id) VALUES (?)",
        [(6416383474,), (8912159616,)]
    )
    conn.commit()
    conn.close()

def get_maintenance():
    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            name TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    cursor.execute(
        "INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
        ("maintenance", "0")
    )
    cursor.execute(
        "SELECT value FROM settings WHERE name = ?",
        ("maintenance",)
    )
    result = cursor.fetchone()[0]
    conn.commit()
    conn.close()
    return result == "1"


def set_maintenance(enabled):
    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            name TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    cursor.execute(
        "INSERT OR REPLACE INTO settings (name, value) VALUES (?, ?)",
        ("maintenance", "1" if enabled else "0")
    )
    conn.commit()
    conn.close()


def is_admin(user_id):
    if user_id == OWNER_ID:
        return True
    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
    result = cursor.fetchone()
    conn.close()
    return result is not None

init_admins()

if not TOKEN:
    print("BOT_TOKEN topilmadi!")
    sys.exit()

bot = telebot.TeleBot(TOKEN)

bot.set_my_commands([
    types.BotCommand("start", "Botni ishga tushirish"),
    types.BotCommand("profile", "Mening profilim"),
    types.BotCommand("favorites", "Sevimli animelar"),
    types.BotCommand("id", "Telegram ID"),
    types.BotCommand("help", "Yordam va qo‘llanma"),
    types.BotCommand("cancel", "Amalni bekor qilish"),
], scope=types.BotCommandScopeAllPrivateChats())

CHANNELS = [
    "@AnimeVerseManga"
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
            "♻️ Tekshirish",
            callback_data="check_sub"
        )
    )

    bot.send_message(
        chat_id,
        "⚠️ Avval homiy kanallarga a'zo bo'ling!",
        reply_markup=markup,
        parse_mode="HTML"
    )


@bot.callback_query_handler(func=lambda call: call.data == "premium_buy")
def premium_buy_callback(call):
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        types.InlineKeyboardButton(
            "⭐ 10 kun — 50 Stars", callback_data="premium_10"
        ),
        types.InlineKeyboardButton(
            "⭐ 30 kun — 130 Stars", callback_data="premium_30"
        )
    )
    bot.answer_callback_query(call.id)
    bot.send_message(
        call.message.chat.id,
        "⭐ Premium tarifini tanlang:",
        reply_markup=markup,
        parse_mode="HTML"
    )



@bot.callback_query_handler(func=lambda call: call.data in ("premium_10", "premium_30"))
def premium_payment_callback(call):
    plans = {"premium_10": (10, 50), "premium_30": (30, 130)}
    days, amount = plans[call.data]

    bot.answer_callback_query(call.id)
    bot.send_invoice(
        chat_id=call.message.chat.id,
        title=f"{days} kunlik Premium",
        description=f"AnimeVerse Premium — {days} kun",
        invoice_payload=f"premium:{days}:{call.from_user.id}",
        provider_token="",
        currency="XTR",
        prices=[types.LabeledPrice(
            label=f"{days} kun Premium",
            amount=amount
        )]
    )


@bot.pre_checkout_query_handler(func=lambda q: True)
def process_pre_checkout(query):
    try:
        parts = query.invoice_payload.split(":")
        days = int(parts[1])
        uid = int(parts[2])
        plans = {10: 50, 30: 130}

        valid = (
            len(parts) == 3
            and parts[0] == "premium"
            and days in plans
            and uid == query.from_user.id
            and query.currency == "XTR"
            and query.total_amount == plans[days]
        )
    except (ValueError, IndexError):
        valid = False

    bot.answer_pre_checkout_query(
        query.id,
        ok=valid,
        error_message=None if valid else "To‘lov ma'lumotlari noto‘g‘ri!"
    )


@bot.message_handler(content_types=["successful_payment"])
def successful_payment(message):
    payment = message.successful_payment
    uid = message.from_user.id

    try:
        parts = payment.invoice_payload.split(":")
        days = int(parts[1])
        plans = {10: 50, 30: 130}

        if (
            len(parts) != 3
            or parts[0] != "premium"
            or int(parts[2]) != uid
            or days not in plans
            or payment.currency != "XTR"
            or payment.total_amount != plans[days]
        ):
            bot.reply_to(message, "To‘lov ma'lumotlari noto‘g‘ri!")
            return

        now = int(time.time())
        charge_id = payment.telegram_payment_charge_id
        conn = sqlite3.connect(DB)
        conn.execute("BEGIN IMMEDIATE")

        exists = conn.execute(
            "SELECT 1 FROM star_payments WHERE charge_id = ?",
            (charge_id,)
        ).fetchone()

        if exists:
            conn.rollback()
            conn.close()
            bot.reply_to(message, "Bu to‘lov avval hisobga olingan!")
            return

        row = conn.execute(
            "SELECT expires_at FROM premium_users WHERE user_id = ?",
            (uid,)
        ).fetchone()

        old_expiry = row[0] if row else now
        expires = max(now, old_expiry) + days * 86400

        conn.execute("""
            INSERT INTO star_payments
            (charge_id, user_id, amount, currency, days, paid_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (charge_id, uid, payment.total_amount,
              payment.currency, days, now))

        conn.execute("""
            INSERT INTO premium_users (user_id, expires_at)
            VALUES (?, ?)
            ON CONFLICT(user_id)
            DO UPDATE SET expires_at = excluded.expires_at
        """, (uid, expires))

        conn.commit()
        conn.close()

        bot.reply_to(
            message,
            f"🎉 Premium faollashtirildi!\n"
            f"👑 {days} kun\n"
            f"⭐ {payment.total_amount} Stars\n"
            f"📅 {time.strftime('%d.%m.%Y %H:%M', time.localtime(expires))}"
        )

    except Exception as e:
        print("Premium payment error:", e)
        bot.reply_to(message, "To‘lovni tekshirishda xatolik yuz berdi. Adminga murojaat qiling.")


@bot.callback_query_handler(func=lambda call: call.data == "check_sub")
def check_sub_callback(call):
    if check_subscription(call.from_user.id):
        bot.answer_callback_query(call.id, "✅ Obuna tasdiqlandi!")
        bot.send_message(
            call.message.chat.id,
            "🎉 Barcha kanallarga obuna bo‘lgansiz!"
        )
        welcome_user(call.message.chat.id)
    else:
        bot.answer_callback_query(
            call.id,
            "❌ Hali barcha kanallarga obuna bo‘lmagansiz!",
            show_alert=True
        )
        subscription_menu(call.message.chat.id)


def welcome_user(chat_id):
    conn = sqlite3.connect(DB)
    user = conn.execute(
        "SELECT first_name FROM users WHERE user_id = ?",
        (chat_id,)
    ).fetchone()

    conn.execute(
        "DELETE FROM premium_users WHERE expires_at <= ?",
        (int(time.time()),)
    )

    pro = conn.execute(
        "SELECT 1 FROM premium_users WHERE user_id = ?",
        (chat_id,)
    ).fetchone()

    conn.commit()
    conn.close()

    name = user[0] if user and user[0] else "Foydalanuvchi"

    if pro:
        greeting = f'<tg-emoji emoji-id="5219899949281453881">✅</tg-emoji> <b>PRO {name}</b> — Salom!\n\n'
    else:
        greeting = f'<tg-emoji emoji-id="5319016550248751722">👋</tg-emoji> <b>{name}</b> — Salom!\n\n'

    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton(
        "⭐ Premium olish", callback_data="premium_buy", style="success"
    ))
    markup.add(types.InlineKeyboardButton(
        "⭐ Botni baholash", callback_data="rating:menu", style="success"
    ))
    markup.add(types.InlineKeyboardButton(
        "🔐 Maxfiylik himoyasi",
        url="https://t.me/molumotlarni_cheklashBot?start=animeverse", style="primary"
    ))
    markup.add(types.InlineKeyboardButton(
        "📖 Anime personajlari tarixi",
        url="https://t.me/AnimeVerseManga",
        style="success"
    ))

    bot.send_message(
        chat_id,
        greeting +
        "🎬 Anime kodini yuboring.",
        reply_markup=markup,
        parse_mode="HTML"
    )


admin_state = {}

def notify_anime_followers(code, episode):
    conn = sqlite3.connect(DB)
    users = conn.execute(
        "SELECT user_id FROM anime_follows WHERE code = ?",
        (code,)
    ).fetchall()
    conn.close()

    sent = 0
    for (user_id,) in users:
        try:
            markup = types.InlineKeyboardMarkup(row_width=1)
            markup.add(
                types.InlineKeyboardButton(
                    "🎬 Animeni ko‘rish",
                    callback_data=f"watch:{code}",
                    style="success"
                ),
                types.InlineKeyboardButton(
                    "🔕 Kuzatishni bekor qilish",
                    callback_data=f"follow:del:{code}",
                    style="danger"
                )
            )

            msg_text = (
                '<tg-emoji emoji-id="5375464961822695044">🔔</tg-emoji> '
                'Siz kuzatayotgan animega yangi qism qo‘shildi!\n\n'
                f'<tg-emoji emoji-id="5373330964372004748">📺</tg-emoji> Anime kodi: {code}\n'
                f'<tg-emoji emoji-id="5375464961822695044">🎬</tg-emoji> Qism: {episode}\n\n'
                'Botga kirib yangi qismni tomosha qiling!'
            )
            bot.send_message(
                user_id,
                msg_text,
                reply_markup=markup,
                parse_mode="HTML"
            )
            sent += 1
        except Exception as e:
            print(f"Xabarnoma yuborilmadi ({user_id}): {e}")

    print(f"Anime {code}, {episode}-qism: {sent} ta xabar yuborildi.")


def init_db():
    conn = sqlite3.connect(DB)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            code TEXT PRIMARY KEY,
            uz TEXT,
            ru TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS episodes (
            code TEXT NOT NULL,
            episode INTEGER NOT NULL,
            uz TEXT NOT NULL,
            ru TEXT NOT NULL,
            PRIMARY KEY (code, episode)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            requests INTEGER DEFAULT 0,
            joined_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_users (
            day TEXT,
            user_id INTEGER,
            PRIMARY KEY (day, user_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_requests (
            day TEXT PRIMARY KEY,
            total INTEGER DEFAULT 0
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS favorites (
            user_id INTEGER,
            code TEXT,
            PRIMARY KEY (user_id, code)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS anime_follows (
            user_id INTEGER NOT NULL,
            code TEXT NOT NULL,
            PRIMARY KEY (user_id, code)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS premium_users (
            user_id INTEGER PRIMARY KEY,
            expires_at INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS premium_videos (
            code TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            uz TEXT,
            ru TEXT,
            added_at INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS star_payments (
            charge_id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            amount INTEGER NOT NULL,
            currency TEXT NOT NULL,
            days INTEGER NOT NULL,
            paid_at INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS bot_ratings (
            user_id INTEGER PRIMARY KEY,
            rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    columns = [
        row[1] for row in conn.execute("PRAGMA table_info(bot_ratings)")
    ]
    if "comment" not in columns:
        conn.execute("ALTER TABLE bot_ratings ADD COLUMN comment TEXT")
    conn.commit()
    conn.close()


def show_rating_stats(message):
    if not is_admin(message.from_user.id):
        return

    conn = sqlite3.connect(DB)
    total, average = conn.execute(
        "SELECT COUNT(*), AVG(rating) FROM bot_ratings"
    ).fetchone()

    counts = dict(conn.execute(
        "SELECT rating, COUNT(*) FROM bot_ratings GROUP BY rating"
    ).fetchall())
    conn.close()

    if not total:
        bot.send_message(message.chat.id, "⭐ Hozircha hech kim botni baholamagan.")
        return

    text = (
        "⭐ <b>BOT REYTINGI</b>\n\n"
        f"📊 Jami baholar: <b>{total}</b>\n"
        f"🌟 O‘rtacha reyting: <b>{average:.2f} / 5</b>\n\n"
    )

    for star in range(5, 0, -1):
        text += f"{'⭐' * star} — <b>{counts.get(star, 0)}</b> ta\n"

    bot.send_message(message.chat.id, text, parse_mode="HTML")


def show_rating_users(message):
    if not is_admin(message.from_user.id):
        return

    import html

    conn = sqlite3.connect(DB)
    rows = conn.execute("""
        SELECT r.user_id, u.first_name, u.username,
               r.rating, r.comment, r.updated_at
        FROM bot_ratings r
        LEFT JOIN users u ON u.user_id = r.user_id
        ORDER BY r.updated_at DESC
        LIMIT 50
    """).fetchall()
    conn.close()

    if not rows:
        bot.send_message(message.chat.id, "⭐ Hozircha baho berganlar yo‘q.")
        return

    text = "👥 <b>REYTING BERGANLAR</b>\n\n"

    for user_id, first_name, username, rating, comment, updated_at in rows:
        name = html.escape(first_name or "Noma'lum")
        username_text = f"@{html.escape(username)}" if username else "Username yo‘q"
        comment_text = html.escape(comment or "Izoh qoldirilmagan")
        text += (
            f"👤 <b>{name}</b>\n"
            f"🔗 {username_text}\n"
            f"🆔 <code>{user_id}</code>\n"
            f"⭐ Baho: <b>{rating}/5</b>\n"
            f"💬 {comment_text}\n"
            f"🕒 {html.escape(updated_at or '')}\n\n"
        )

    # Telegram xabar uzunligi chegarasini hisobga olish
    for i in range(0, len(text), 3500):
        bot.send_message(
            message.chat.id, text[i:i + 3500], parse_mode="HTML"
        )


def show_rating_comments(message):
    if not is_admin(message.from_user.id):
        return

    import html

    conn = sqlite3.connect(DB)
    rows = conn.execute("""
        SELECT r.user_id, u.first_name, r.rating, r.comment
        FROM bot_ratings r
        LEFT JOIN users u ON u.user_id = r.user_id
        WHERE r.comment IS NOT NULL AND TRIM(r.comment) != ''
        ORDER BY r.updated_at DESC
        LIMIT 50
    """).fetchall()
    conn.close()

    if not rows:
        bot.send_message(message.chat.id, "💬 Hozircha kommentariyalar yo‘q.")
        return

    text = "💬 <b>FOYDALANUVCHILAR FIKRLARI</b>\n\n"
    for user_id, name, rating, comment in rows:
        text += (
            f"👤 <b>{html.escape(name or 'Noma’lum')}</b>\n"
            f"🆔 <code>{user_id}</code>\n"
            f"⭐ Baho: <b>{rating}/5</b>\n"
            f"💬 {html.escape(comment)}\n\n"
        )

    for i in range(0, len(text), 3500):
        bot.send_message(
            message.chat.id, text[i:i + 3500], parse_mode="HTML"
        )


rating_pending = {}


def save_rating_comment(message, rating):
    uid = message.from_user.id
    if uid not in rating_pending:
        return

    comment = (message.text or "").strip()
    if len(comment) > 1000:
        bot.send_message(
            message.chat.id,
            "Izoh 1000 ta belgidan oshmasin. Qayta yuboring:"
        )
        bot.register_next_step_handler(
            message, save_rating_comment, rating
        )
        return

    rating_pending.pop(uid, None)

    conn = sqlite3.connect(DB)
    conn.execute("""
        INSERT INTO bot_ratings (user_id, rating, comment)
        VALUES (?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            rating = excluded.rating,
            comment = excluded.comment,
            updated_at = CURRENT_TIMESTAMP
    """, (uid, rating, comment))
    conn.commit()
    conn.close()

    bot.send_message(
        message.chat.id,
        f"⭐ Rahmat! Bahoyingiz: {rating}/5\n"
        "💬 Fikringiz ham saqlandi."
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("rating:"))
def rating_callback(call):
    action = call.data.split(":", 1)[1]
    uid = call.from_user.id

    if action == "menu":
        markup = types.InlineKeyboardMarkup(row_width=5)
        markup.add(*[
            types.InlineKeyboardButton(
                f"{i} ⭐", callback_data=f"rating:{i}"
            )
            for i in range(1, 6)
        ])
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            "⭐ <b>AnimeVerseBot'ni baholang!</b>\n\n"
            "Botimizga 1 dan 5 gacha baho bering:",
            reply_markup=markup,
            parse_mode="HTML"
        )
        return

    if action == "skip":
        rating = rating_pending.pop(uid, None)
        if rating is None:
            bot.answer_callback_query(call.id, "Baholash muddati tugagan.")
            return

        bot.clear_step_handler_by_chat_id(call.message.chat.id)

        conn = sqlite3.connect(DB)
        conn.execute("""
            INSERT INTO bot_ratings (user_id, rating, comment)
            VALUES (?, ?, NULL)
            ON CONFLICT(user_id) DO UPDATE SET
                rating = excluded.rating,
                comment = NULL,
                updated_at = CURRENT_TIMESTAMP
        """, (uid, rating))
        conn.commit()
        conn.close()

        bot.answer_callback_query(call.id, "Baho saqlandi!")
        bot.send_message(
            call.message.chat.id,
            f"⭐ Rahmat! Bahoyingiz: {rating}/5\n"
            "Izohsiz saqlandi."
        )
        return

    if not action.isdigit() or int(action) not in range(1, 6):
        bot.answer_callback_query(call.id, "Noto‘g‘ri baho!")
        return

    rating = int(action)
    rating_pending[uid] = rating

    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton(
        "⏭ O‘tkazib yuborish",
        callback_data="rating:skip"
    ))

    bot.answer_callback_query(call.id, "Baho tanlandi!")
    prompt = bot.send_message(
        call.message.chat.id,
        f"⭐ Sizning bahoyingiz: {rating}/5\n\n"
        "💬 Botimiz haqida fikringizni yozing. "
        "Izoh qoldirish ixtiyoriy:",
        reply_markup=markup
    )
    bot.register_next_step_handler(
        prompt, save_rating_comment, rating
    )


def track_user(user):
    conn = sqlite3.connect(DB)
    conn.execute("""
        INSERT INTO users (user_id, username, first_name)
        VALUES (?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            username = excluded.username,
            first_name = excluded.first_name
    """, (user.id, user.username, user.first_name))
    conn.execute(
        "INSERT OR IGNORE INTO daily_users (day, user_id) VALUES (date('now'), ?)",
        (user.id,)
    )
    conn.commit()
    conn.close()



@bot.message_handler(commands=['sendpro'])
def send_pro(message):
    if message.from_user.id != OWNER_ID:
        return

    parts = message.text.split()

    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        bot.reply_to(message, "Foydalanish: /sendpro ID KUN\nMisol: /sendpro 123456789 30")
        return

    uid = int(parts[1])
    days = int(parts[2])

    if days < 1:
        bot.reply_to(message, "❌ Kun kamida 1 bo‘lishi kerak.")
        return

    expires = int(time.time()) + days * 86400

    conn = sqlite3.connect(DB)
    conn.execute("""
        INSERT INTO premium_users (user_id, expires_at)
        VALUES (?, ?)
        ON CONFLICT(user_id) DO UPDATE SET expires_at = excluded.expires_at
    """, (uid, expires))
    conn.commit()
    conn.close()

    bot.reply_to(message, f"👑 {uid} foydalanuvchiga {days} kunlik Premium berildi!")

    try:
        bot.send_message(uid, f"🎉 Sizga {days} kunlik Premium berildi! 👑")
    except Exception:
        pass


@bot.message_handler(commands=['removepro'])
def remove_pro(message):
    if message.from_user.id != OWNER_ID:
        return

    parts = message.text.split()

    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Foydalanish: /removepro ID")
        return

    uid = int(parts[1])

    conn = sqlite3.connect(DB)
    cur = conn.execute(
        "DELETE FROM premium_users WHERE user_id = ?",
        (uid,)
    )
    deleted = cur.rowcount
    conn.commit()
    conn.close()

    bot.reply_to(
        message,
        "✅ Premium bekor qilindi!" if deleted
        else "❌ Bu foydalanuvchida Premium yo‘q."
    )


@bot.message_handler(commands=['prolist'])
def pro_list(message):
    if message.from_user.id != OWNER_ID:
        return

    conn = sqlite3.connect(DB)
    rows = conn.execute("""
        SELECT p.user_id, u.first_name, p.expires_at
        FROM premium_users p
        LEFT JOIN users u ON u.user_id = p.user_id
        WHERE p.expires_at > ?
        ORDER BY p.expires_at ASC
    """, (int(time.time()),)).fetchall()
    conn.close()

    if not rows:
        bot.reply_to(message, "👑 Hozircha Premium foydalanuvchilar yo‘q.")
        return

    result = "👑 PREMIUM FOYDALANUVCHILAR\n\n"

    for uid, name, expires in rows:
        date = time.strftime("%d.%m.%Y %H:%M", time.localtime(expires))
        result += f"⭐ {name or 'Noma’lum'} | {uid}\n⏳ {date}\n\n"

    bot.reply_to(message, result)

init_db()

@bot.message_handler(commands=['start'])
def start(message):
    uid = message.from_user.id
    track_user(message.from_user)

    if is_admin(uid):
        welcome_user(message.chat.id)
        return

    if get_maintenance():
        bot.send_message(
            message.chat.id,
            "🇺🇿 Bot hozirda yangilanmoqda, tez orada ishga tushadi 🛠️\n\n"
            "🇷🇺 Бот в настоящее время обновляется, скоро он снова заработает 🛠️"
        )
        return

    if check_subscription(uid):
        welcome_user(message.chat.id)
    else:
        subscription_menu(message.chat.id)



@bot.message_handler(commands=['panel'])
def admin_panel(message):
    if not is_admin(message.from_user.id):
        return

    markup = types.InlineKeyboardMarkup(row_width=2)

    buttons = [
        ("📊 Statistika", "stats", "primary"),
        ("👥 Foydalanuvchilar", "users", "success"),
        ("📢 Reklama", "broadcast", "primary"),
        ("🎬 Video tahrirlash", "edit", "primary"),
        ("🗑 Video o‘chirish", "delete_video", "danger"),
        ("🏆 Top foydalanuvchilar", "top", "success"),
        ("🛠 Yangilanish rejimi", "maintenance", "primary"),
        ("👮 Adminlarni boshqarish", "admins", "danger"),
        ("📈 Kunlik statistika", "daily", "primary"),
        ("➕ Mavsum qo‘shish", "add_series", "success"),
        ("🗑 Mavsum o‘chirish", "delete_series", "danger"),
        ("👑 Premium berish", "sendpro", "success"),
        ("❌ Premiumni bekor qilish", "removepro", "danger"),
        ("📋 Premium ro‘yxati", "prolist", "primary"),
        ("👑 Premium video joylash", "add_premium", "success"),
        ("📋 Premium videolar", "premium_list", "primary"),
        ("🗑 Premium video o‘chirish", "delete_premium", "danger"),
        ("⭐ Bot reytingi", "rating", "success"),
        ("👥 Reyting berganlar", "rating_users", "primary"),
        ("💬 Kommentariyalar", "rating_comments", "success")
    ]

    for label, action, color in buttons:
        markup.add(
            types.InlineKeyboardButton(
                label,
                callback_data=f"admin:{action}",
                style=color
            )
        )

    bot.send_message(
        message.chat.id,
        "🛠 Admin panel yangilandi."
    )
    bot.send_message(
        message.chat.id,
        "🛠 ADMIN PANEL\n\nKerakli bo‘limni tanlang:",
        reply_markup=markup
    )


@bot.message_handler(func=lambda m: m.text == "👑 Premium video joylash")
def panel_add_premium_video(message):
    if not is_admin(message.from_user.id):
        return

    admin_state[message.from_user.id] = {"step": "premium_video_code"}
    bot.reply_to(message, "👑 Premium video uchun yangi kodni yuboring:")


@bot.message_handler(func=lambda m: m.text == "👑 Premium berish")
def panel_sendpro(message):
    if not is_admin(message.from_user.id):
        return
    bot.reply_to(message, "Foydalanish: /sendpro ID KUN\nMasalan: /sendpro 123456789 30")


@bot.message_handler(func=lambda m: m.text == "❌ Premiumni bekor qilish")
def panel_removepro(message):
    if not is_admin(message.from_user.id):
        return
    bot.reply_to(message, "Foydalanish: /removepro ID")


@bot.message_handler(func=lambda m: m.text == "🗑 Premium video o‘chirish")
def panel_delete_premium_video(message):
    if not is_admin(message.from_user.id):
        return

    admin_state[message.from_user.id] = {"step": "premium_video_delete"}
    bot.reply_to(message, "🗑 O‘chirmoqchi bo‘lgan Premium video kodini yuboring:")


@bot.message_handler(func=lambda m: m.text == "📋 Premium videolar")
def panel_premium_videos(message):
    if not is_admin(message.from_user.id):
        return

    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT code, title FROM premium_videos ORDER BY added_at DESC"
    ).fetchall()
    conn.close()

    if not rows:
        bot.reply_to(message, "📭 Hozircha Premium videolar yo‘q.")
        return

    result = "👑 PREMIUM VIDEOLAR\n\n"
    for code, title in rows:
        result += f"🔢 {code} — 🎬 {title}\n"

    bot.reply_to(message, result)


@bot.message_handler(func=lambda m: m.text == "📋 Premium ro‘yxati")
def panel_prolist(message):
    if not is_admin(message.from_user.id):
        return
    pro_list(message)

@bot.message_handler(func=lambda m: m.text == "📈 Kunlik statistika")
def daily_stats(message):
    if not is_admin(message.from_user.id):
        return

    conn = sqlite3.connect(DB)
    users = conn.execute(
        "SELECT COUNT(*) FROM daily_users WHERE day = date('now')"
    ).fetchone()[0]

    requests = conn.execute(
        "SELECT total FROM daily_requests WHERE day = date('now')"
    ).fetchone()

    total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    total_videos = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
    conn.close()

    bot.send_message(
        message.chat.id,
        "📈 KUNLIK STATISTIKA\n\n"
        f"👥 Bugungi foydalanuvchilar: {users}\n"
        f"🎬 Bugungi kod so‘rovlari: {requests[0] if requests else 0}\n\n"
        f"👤 Jami foydalanuvchilar: {total_users}\n"
        f"📚 Jami videolar: {total_videos}"
    )


@bot.message_handler(func=lambda m: m.text == "📊 Statistika")
def show_stats(message):
    if not is_admin(message.from_user.id):
        return

    conn = sqlite3.connect(DB)
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM users")
    users_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM videos")
    videos_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM admins")
    admins_count = cursor.fetchone()[0]

    conn.close()

    bot.send_message(
        message.chat.id,
        "📊 BOT STATISTIKASI\n\n"
        f"👥 Foydalanuvchilar: {users_count}\n"
        f"🎬 Videolar: {videos_count}\n"
        f"👮 Adminlar: {admins_count + 1}"
    )



@bot.message_handler(func=lambda m: m.text == "👥 Foydalanuvchilar")
def show_users(message):
    if not is_admin(message.from_user.id):
        return

    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT user_id, username, first_name
        FROM users
        ORDER BY joined_at DESC
        LIMIT 50
    """)
    users = cursor.fetchall()
    conn.close()

    if not users:
        bot.send_message(message.chat.id, "Hozircha foydalanuvchilar yo‘q.")
        return

    result = "👥 FOYDALANUVCHILAR (oxirgi 50 ta)\n\n"

    for user_id, username, first_name in users:
        name = first_name or "Ismsiz"
        nick = f"@{username}" if username else "Username yo‘q"
        result += f"👤 {name}\n{nick}\n🆔 {user_id}\n\n"

    for i in range(0, len(result), 3500):
        bot.send_message(message.chat.id, result[i:i+3500])



@bot.message_handler(func=lambda m: m.text == "📢 Reklama")
def start_broadcast(message):
    if message.from_user.id != OWNER_ID:
        return

    admin_state[message.from_user.id] = {"step": "broadcast"}
    bot.send_message(
        message.chat.id,
        "📢 Yubormoqchi bo‘lgan reklama matningizni yuboring.\n"
        "Bekor qilish: /cancel"
    )


@bot.message_handler(commands=['id'])
def get_id(message):
    bot.reply_to(
        message,
        f"🆔 Sizning Telegram ID: {message.from_user.id}"
    )


@bot.message_handler(commands=['add'])
def add_video(message):
    if not is_admin(message.from_user.id):
        return

    admin_state[message.from_user.id] = {
        "step": "code"
    }

    bot.reply_to(
        message,
        "📝 Video uchun kod yuboring.\n"
        "Masalan: 69"
    )



@bot.message_handler(func=lambda m: m.text == "🗑 Mavsum o‘chirish")
def panel_delete_series(message):
    delete_series_start(message)


@bot.message_handler(commands=['deleteseries'])
def delete_series_start(message):
    if not is_admin(message.from_user.id):
        return

    admin_state[message.from_user.id] = {"step": "series_delete_code"}
    bot.reply_to(message, "🗑 O‘chiriladigan mavsum kodini yuboring:")


@bot.message_handler(func=lambda m: m.text == "➕ Mavsum qo‘shish")
def panel_add_series(message):
    add_series(message)


@bot.message_handler(commands=['addseries'])
def add_series(message):
    if not is_admin(message.from_user.id):
        return

    admin_state[message.from_user.id] = {"step": "series_code"}

    bot.reply_to(
        message,
        "🎬 Anime mavsumi uchun kod yuboring.\n"
        "Masalan: A123"
    )


@bot.message_handler(commands=['delete'])
def delete_video(message):
    if not is_admin(message.from_user.id):
        return

    parts = message.text.strip().split(maxsplit=1)

    if len(parts) < 2:
        bot.reply_to(message, "❌ O‘chirish uchun video kodini yozing.\nMisol: /delete 123")
        return

    code = parts[1].strip()

    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM videos WHERE code = ?", (code,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()

    if deleted:
        bot.reply_to(message, f"✅ {code} kodli video o‘chirildi!")
    else:
        bot.reply_to(message, "❌ Bunday kodli video topilmadi.")


@bot.message_handler(commands=['addadmin'])
def add_admin(message):
    if message.from_user.id != OWNER_ID:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Foydalanish: /addadmin 123456789")
        return

    user_id = int(parts[1])

    if user_id == OWNER_ID:
        bot.reply_to(message, "Bu foydalanuvchi bot egasi.")
        return

    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR IGNORE INTO admins (user_id) VALUES (?)",
        (user_id,)
    )
    added = cursor.rowcount
    conn.commit()
    conn.close()

    if added:
        bot.reply_to(message, f"✅ {user_id} admin qilindi!")
    else:
        bot.reply_to(message, "Bu foydalanuvchi allaqachon admin.")


@bot.message_handler(commands=['deladmin'])
def delete_admin(message):
    if message.from_user.id != OWNER_ID:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Foydalanish: /deladmin 123456789")
        return

    user_id = int(parts[1])

    if user_id == OWNER_ID:
        bot.reply_to(message, "Bot egasini o‘chirib bo‘lmaydi.")
        return

    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()

    if deleted:
        bot.reply_to(message, f"✅ {user_id} adminlikdan olindi!")
    else:
        bot.reply_to(message, "Bu foydalanuvchi admin emas.")



@bot.message_handler(commands=['maintenance_on'])
def maintenance_on(message):
    if message.from_user.id != OWNER_ID:
        return
    set_maintenance(True)
    bot.reply_to(message, "🛠️ Yangilanish rejimi yoqildi!")


@bot.message_handler(commands=['maintenance_off'])
def maintenance_off(message):
    if message.from_user.id != OWNER_ID:
        return
    set_maintenance(False)
    bot.reply_to(message, "✅ Yangilanish rejimi o‘chirildi!")


@bot.message_handler(commands=['profile'])
def user_profile(message):
    uid = message.from_user.id
    track_user(message.from_user)

    if not is_admin(uid) and not check_subscription(uid):
        subscription_menu(message.chat.id)
        return

    conn = sqlite3.connect(DB)

    user = conn.execute("""
        SELECT username, first_name, requests, joined_at
        FROM users
        WHERE user_id = ?
    """, (uid,)).fetchone()

    favorites_count = conn.execute(
        "SELECT COUNT(*) FROM favorites WHERE user_id = ?",
        (uid,)
    ).fetchone()[0]

    premium_row = conn.execute(
        "SELECT expires_at FROM premium_users WHERE user_id = ?",
        (uid,)
    ).fetchone()
    is_pro = bool(premium_row and premium_row[0] > int(time.time()))

    conn.close()

    if not user:
        bot.reply_to(message, "Profil ma'lumotlari topilmadi.")
        return

    check = '<tg-emoji emoji-id="5222266029584978767">✅</tg-emoji>'
    crown = '<tg-emoji emoji-id="5222194054523029674">👑</tg-emoji>'
    diamond = '<tg-emoji emoji-id="5222207549310279475">💎</tg-emoji>'

    role = ""
    if is_admin(uid):
        role += f"\n{crown} <b>ADMIN</b> {check}"
    if is_pro:
        role += f"\n{diamond} <b>PRO</b> {check}"

    username = f"@{html.escape(user[0])}" if user[0] else "Yo‘q"
    first_name = html.escape(user[1] or "Noma'lum")
    joined_at = html.escape(user[3] or "Noma'lum")

    bot.send_message(
        message.chat.id,
        "👤 <b>SIZNING PROFILINGIZ</b>\n\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"👤 Ism: {first_name}\n"
        f"🔗 Username: {username}\n"
        f"🎬 Anime so‘rovlari: {user[2]}\n"
        f"❤️ Sevimli animelar: {favorites_count}\n"
        f"📅 Qo‘shilgan sana: {joined_at}"
        f"{role}",
        parse_mode="HTML"
    )


@bot.message_handler(commands=['favorites'])
def show_favorites(message):
    uid = message.from_user.id

    if not is_admin(uid) and not check_subscription(uid):
        subscription_menu(message.chat.id)
        return

    conn = sqlite3.connect(DB)
    rows = conn.execute("""
        SELECT f.code
        FROM favorites f
        JOIN videos v ON v.code = f.code
        WHERE f.user_id = ?
        ORDER BY f.rowid DESC
    """, (uid,)).fetchall()
    conn.close()

    if not rows:
        bot.reply_to(message, "❤️ Sizda hali sevimli animelar yo‘q.")
        return

    markup = types.InlineKeyboardMarkup(row_width=2)
    for row in rows:
        code = row[0]
        markup.row(
            types.InlineKeyboardButton(
                f"🎬 {code}",
                callback_data=f"fav:show:{code}"
            ),
            types.InlineKeyboardButton(
                "🗑",
                callback_data=f"fav:del:{code}"
            )
        )

    bot.send_message(
        message.chat.id,
        "❤️ Sizning sevimli animelaringiz:",
        reply_markup=markup
    )


@bot.message_handler(commands=['cancel'])
def cancel(message):
    admin_state.pop(message.from_user.id, None)
    bot.reply_to(message, "❌ Amal bekor qilindi.")


@bot.message_handler(func=lambda m: m.text == "🗑 Video o‘chirish")
def panel_delete_start(message):
    uid = message.from_user.id
    if not is_admin(uid):
        return
    admin_state[uid] = {"step": "panel_delete"}
    bot.send_message(message.chat.id, "🗑 O‘chiriladigan video kodini yuboring. Bekor qilish: /cancel")


@bot.message_handler(func=lambda m: m.text == "🏆 Top foydalanuvchilar")
def top_users(message):
    if not is_admin(message.from_user.id):
        return
    conn = sqlite3.connect(DB)
    users = conn.execute(
        "SELECT user_id, first_name, requests FROM users ORDER BY requests DESC LIMIT 10"
    ).fetchall()
    conn.close()

    if not users:
        bot.send_message(message.chat.id, "Hozircha foydalanuvchilar yo‘q.")
        return

    result = "🏆 TOP FOYDALANUVCHILAR\n\n"
    for i, (uid, name, count) in enumerate(users, 1):
        result += f"{i}. {name or 'Ismsiz'} | ID: {uid}\nSo‘rovlar: {count}\n\n"
    bot.send_message(message.chat.id, result)


@bot.message_handler(func=lambda m: m.text == "🛠 Yangilanish rejimi")
def panel_maintenance(message):
    if not is_admin(message.from_user.id):
        return
    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton("🟢 Yoqish", callback_data="maint:on"),
        types.InlineKeyboardButton("🔴 O‘chirish", callback_data="maint:off")
    )
    bot.send_message(message.chat.id, "🛠 Yangilanish rejimini tanlang:", reply_markup=markup)


@bot.message_handler(func=lambda m: m.text == "👮 Adminlarni boshqarish")
def panel_admins(message):
    if message.from_user.id != OWNER_ID:
        return
    bot.send_message(
        message.chat.id,
        "👮 ADMIN BOSHQARUVI\n\n"
        "Admin qo‘shish: /addadmin ID\n"
        "Admin o‘chirish: /deladmin ID"
    )


@bot.message_handler(func=lambda m: m.text == "🎬 Video tahrirlash")
def edit_video_start(message):
    uid = message.from_user.id
    if not is_admin(uid):
        return

    admin_state[uid] = {"step": "edit_old_code"}
    bot.reply_to(message, "✏️ Tahrirlanadigan eski video kodini yuboring:")


@bot.callback_query_handler(func=lambda call: call.data.startswith("admin:"))
def admin_panel_callback(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Ruxsat yo‘q!", show_alert=True)
        return

    actions = {
        "stats": show_stats,
        "users": show_users,
        "broadcast": start_broadcast,
        "edit": edit_video_start,
        "delete_video": panel_delete_start,
        "top": top_users,
        "maintenance": panel_maintenance,
        "admins": panel_admins,
        "daily": daily_stats,
        "add_series": panel_add_series,
        "delete_series": panel_delete_series,
        "sendpro": panel_sendpro,
        "removepro": panel_removepro,
        "prolist": panel_prolist,
        "add_premium": panel_add_premium_video,
        "premium_list": panel_premium_videos,
        "delete_premium": panel_delete_premium_video,
        "rating": show_rating_stats,
        "rating_users": show_rating_users,
        "rating_comments": show_rating_comments
    }

    action = call.data.split(":", 1)[1]
    handler = actions.get(action)

    if not handler:
        bot.answer_callback_query(call.id, "Bo‘lim topilmadi!")
        return

    import copy
    message = copy.copy(call.message)
    message.from_user = call.from_user

    bot.answer_callback_query(call.id)
    handler(message)


@bot.message_handler(content_types=['video'])
def receive_video(message):
    uid = message.from_user.id

    if not is_admin(uid):
        return

    state = admin_state.get(uid)
    if not state:
        return

    step = state.get("step")
    file_id = message.video.file_id

    if step in ("premium_video_uz", "premium_video_ru"):
        code = state["code"]
        title = state["title"]

        if step == "premium_video_uz":
            state["uz"] = file_id
            state["step"] = "premium_video_ru"
            bot.reply_to(message, "🇷🇺 Endi RUSCHA Premium videoni yuboring.")
            return

        conn = sqlite3.connect(DB)
        conn.execute(
            """INSERT INTO premium_videos (code, title, uz, ru, added_at)
               VALUES (?, ?, ?, ?, ?)""",
            (code, title, state["uz"], file_id, int(time.time()))
        )
        conn.commit()
        conn.close()

        admin_state.pop(uid, None)
        bot.reply_to(
            message,
            f"👑 Premium video saqlandi!\n\n"
            f"🔢 Kod: {code}\n"
            f"🎬 Nomi: {title}\n"
            "🇺🇿 O‘zbekcha: tayyor\n"
            "🇷🇺 Ruscha: tayyor"
        )
        return

    if step in ("edit_uz", "edit_ru"):
        code = state["old_code"]
        column = "uz" if step == "edit_uz" else "ru"

        conn = sqlite3.connect(DB)
        conn.execute(
            f"UPDATE videos SET {column} = ? WHERE code = ?",
            (file_id, code)
        )
        conn.commit()
        conn.close()

        admin_state.pop(uid, None)
        bot.reply_to(message, f"✅ {code} kodli video yangilandi!")
        return

    if step in ("add_uz", "add_ru"):
        code = state["code"]
        column = "uz" if step == "add_uz" else "ru"

        conn = sqlite3.connect(DB)
        conn.execute(
            "INSERT OR IGNORE INTO videos (code, uz, ru) VALUES (?, NULL, NULL)",
            (code,)
        )
        conn.execute(
            f"UPDATE videos SET {column} = ? WHERE code = ?",
            (file_id, code)
        )
        conn.commit()
        conn.close()

        admin_state.pop(uid, None)
        bot.reply_to(
            message,
            f"✅ {code} kodiga {'O‘zbekcha' if column == 'uz' else 'Ruscha'} video saqlandi!"
        )
        return

    if step == "uz":
        state["uz"] = file_id
        state["step"] = "ru"
        bot.reply_to(message, "🇷🇺 Endi RUSCHA ovozlashtirilgan videoni yuboring.")
        return

    if step == "ru":
        code = state["code"]
        uz_id = state["uz"]

        conn = sqlite3.connect(DB)
        conn.execute(
            "INSERT OR REPLACE INTO videos VALUES (?, ?, ?)",
            (code, uz_id, file_id)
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
        return

    if step in ("series_only_uz", "series_only_ru"):
        code = state["code"]
        episode = state["episode"]

        conn = sqlite3.connect(DB)
        old = conn.execute(
            "SELECT uz, ru FROM episodes WHERE code = ? AND episode = ?",
            (code, episode)
        ).fetchone()

        uz_id = old[0] if old else ""
        ru_id = old[1] if old else ""

        if step == "series_only_uz":
            uz_id = file_id
        else:
            ru_id = file_id

        conn.execute(
            "INSERT OR REPLACE INTO episodes (code, episode, uz, ru) VALUES (?, ?, ?, ?)",
            (code, episode, uz_id, ru_id)
        )
        conn.commit()
        conn.close()

        notify_anime_followers(code, episode)

        if episode < state["count"]:
            state["episode"] += 1
            lang_name = "O‘ZBEKCHA" if step == "series_only_uz" else "RUSCHA"
            bot.reply_to(
                message,
                f"✅ {episode}-qism saqlandi!\n"
                f"🎬 {state['episode']}/{state['count']}-qism uchun {lang_name} videoni yuboring."
            )
        else:
            total = state["count"]
            lang_name = "O‘zbekcha" if step == "series_only_uz" else "Ruscha"
            admin_state.pop(uid, None)
            bot.reply_to(
                message,
                f"🎉 {code} anime mavsumi saqlandi!\n"
                f"📺 Jami qismlar: {total}\n"
                f"🌐 Oxirgi qo‘shilgan til: {lang_name}"
            )
        return


    if step == "series_uz":
        state["uz"] = file_id
        state["step"] = "series_ru"
        bot.reply_to(
            message,
            f"🇷🇺 {state['episode']}/{state['count']}-qism uchun RUSCHA videoni yuboring."
        )
        return

    if step == "series_ru":
        code = state["code"]
        episode = state["episode"]
        uz_id = state["uz"]

        conn = sqlite3.connect(DB)
        conn.execute(
            "INSERT OR REPLACE INTO episodes (code, episode, uz, ru) VALUES (?, ?, ?, ?)",
            (code, episode, uz_id, file_id)
        )
        conn.commit()
        conn.close()

        notify_anime_followers(code, episode)

        if episode < state["count"]:
            state["episode"] += 1
            state["step"] = "series_uz"
            bot.reply_to(
                message,
                f"✅ {episode}-qism saqlandi!\n\n"
                f"🇺🇿 Endi {state['episode']}/{state['count']}-qism uchun O‘ZBEKCHA videoni yuboring."
            )
        else:
            admin_state.pop(uid, None)
            bot.reply_to(
                message,
                f"🎉 {code} anime mavsumi saqlandi!\n"
                f"📺 Jami qismlar: {state['count']}\n"
                "🇺🇿 O‘zbekcha va 🇷🇺 ruscha videolar tayyor."
            )
        return



@bot.message_handler(commands=['help'])
def help_command(message):
    text = (
        '<tg-emoji emoji-id="5375464961822695044">🎬</tg-emoji> ANIMEVERSE BOT\n'
        '<tg-emoji emoji-id="5465300082628763143">💬</tg-emoji> HELP CENTER\n\n'

        '<tg-emoji emoji-id="5449829434334912605">🇺🇿</tg-emoji> O‘ZBEKCHA\n'
        'Anime olamiga xush kelibsiz!\n\n'

        '📌 Buyruqlar:\n'
        '<tg-emoji emoji-id="5445284980978621387">🚀</tg-emoji> /start — Bosh sahifa\n'
        '<tg-emoji emoji-id="5373012449597335010">👤</tg-emoji> /profile — Profil\n'
        '<tg-emoji emoji-id="5435957248314579621">⭐</tg-emoji> /favorites — Sevimlilar\n'
        '<tg-emoji emoji-id="5422683699130933153">🪪</tg-emoji> /id — Telegram ID\n'
        '<tg-emoji emoji-id="5465665476971471368">❌</tg-emoji> /cancel — Bekor qilish\n\n'

        '<tg-emoji emoji-id="5449408995691341691">🇷🇺</tg-emoji> РУССКИЙ\n'
        'Добро пожаловать в мир аниме!\n\n'

        '📌 Команды:\n'
        '<tg-emoji emoji-id="5445284980978621387">🚀</tg-emoji> /start — Главная\n'
        '<tg-emoji emoji-id="5373012449597335010">👤</tg-emoji> /profile — Профиль\n'
        '<tg-emoji emoji-id="5435957248314579621">⭐</tg-emoji> /favorites — Избранное\n'
        '<tg-emoji emoji-id="5422683699130933153">🪪</tg-emoji> /id — Telegram ID\n'
        '<tg-emoji emoji-id="5465665476971471368">❌</tg-emoji> /cancel — Отмена\n\n'

        '<tg-emoji emoji-id="5472164874886846699">✨</tg-emoji> AnimeVerse — Your Anime World.'
    )
    bot.reply_to(message, text, parse_mode="HTML")


@bot.message_handler(content_types=['text'])
def text_handler(message):
    uid = message.from_user.id
    text = message.text.strip()

    if not is_admin(uid) and not check_subscription(uid):
        subscription_menu(message.chat.id)
        return

    if text.startswith('/'):
        return

    state = admin_state.get(uid)

    if uid == OWNER_ID and state and state.get("step") == "broadcast":
        conn = sqlite3.connect(DB)
        users = conn.execute("SELECT user_id FROM users").fetchall()
        conn.close()

        admin_state.pop(uid, None)
        sent = 0
        failed = 0

        for row in users:
            try:
                bot.send_message(row[0], text)
                sent += 1
            except Exception:
                failed += 1

        bot.reply_to(
            message,
            f"📢 Reklama yakunlandi!\n\n"
            f"✅ Yuborildi: {sent}\n"
            f"❌ Yuborilmadi: {failed}"
        )
        return


    if is_admin(uid) and state and state.get("step") == "premium_video_code":
        if not text or len(text) > 30:
            bot.reply_to(message, "❌ Kod 1-30 belgidan iborat bo‘lsin.")
            return

        conn = sqlite3.connect(DB)
        exists = conn.execute(
            "SELECT 1 FROM premium_videos WHERE code = ?", (text,)
        ).fetchone()
        conn.close()

        if exists:
            bot.reply_to(message, "❌ Bu Premium video kodi band. Boshqa kod kiriting.")
            return

        state["code"] = text
        state["step"] = "premium_video_title"
        bot.reply_to(message, "📝 Endi Premium video nomini yuboring:")
        return

    if is_admin(uid) and state and state.get("step") == "premium_video_title":
        if not text or len(text) > 100:
            bot.reply_to(message, "❌ Nom 1-100 belgidan iborat bo‘lsin.")
            return

        state["title"] = text
        state["step"] = "premium_video_uz"
        bot.reply_to(message, "🇺🇿 Endi O‘zbekcha Premium videoni yuboring:")
        return

    if is_admin(uid) and state and state.get("step") == "premium_video_delete":
        conn = sqlite3.connect(DB)
        cur = conn.execute(
            "DELETE FROM premium_videos WHERE code = ?", (text,)
        )
        deleted = cur.rowcount
        conn.commit()
        conn.close()

        admin_state.pop(uid, None)
        bot.reply_to(
            message,
            "✅ Premium video o‘chirildi!" if deleted
            else "❌ Bunday Premium video topilmadi."
        )
        return

    if is_admin(uid) and state and state.get("step") == "series_delete_code":
        conn = sqlite3.connect(DB)
        cur = conn.execute("DELETE FROM episodes WHERE code = ?", (text,))
        deleted = cur.rowcount
        conn.execute("DELETE FROM favorites WHERE code = ?", (text,))
        conn.commit()
        conn.close()

        admin_state.pop(uid, None)

        if deleted:
            bot.reply_to(message, f"✅ {text} mavsumi o‘chirildi!\n🗑 O‘chirilgan qismlar: {deleted}")
        else:
            bot.reply_to(message, "❌ Bunday mavsum topilmadi.")
        return

    if is_admin(uid) and state and state.get("step") == "series_code":
        if not text or len(text) > 30:
            bot.reply_to(message, "❌ Kod 1-30 belgidan iborat bo‘lsin.")
            return

        state["code"] = text
        state["step"] = "series_count"
        bot.reply_to(message, "🔢 Anime nechta qismdan iborat? Masalan: 13 yoki 16")
        return

    if is_admin(uid) and state and state.get("step") == "series_count":
        if not text.isdigit() or not 1 <= int(text) <= 100:
            bot.reply_to(message, "❌ Qismlar sonini 1 dan 100 gacha kiriting.")
            return

        state["count"] = int(text)
        state["episode"] = 1
        state["step"] = "series_language"

        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton(
                "🇺🇿 O‘zbekcha",
                callback_data="serieslang:uz",
                style="success"
            ),
            types.InlineKeyboardButton(
                "🇷🇺 Ruscha",
                callback_data="serieslang:ru",
                style="primary"
            )
        )
        bot.reply_to(message, "Mavsum qaysi tilda bo‘ladi?", reply_markup=markup)
        return

    if is_admin(uid) and state and state.get("step") == "panel_delete":
        conn = sqlite3.connect(DB)
        cur = conn.execute("DELETE FROM videos WHERE code = ?", (text,))
        conn.commit()
        deleted = cur.rowcount
        conn.close()
        admin_state.pop(uid, None)
        bot.reply_to(message, "✅ Video o‘chirildi!" if deleted else "❌ Bunday kod topilmadi.")
        return

    if is_admin(uid) and state and state.get("step") == "edit_old_code":
        conn = sqlite3.connect(DB)
        result = conn.execute(
            "SELECT uz, ru FROM videos WHERE code = ?", (text,)
        ).fetchone()
        conn.close()

        if not result:
            bot.reply_to(message, "❌ Bunday kodli video topilmadi.")
            return

        state["old_code"] = text
        state["step"] = "edit_language"
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        markup.add("🇺🇿 O‘zbekcha", "🇷🇺 Русский")
        bot.reply_to(message, "Qaysi til videosini almashtirasiz?", reply_markup=markup)
        return

    if is_admin(uid) and state and state.get("step") == "edit_language":
        if text == "🇺🇿 O‘zbekcha":
            state["step"] = "edit_uz"
        elif text == "🇷🇺 Русский":
            state["step"] = "edit_ru"
        else:
            bot.reply_to(message, "Tugmalardan birini tanlang.")
            return

        bot.reply_to(message, "🎬 Endi yangi videoni yuboring.")
        return

    if is_admin(uid) and state and state.get("step") == "code":
        if not text or len(text) > 30:
            bot.reply_to(message, "❌ Kod 1-30 belgidan iborat bo‘lsin.")
            return

        state["code"] = text
        state["step"] = "language"

        markup = types.InlineKeyboardMarkup()
        markup.add(
            types.InlineKeyboardButton("🇺🇿 O‘zbekcha", callback_data="addlang:uz"),
            types.InlineKeyboardButton("🇷🇺 Ruscha", callback_data="addlang:ru")
        )
        bot.reply_to(message, "Qaysi til videosini qo‘shmoqchisiz?", reply_markup=markup)
        return

    conn = sqlite3.connect(DB)
    premium_video = conn.execute(
        "SELECT title, uz, ru FROM premium_videos WHERE code = ?",
        (text,)
    ).fetchone()
    conn.close()

    if premium_video:
        title, uz, ru = premium_video

        conn = sqlite3.connect(DB)
        expiry = conn.execute(
            "SELECT expires_at FROM premium_users WHERE user_id = ?",
            (uid,)
        ).fetchone()
        conn.close()

        active_premium = expiry and expiry[0] > int(time.time())

        if not is_admin(uid) and not active_premium:
            bot.reply_to(
                message,
                "🔒 Bu video faqat faol Premium foydalanuvchilar uchun!\n"
                "👑 Premium sotib olib, qayta urinib ko‘ring."
            )
            return

        markup = types.InlineKeyboardMarkup(row_width=2)

        if uz:
            markup.add(types.InlineKeyboardButton(
                "🇺🇿 O‘zbekcha", callback_data=f"pmlang:uz:{text}"
            ))
        if ru:
            markup.add(types.InlineKeyboardButton(
                "🇷🇺 Русский", callback_data=f"pmlang:ru:{text}"
            ))

        bot.send_message(
            message.chat.id,
            f"👑 Premium anime topildi!\n\n🎬 {title}\n\nTilni tanlang:",
            reply_markup=markup
        )
        return

    conn = sqlite3.connect(DB)
    conn.execute(
        "UPDATE users SET requests = requests + 1 WHERE user_id = ?",
        (uid,)
    )
    conn.execute("""
        INSERT INTO daily_requests (day, total)
        VALUES (date('now'), 1)
        ON CONFLICT(day) DO UPDATE SET total = total + 1
    """)
    result = conn.execute(
        "SELECT uz, ru FROM videos WHERE code = ?",
        (text,)
    ).fetchone()

    series = conn.execute(
        "SELECT COUNT(*) FROM episodes WHERE code = ?",
        (text,)
    ).fetchone()[0]

    conn.close()

    if not result and not series:
        msg_text = (
            "❌ Bunday kod topilmadi. Muammo bo‘lsa, @thgreo ga yozing.\n\n"
            "🇷🇺 Код не найден. Если возникла проблема, напишите @thgreo."
        )
        entities = [
            types.MessageEntity(
                type="custom_emoji",
                offset=0,
                length=1,
                custom_emoji_id="5465665476971471368"
            )
        ]
        bot.send_message(
            message.chat.id,
            msg_text,
            entities=entities,
            reply_to_message_id=message.message_id
        )
        return

    markup = types.InlineKeyboardMarkup(row_width=2)

    if result:
        uz_exists, ru_exists = result
        if uz_exists:
            markup.add(types.InlineKeyboardButton(
                "🇺🇿 O‘zbekcha", callback_data=f"lang:uz:{text}", style="success"
            ))
        if ru_exists:
            markup.add(types.InlineKeyboardButton(
                "🇷🇺 Русский", callback_data=f"lang:ru:{text}", style="primary"
            ))
    else:
        conn = sqlite3.connect(DB)
        langs = conn.execute(
            "SELECT uz, ru FROM episodes WHERE code = ? LIMIT 1",
            (text,)
        ).fetchone()
        conn.close()
        if langs and langs[0]:
            markup.add(types.InlineKeyboardButton(
                "🇺🇿 O‘zbekcha", callback_data=f"lang:uz:{text}"
            ))
        if langs and langs[1]:
            markup.add(types.InlineKeyboardButton(
                "🇷🇺 Русский", callback_data=f"lang:ru:{text}"
            ))
    markup.add(
        types.InlineKeyboardButton(
            "Sevimlilarga qo‘shish",
            callback_data=f"fav:add:{text}",
            icon_custom_emoji_id="5337080053119336309",
            style="danger"
        )
    )
    conn = sqlite3.connect(DB)
    following = conn.execute(
        "SELECT 1 FROM anime_follows WHERE user_id = ? AND code = ?",
        (uid, text)
    ).fetchone()
    conn.close()

    if following:
        markup.add(types.InlineKeyboardButton(
            "🔕 Kuzatishni bekor qilish",
            callback_data=f"follow:del:{text}",
            style="danger"
        ))
    else:
        markup.add(types.InlineKeyboardButton(
            "Kuzatish",
            callback_data=f"follow:add:{text}",
            icon_custom_emoji_id="5472405023688237378",
            style="success"
        ))

    msg_text = (
        "🎬 Anime topildi!\n\n"
        "🇺🇿 Kerakli ovozlashtirish tilini tanlang:\n"
        "🇷🇺 Выберите нужный язык озвучки:"
    )

    entities = []

    offset = len(msg_text[:msg_text.index("🎬")].encode("utf-16-le")) // 2
    length = len("🎬".encode("utf-16-le")) // 2
    entities.append(types.MessageEntity(
        type="custom_emoji",
        offset=offset,
        length=length,
        custom_emoji_id="5375464961822695044"
    ))

    for flag, emoji_id in [
        ("🇺🇿", "5294243788770794963"),
        ("🇷🇺", "5296288442311788486")
    ]:
        offset = len(msg_text[:msg_text.index(flag)].encode("utf-16-le")) // 2
        length = len(flag.encode("utf-16-le")) // 2
        entities.append(types.MessageEntity(
            type="custom_emoji",
            offset=offset,
            length=length,
            custom_emoji_id=emoji_id
        ))

    bot.send_message(
        message.chat.id,
        msg_text,
        entities=entities,
        reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data in ("maint:on", "maint:off"))
def maintenance_callback(call):
    if not is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Ruxsat yo‘q!")
        return

    enabled = call.data == "maint:on"
    set_maintenance(enabled)

    status = "YOQILDI 🟢" if enabled else "O‘CHIRILDI 🔴"
    bot.answer_callback_query(call.id, "Bajarildi!")
    bot.send_message(call.message.chat.id, f"🛠 Yangilanish rejimi {status}")


@bot.callback_query_handler(func=lambda call: call.data.startswith("fav:add:"))
def add_favorite(call):
    if not is_admin(call.from_user.id) and not check_subscription(call.from_user.id):
        bot.answer_callback_query(call.id, "Avval kanallarga obuna bo‘ling!", show_alert=True)
        subscription_menu(call.message.chat.id)
        return

    code = call.data.split(":", 2)[2]
    conn = sqlite3.connect(DB)
    exists = conn.execute(
        "SELECT 1 FROM videos WHERE code = ?", (code,)
    ).fetchone()

    if not exists:
        conn.close()
        bot.answer_callback_query(call.id, "Video topilmadi!", show_alert=True)
        return

    conn.execute(
        "INSERT OR IGNORE INTO favorites (user_id, code) VALUES (?, ?)",
        (call.from_user.id, code)
    )
    conn.commit()
    conn.close()

    bot.answer_callback_query(call.id, "❤️ Sevimlilaringizga saqlandi!")


@bot.callback_query_handler(func=lambda call: call.data.startswith("follow:add:"))
def add_anime_follow(call):
    uid = call.from_user.id

    if not is_admin(uid) and not check_subscription(uid):
        bot.answer_callback_query(
            call.id, "Avval kanallarga obuna bo‘ling!", show_alert=True
        )
        subscription_menu(call.message.chat.id)
        return

    code = call.data.split(":", 2)[2]

    conn = sqlite3.connect(DB)
    exists = conn.execute(
        "SELECT 1 FROM videos WHERE code = ? UNION SELECT 1 FROM episodes WHERE code = ?",
        (code, code)
    ).fetchone()

    if not exists:
        conn.close()
        bot.answer_callback_query(call.id, "Anime topilmadi!", show_alert=True)
        return

    cursor = conn.execute(
        "INSERT OR IGNORE INTO anime_follows (user_id, code) VALUES (?, ?)",
        (uid, code)
    )
    conn.commit()
    added = cursor.rowcount
    conn.close()

    if added:
        bot.answer_callback_query(call.id, "🔔 Anime kuzatuvga qo‘shildi!")
    else:
        bot.answer_callback_query(call.id, "🔔 Siz bu animeni allaqachon kuzatyapsiz!")


@bot.callback_query_handler(func=lambda call: call.data.startswith("fav:del:"))
def delete_favorite(call):
    uid = call.from_user.id
    code = call.data.split(":", 2)[2]

    conn = sqlite3.connect(DB)
    cursor = conn.execute(
        "DELETE FROM favorites WHERE user_id = ? AND code = ?",
        (uid, code)
    )
    deleted = cursor.rowcount
    conn.commit()
    conn.close()

    if deleted:
        bot.answer_callback_query(call.id, "❤️ Sevimlilardan o‘chirildi!")
        bot.send_message(call.message.chat.id, f"🗑 {code} sevimlilardan o‘chirildi.")
    else:
        bot.answer_callback_query(call.id, "Bu anime sevimlilarda yo‘q!", show_alert=True)


@bot.callback_query_handler(func=lambda call: call.data.startswith("fav:show:"))
def show_favorite_video(call):
    uid = call.from_user.id

    if not is_admin(uid) and not check_subscription(uid):
        bot.answer_callback_query(call.id, "Avval kanallarga obuna bo‘ling!", show_alert=True)
        subscription_menu(call.message.chat.id)
        return

    code = call.data.split(":", 2)[2]

    conn = sqlite3.connect(DB)
    exists = conn.execute(
        "SELECT 1 FROM favorites WHERE user_id = ? AND code = ?",
        (uid, code)
    ).fetchone()
    videos = conn.execute(
        "SELECT uz, ru FROM videos WHERE code = ?", (code,)
    ).fetchone()
    episode = conn.execute(
        "SELECT uz, ru FROM episodes WHERE code = ? ORDER BY episode LIMIT 1",
        (code,)
    ).fetchone()
    conn.close()

    if not exists:
        bot.answer_callback_query(call.id, "Sevimlilarda topilmadi!", show_alert=True)
        return

    markup = types.InlineKeyboardMarkup(row_width=2)
    langs = videos or episode
    if langs and langs[0]:
        markup.add(types.InlineKeyboardButton(
            "O‘zbekcha", callback_data=f"lang:uz:{code}", style="success" 
        ))
    if langs and langs[1]:
        markup.add(types.InlineKeyboardButton(
            "Русский", callback_data=f"lang:ru:{code}", style="primary" 
        ))

    bot.answer_callback_query(call.id)
    bot.send_message(
        call.message.chat.id,
        f"🎬 {code}\nTilni tanlang:",
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("serieslang:"))
def series_language_callback(call):
    uid = call.from_user.id

    if not is_admin(uid):
        bot.answer_callback_query(call.id, "❌ Ruxsat yo‘q!", show_alert=True)
        return

    state = admin_state.get(uid)
    if not state or state.get("step") != "series_language":
        bot.answer_callback_query(call.id, "❌ Amal muddati tugagan!", show_alert=True)
        return

    lang = call.data.split(":", 1)[1]
    if lang not in ("uz", "ru"):
        bot.answer_callback_query(call.id, "❌ Noto‘g‘ri til!")
        return

    state["step"] = "series_only_uz" if lang == "uz" else "series_only_ru"
    bot.answer_callback_query(call.id, "Til tanlandi!")
    lang_name = "O‘ZBEKCHA" if lang == "uz" else "RUSCHA"
    bot.send_message(
        call.message.chat.id,
        f"🎬 {state['code']} — 1/{state['count']}-qism uchun {lang_name} videoni yuboring."
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("addlang:"))
def add_language_callback(call):
    uid = call.from_user.id

    if not is_admin(uid):
        bot.answer_callback_query(call.id, "❌ Ruxsat yo‘q!", show_alert=True)
        return

    state = admin_state.get(uid)
    if not state or state.get("step") != "language":
        bot.answer_callback_query(call.id, "❌ Amal muddati tugagan!", show_alert=True)
        return

    lang = call.data.split(":", 1)[1]
    if lang not in ("uz", "ru"):
        return

    state["step"] = "add_uz" if lang == "uz" else "add_ru"
    bot.answer_callback_query(call.id, "Til tanlandi!")
    bot.send_message(
        call.message.chat.id,
        "🇺🇿 O‘zbekcha videoni yuboring." if lang == "uz"
        else "🇷🇺 Ruscha videoni yuboring."
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("pmlang:"))
def send_premium_video(call):
    try:
        uid = call.from_user.id

        if not is_admin(uid):
            if not check_subscription(uid):
                bot.answer_callback_query(
                    call.id,
                    "❌ Avval kanallarga obuna bo‘ling!",
                    show_alert=True
                )
                subscription_menu(call.message.chat.id)
                return

            conn = sqlite3.connect(DB)
            expiry = conn.execute(
                "SELECT expires_at FROM premium_users WHERE user_id = ?",
                (uid,)
            ).fetchone()
            conn.close()

            if not expiry or expiry[0] <= int(time.time()):
                bot.answer_callback_query(
                    call.id,
                    "🔒 Premium muddati tugagan yoki faol emas!",
                    show_alert=True
                )
                return

        _, lang, code = call.data.split(":", 2)

        if lang not in ("uz", "ru"):
            bot.answer_callback_query(call.id, "Noto‘g‘ri til!")
            return

        conn = sqlite3.connect(DB)
        row = conn.execute(
            "SELECT title, uz, ru FROM premium_videos WHERE code = ?",
            (code,)
        ).fetchone()
        conn.close()

        if not row:
            bot.answer_callback_query(call.id, "Video topilmadi!", show_alert=True)
            return

        title, uz, ru = row
        file_id = uz if lang == "uz" else ru

        if not file_id:
            bot.answer_callback_query(call.id, "Bu tilda video mavjud emas!")
            return

        bot.answer_callback_query(call.id, "👑 Premium video yuborilmoqda...")
        caption = f"👑 {title}\n" + (
            "🇺🇿 O‘zbekcha ovozlashtirish"
            if lang == "uz" else "🇷🇺 Русская озвучка"
        )
        bot.send_video(call.message.chat.id, file_id, caption=caption, parse_mode="HTML")

    except Exception as e:
        print("Premium video xatolik:", e)
        bot.answer_callback_query(
            call.id,
            "❌ Videoni yuborishda xatolik!"
        )


@bot.callback_query_handler(func=lambda call: call.data.startswith("follow:del:"))
def remove_anime_follow(call):
    code = call.data.split(":", 2)[2]

    conn = sqlite3.connect(DB)
    cursor = conn.execute(
        "DELETE FROM anime_follows WHERE user_id = ? AND code = ?",
        (call.from_user.id, code)
    )
    conn.commit()
    conn.close()

    if cursor.rowcount:
        bot.answer_callback_query(call.id, "🔕 Anime kuzatuvdan chiqarildi!")
        markup = types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton(
                "Animeni ko‘rish",
                callback_data=f"watch:{code}",
                icon_custom_emoji_id="5375464961822695044",
                style="success"
            )
        )
        bot.edit_message_reply_markup(
            call.message.chat.id,
            call.message.message_id,
            reply_markup=markup
        )
    else:
        bot.answer_callback_query(
            call.id, "Bu anime kuzatuvingizda yo‘q!", show_alert=True
        )


@bot.callback_query_handler(func=lambda call: call.data.startswith("watch:"))
def watch_anime_callback(call):
    uid = call.from_user.id

    if not is_admin(uid) and not check_subscription(uid):
        bot.answer_callback_query(call.id, "Avval kanallarga obuna bo‘ling!", show_alert=True)
        subscription_menu(call.message.chat.id)
        return

    code = call.data.split(":", 1)[1]

    conn = sqlite3.connect(DB)
    video = conn.execute(
        "SELECT uz, ru FROM videos WHERE code = ?", (code,)
    ).fetchone()
    episode = conn.execute(
        "SELECT uz, ru FROM episodes WHERE code = ? LIMIT 1", (code,)
    ).fetchone()
    conn.close()

    langs = video or episode

    if not langs:
        bot.answer_callback_query(call.id, "Anime topilmadi!", show_alert=True)
        return

    markup = types.InlineKeyboardMarkup(row_width=2)

    if langs[0]:
        markup.add(types.InlineKeyboardButton(
            "🇺🇿 O‘zbekcha", callback_data=f"lang:uz:{code}", style="success"
        ))
    if langs[1]:
        markup.add(types.InlineKeyboardButton(
            "🇷🇺 Русский", callback_data=f"lang:ru:{code}", style="primary"
        ))

    bot.answer_callback_query(call.id)
    msg_text = f"🎬 Anime topildi! Kod: {code}\n\nTilni tanlang:"
    entities = [types.MessageEntity(
        type="custom_emoji",
        offset=0,
        length=2,
        custom_emoji_id="5375464961822695044"
    )]
    bot.send_message(
        call.message.chat.id,
        msg_text,
        entities=entities,
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("lang:"))
def send_video(call):
    try:
        if not is_admin(call.from_user.id):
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

        episodes = conn.execute(
            "SELECT uz, ru FROM episodes WHERE code = ? ORDER BY episode",
            (code,)
        ).fetchall()
        conn.close()

        bot.answer_callback_query(call.id, "Video yuborilmoqda...")

        if episodes:
            media = []

            for row in episodes:
                file_id = row[0] if lang == "uz" else row[1]
                if file_id and file_id.strip():
                    media.append(types.InputMediaVideo(file_id))

            if media:
                for i in range(0, len(media), 10):
                    bot.send_media_group(
                        call.message.chat.id,
                        media[i:i + 10]
                    )
                return

        if result:
            file_id = result[0] if lang == "uz" else result[1]
            caption = (
                '<tg-emoji emoji-id="5294243788770794963">🇺🇿</tg-emoji> O‘zbekcha ovozlashtirish'
                if lang == "uz"
                else '<tg-emoji emoji-id="5296288442311788486">🇷🇺</tg-emoji> Русская озвучка'
            )
            bot.send_video(
                call.message.chat.id,
                file_id,
                caption=caption, parse_mode="HTML"
            )
            return

        bot.send_message(call.message.chat.id, "❌ Video topilmadi!")

    except Exception as e:
        print("Xatolik:", e)
        bot.answer_callback_query(
            call.id,
            "❌ Videoni yuborishda xatolik!"
        )





# ANIMEVERSE RENDER SERVER
app = Flask(__name__)
_bot_thread = None
_bot_lock = threading.Lock()

@app.route("/")
def health():
    return "ANIMEVERSE BOT IS ONLINE", 200

@app.route("/health")
def health_check():
    return jsonify({"status": "ok", "bot": "AnimeVerseBot"}), 200

def run_bot():
    print("ANIMEVERSE BOT ISHGA TUSHDI!")
    while True:
        try:
            bot.infinity_polling(
                skip_pending=True,
                timeout=30,
                long_polling_timeout=30
            )
        except Exception as e:
            print("Telegram aloqa xatosi:", e)
            time.sleep(5)

def start_bot_once():
    global _bot_thread
    with _bot_lock:
        if _bot_thread is None or not _bot_thread.is_alive():
            _bot_thread = threading.Thread(
                target=run_bot,
                name="animeverse-telegram",
                daemon=True
            )
            _bot_thread.start()

start_bot_once()

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "5000"))
    )
