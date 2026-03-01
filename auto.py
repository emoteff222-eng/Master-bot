import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
import requests
import time
import threading
import sqlite3
from datetime import datetime, timedelta
import pytz
import json
import os

# ================= STYLISH FONT FUNCTION =================
def stylish(text):
    font = {
        "A":"𝐀","B":"𝐁","C":"𝐂","D":"𝐃","E":"𝐄","F":"𝐅","G":"𝐆","H":"𝐇","I":"𝐈","J":"𝐉","K":"𝐊","L":"𝐋","M":"𝐌",
        "N":"𝐍","O":"𝐎","P":"𝐏","Q":"𝐐","R":"𝐑","S":"𝐒","T":"𝐓","U":"𝐔","V":"𝐕","W":"𝐖","X":"𝐗","Y":"𝐘","Z":"𝐙",
        "a":"ᴀ","b":"ʙ","c":"ᴄ","d":"ᴅ","e":"ᴇ","f":"ғ","g":"ɢ","h":"ʜ","i":"ɪ","j":"ᴊ","k":"ᴋ","l":"ʟ","m":"ᴍ",
        "n":"ɴ","o":"ᴏ","p":"ᴘ","q":"ǫ","r":"ʀ","s":"s","t":"ᴛ","u":"ᴜ","v":"ᴠ","w":"ᴡ","x":"x","y":"ʏ","z":"ᴢ"
    }
    return "".join(font.get(c, c) for c in text)

# ================= CONFIG =================
BOT_TOKEN = "8102224692:AAGpXC6LQIhj1OAe65-RC5NdfpatjXlcW5I"
OWNER_ID = 6506909666
AUTOLIKE_GROUP_ID = -1003737280209  # 🔁 Replace with your group ID where autolike results should appear

API_URL = "https://apibyme.onrender.com/like?uid={uid}&server_name=ind"
IST = pytz.timezone("Asia/Kolkata")
ITEMS_PER_PAGE = 5
# ===========================================

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
last_run_date = None

# Global variable for paginated daily summary
_last_daily_summary = None  # will hold dict with items, total, success, failed

# ================= DATABASE =================
db = sqlite3.connect("autolikes.db", check_same_thread=False)
cursor = db.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS autolikes (
    uid TEXT PRIMARY KEY,
    chat_id INTEGER,
    start_date TEXT,
    expire_date TEXT,
    telegram_id INTEGER,
    user_name TEXT
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS daily_usage (
    uid TEXT,
    date TEXT,
    used INTEGER DEFAULT 0,
    PRIMARY KEY (uid, date)
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
)
""")

# Table for expiry reminders
cursor.execute("""
CREATE TABLE IF NOT EXISTS expiry_reminders (
    uid TEXT PRIMARY KEY,
    last_reminder_date TEXT
)
""")

# Add missing columns if not exist
try:
    cursor.execute("ALTER TABLE autolikes ADD COLUMN telegram_id INTEGER")
except sqlite3.OperationalError:
    pass
try:
    cursor.execute("ALTER TABLE autolikes ADD COLUMN user_name TEXT")
except sqlite3.OperationalError:
    pass

# Set default slot limit if not present
cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('slot_limit', '30')")
db.commit()

# ================= UTILS =================
def get_slot_limit():
    cursor.execute("SELECT value FROM settings WHERE key='slot_limit'")
    return int(cursor.fetchone()[0])

def set_slot_limit(new_limit):
    cursor.execute("UPDATE settings SET value=? WHERE key='slot_limit'", (str(new_limit),))
    db.commit()

def is_owner(uid):
    return uid == OWNER_ID

def owner_only(message):
    if not is_owner(message.from_user.id):
        send_quote(message.chat.id, stylish("❌ Only the owner can use this command."), reply_to_message_id=message.message_id)
        return False
    return True

def header(title):
    return f"<b>{stylish(title)}</b>\n"

def get_setting(key):
    cursor.execute("SELECT value FROM settings WHERE key=?", (key,))
    row = cursor.fetchone()
    return row[0] if row else None

def set_setting(key, value):
    cursor.execute("REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    db.commit()

def get_video_file_id():
    return get_setting("video_file_id")

def send_quote(chat_id, text, reply_to_message_id=None):
    return bot.send_message(
        chat_id,
        f"<blockquote>{text}</blockquote>",
        reply_to_message_id=reply_to_message_id,
        parse_mode='HTML'
    )

def send_video_with_caption(chat_id, caption, reply_to_message_id=None):
    video_id = get_video_file_id()
    if video_id:
        return bot.send_video(
            chat_id,
            video_id,
            caption=f"<blockquote>{caption}</blockquote>",
            reply_to_message_id=reply_to_message_id,
            parse_mode='HTML'
        )
    else:
        return send_quote(chat_id, caption, reply_to_message_id)

def delete_message(chat_id, message_id):
    try:
        bot.delete_message(chat_id, message_id)
    except:
        pass

def get_today_stats():
    today = datetime.now(IST).strftime('%Y-%m-%d')
    cursor.execute("SELECT COUNT(DISTINCT uid) FROM daily_usage WHERE date=? AND used>0", (today,))
    used_uids = cursor.fetchone()[0] or 0
    cursor.execute("SELECT SUM(used) FROM daily_usage WHERE date=?", (today,))
    total_likes = cursor.fetchone()[0] or 0
    return used_uids, total_likes

def add_daily_usage(uid, likes):
    if likes <= 0:
        return
    today = datetime.now(IST).strftime('%Y-%m-%d')
    cursor.execute("""
        INSERT INTO daily_usage (uid, date, used)
        VALUES (?, ?, ?)
        ON CONFLICT(uid, date) DO UPDATE SET used = used + ?
    """, (uid, today, likes, likes))
    db.commit()

def get_active_users():
    cursor.execute("SELECT uid, chat_id, expire_date, telegram_id, user_name FROM autolikes")
    return cursor.fetchall()

def get_all_chat_ids():
    cursor.execute("SELECT DISTINCT chat_id FROM autolikes")
    return {row[0] for row in cursor.fetchall()}

def get_all_uids_with_details():
    cursor.execute("SELECT uid, expire_date, user_name, telegram_id FROM autolikes")
    return cursor.fetchall()

def get_total_uids_count():
    cursor.execute("SELECT COUNT(*) FROM autolikes")
    return cursor.fetchone()[0] or 0

def get_expired_uids():
    now = datetime.now(IST).isoformat()
    cursor.execute("SELECT uid, expire_date, user_name, telegram_id, start_date FROM autolikes WHERE expire_date < ?", (now,))
    return cursor.fetchall()

def get_uid_info(uid):
    cursor.execute("SELECT uid, chat_id, start_date, expire_date, telegram_id, user_name FROM autolikes WHERE uid=?", (uid,))
    return cursor.fetchone()

# ================= SAFE API =================
def call_api(uid):
    url = API_URL.format(uid=uid)
    print(f"[API CALL] {url}")  # Debug: see the URL being called
    try:
        r = requests.get(url, timeout=40)
        try:
            data = r.json()
        except json.JSONDecodeError:
            snippet = r.text[:200] if r.text else "EMPTY RESPONSE"
            return None, f"INVALID JSON: {snippet}"

        if "LikesbeforeCommand" not in data:
            err = data.get("message") or data.get("error") or str(data)
            return None, f"API ERROR: {err}"

        return data, None

    except requests.exceptions.Timeout:
        return None, "API TIMEOUT"
    except requests.exceptions.ConnectionError:
        return None, "CONNECTION ERROR"
    except Exception as e:
        return None, f"UNKNOWN ERROR: {e}"

# ================= NOTIFICATION FUNCTIONS =================
def send_add_notification(uid, days, user_id, user_name, expire_str, added_time):
    try:
        text = (
            f"{stylish('🎉 CONGRATULATIONS')}\n"
            f"{stylish('✅ AUTOLIKE ENTRY ADDED')}\n\n"
            f"🆔 ᴜɪᴅ: {uid}\n"
            f"👤 ᴜsᴇʀ: {user_name}\n"
            f"📱 ᴛᴇʟᴇɢʀᴀᴍ ɪᴅ: {user_id}\n"
            f"🔗 ʀᴇɢɪᴏɴ: ɪɴᴅ\n"
            f"📅 ᴅᴀʏs: {days}\n"
            f"📆 ᴇxᴘɪʀᴇs: {expire_str}\n"
            f"🦇 ᴀᴅᴅᴇᴅ ᴀᴛ: {added_time}"
        )
        bot.send_message(user_id, f"<blockquote>{text}</blockquote>", parse_mode='HTML')
    except Exception as e:
        print(f"Failed to send add notification to {user_id}: {e}")

def send_extend_notification(uid, days_added, total_days, new_expire_str, remaining_days, update_time, user_id, user_name):
    try:
        text = (
            f"{stylish('🎉 CONGRATULATIONS')}\n"
            f"{stylish('✅ AUTOLIKE EXTENDED')}\n\n"
            f"🆔 ᴜɪᴅ: {uid}\n"
            f"👤 ᴜsᴇʀ: {user_name}\n"
            f"📱 ᴛᴇʟᴇɢʀᴀᴍ ɪᴅ: {user_id}\n"
            f"📅 ᴅᴀʏs ᴀᴅᴅᴇᴅ: {days_added}\n"
            f"📅 ᴛᴏᴛᴀʟ ᴅᴀʏs: {total_days}\n"
            f"📆 ɴᴇᴡ ᴇxᴘɪʀᴇs: {new_expire_str}\n"
            f"📅 ʀᴇᴍᴀɪɴɪɴɢ ᴅᴀʏs: {remaining_days}\n"
            f"🦇 ᴜᴘᴅᴀᴛᴇᴅ ᴀᴛ: {update_time} IST"
        )
        bot.send_message(user_id, f"<blockquote>{text}</blockquote>", parse_mode='HTML')
    except Exception as e:
        print(f"Failed to send extend notification to {user_id}: {e}")

def send_expiry_reminder(uid, user_id, user_name, days_left):
    try:
        if days_left <= 0:
            status = "ᴇxᴘɪʀᴇᴅ"
        else:
            status = f"ʀᴇᴍᴀɪɴɪɴɢ ᴅᴀʏs: {days_left}"
        text = (
            f"{stylish('⏰ AUTOLIKE EXPIRE NOTIFICATION')}\n\n"
            f"🆔 ᴜɪᴅ: {uid}\n"
            f"👤 ᴜsᴇʀ: {user_name}\n"
            f"📱 ᴛᴇʟᴇɢʀᴀᴍ ɪᴅ: {user_id}\n"
            f"📅 {status}"
        )
        bot.send_message(user_id, f"<blockquote>{text}</blockquote>", parse_mode='HTML')
    except Exception as e:
        print(f"Failed to send expiry reminder to {user_id}: {e}")

def update_reminder_date(uid, date):
    cursor.execute("REPLACE INTO expiry_reminders (uid, last_reminder_date) VALUES (?, ?)", (uid, date))
    db.commit()

# ================= PUBLIC COMMANDS =================
@bot.message_handler(commands=['start'])
def start(msg):
    welcome_text = (
        f"🚀 {stylish('WELCOME TO VIP AUTOLIKE BOT')}\n\n"
        f"📌 {stylish('ALL FEATURES')}:\n\n"
        f"💠 ᴅᴀɪʟʏ ʟɪᴋᴇ ᴀᴅᴅᴇᴅ ɪɴ ʏᴏᴜʀ ᴜɪᴅ\n"
        f"📅 ᴅᴀɪʟʏ ᴀᴜᴛᴏʟɪᴋᴇs ᴀᴛ 𝟶𝟾:𝟶𝟶 ᴀᴍ ɪsᴛ\n"
        f"💬 ᴜsᴇ /help ᴛᴏ ᴠɪᴇᴡ ᴄᴏᴍᴍᴀɴᴅs.\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🖥 ᴅᴇᴠᴇʟᴏᴘᴇʀ: <a href='http://t.me/Priyanshu0091'>{stylish('CONTACT OWNER ANY ISSUE')}</a>\n"
        f"📢 ᴀᴜᴛᴏʟɪᴋᴇ ʟɪᴋᴇ ɢʀᴏᴜᴘ: <a href='https://t.me/autolikebyme'>{stylish('DAILY AUTOLIKES UPDATE GROUP JOIN')}</a>"
    )
    send_quote(msg.chat.id, welcome_text)

@bot.message_handler(commands=['help'])
def help_command(msg):
    help_text = (
        header("𝐀ᴠᴀɪʟᴀʙʟᴇ 𝐂ᴏᴍᴍᴀɴᴅs") +
        "• /start – ᴡᴇʟᴄᴏᴍᴇ ᴍᴇssᴀɢᴇ\n"
        "• /help – ᴛʜɪs ʜᴇʟᴘ\n\n"
        f"<b>{stylish('𝐎ᴡɴᴇʀ 𝐎ɴʟʏ 𝐂ᴏᴍᴍᴀɴᴅs')}:</b>\n"
        "• /like – ᴍᴀɴᴜᴀʟ ʟɪᴋᴇ\n"
        "• /add – ᴀᴅᴅ UID ᴡɪᴛʜ ᴛᴇʟᴇɢʀᴀᴍ ᴜsᴇʀ ɪᴅ\n"
        "• /extend – ᴇxᴛᴇɴᴅ ᴇxᴘɪʀʏ ᴏғ ᴀɴ ᴇxɪsᴛɪɴɢ ᴜɪᴅ\n"
        "• /remove – ʀᴇᴍᴏᴠᴇ ᴜɪᴅ\n"
        "• /list – ʟɪsᴛ ᴀʟʟ UIDs (ᴘᴀɢɪɴᴀᴛᴇᴅ)\n"
        "• /expirelist – ʟɪsᴛ ᴇxᴘɪʀᴇᴅ ᴜɪᴅ \n"
        "• /info UID – sʜᴏᴡ ᴅᴇᴛᴀɪʟs ᴏғ ᴀ sᴘᴇᴄɪғɪᴄ ᴜɪᴅ\n"
        "• /setvideo – sᴇᴛ ᴅᴇғᴀᴜʟᴛ ᴠɪᴅᴇᴏ (ʀᴇᴘʟʏ ᴛᴏ ᴠɪᴅᴇᴏ)\n"
        "• /broadcast – sᴇɴᴅ ᴍᴇssᴀɢᴇ ᴛᴏ ᴀʟʟ ᴜsᴇʀs\n"
        "• /backup – ᴇxᴘᴏʀᴛ ᴀᴜᴛᴏ-ʟɪᴋᴇ ᴅᴀᴛᴀ\n"
        "• /restore – ʀᴇsᴛᴏʀᴇ ғʀᴏᴍ ʙᴀᴄᴋᴜᴘ\n"
        "• /status – sʜᴏᴡ ᴅᴀɪʟʏ ᴜsᴀɢᴇ sᴛᴀᴛs\n"
        "• /setslots – sᴇᴛ ᴛᴏᴛᴀʟ ᴀᴜᴛᴏʟɪᴋᴇ sʟᴏᴛs"
    )
    send_quote(msg.chat.id, help_text, reply_to_message_id=msg.message_id)

# ================= OWNER-ONLY COMMANDS =================
@bot.message_handler(commands=['add'])
def add_uid(msg):
    if not owner_only(msg):
        return
    try:
        parts = msg.text.split()
        if len(parts) != 4:
            return send_quote(msg.chat.id, f"{stylish('USAGE')}: /add ᴜɪᴅ ᴅᴀʏs ᴜsᴇʀɪᴅ", reply_to_message_id=msg.message_id)
        _, uid, days, user_id = parts
        days = int(days)
        user_id = int(user_id)
    except:
        return send_quote(msg.chat.id, f"{stylish('USAGE')}: /add ᴜɪᴅ ᴅᴀʏs ᴜsᴇʀɪᴅ", reply_to_message_id=msg.message_id)

    if days < 1:
        return send_quote(msg.chat.id, stylish("❌ DAYS MUST BE AT LEAST 1."), reply_to_message_id=msg.message_id)

    # Check if UID already exists
    cursor.execute("SELECT uid FROM autolikes WHERE uid=?", (uid,))
    if cursor.fetchone():
        return send_quote(
            msg.chat.id,
            header("𝐀ʟʀᴇᴀᴅʏ 𝐀ᴅᴅᴇᴅ") + f"🆔 ᴜɪᴅ {uid} is already in auto‑like list.",
            reply_to_message_id=msg.message_id
        )

    # Check slot limit
    total_uids = get_total_uids_count()
    slot_limit = get_slot_limit()
    if total_uids >= slot_limit:
        return send_quote(
            msg.chat.id,
            header("SLOTS FULL") + f"❌ Maximum slots ({slot_limit}) reached. Use /setslots to increase limit.",
            reply_to_message_id=msg.message_id
        )

    try:
        user_chat = bot.get_chat(user_id)
        if user_chat.username:
            display_name = "@" + user_chat.username
        else:
            display_name = user_chat.first_name
            if user_chat.last_name:
                display_name += " " + user_chat.last_name
    except:
        display_name = str(user_id)

    start = datetime.now(IST)
    expire = start + timedelta(days=days)

    cursor.execute(
        "INSERT INTO autolikes (uid, chat_id, start_date, expire_date, telegram_id, user_name) VALUES (?,?,?,?,?,?)",
        (uid, msg.chat.id, start.isoformat(), expire.isoformat(), user_id, display_name)
    )
    db.commit()

    # Recalculate after insert
    total_uids = get_total_uids_count()
    remaining_slots = max(0, slot_limit - total_uids)
    added_time = start.strftime("%H:%M:%S")
    expire_str = expire.strftime("%Y-%m-%d %H:%M:%S")

    # Send notification to the user
    send_add_notification(uid, days, user_id, display_name, expire_str, added_time)

    # Owner confirmation
    success_text = (
        f"{stylish('✅ AUTOLIKE ENTRY ADDED')}\n\n"
        f"🆔 ᴜɪᴅ: {uid}\n"
        f"👤 ᴜsᴇʀ: {display_name}\n"
        f"📱 ᴛᴇʟᴇɢʀᴀᴍ ɪᴅ: {user_id}\n"
        f"🔗 ʀᴇɢɪᴏɴ: ɪɴᴅ\n"
        f"📅 ᴅᴀʏs: {days}\n"
        f"📆 ᴇxᴘɪʀᴇs: {expire_str}\n"
        f"❄️ ᴛᴏᴛᴀʟ sʟᴏᴛs: {slot_limit}\n"
        f"💢 ʀᴇᴍᴀɪɴɪɴɢ sʟᴏᴛs: {remaining_slots}\n"
        f"🦇 ᴀᴅᴅᴇᴅ ᴀᴛ: {added_time}"
    )
    send_quote(msg.chat.id, success_text, reply_to_message_id=msg.message_id)

@bot.message_handler(commands=['extend'])
def extend_uid(msg):
    if not owner_only(msg):
        return
    try:
        _, uid, days = msg.text.split()
        days = int(days)
    except:
        return send_quote(msg.chat.id, f"{stylish('USAGE')}: /extend ᴜɪᴅ ᴅᴀʏs", reply_to_message_id=msg.message_id)

    if days < 1:
        return send_quote(msg.chat.id, stylish("❌ DAYS MUST BE AT LEAST 1."), reply_to_message_id=msg.message_id)

    info = get_uid_info(uid)
    if not info:
        return send_quote(msg.chat.id, stylish("❌ UID NOT FOUND IN AUTOLIKE LIST."), reply_to_message_id=msg.message_id)

    uid, chat_id, start_date, expire_date, telegram_id, user_name = info
    old_expire = datetime.fromisoformat(expire_date)
    new_expire = old_expire + timedelta(days=days)
    total_days = (new_expire - datetime.fromisoformat(start_date)).days
    now = datetime.now(IST)
    remaining_days = (new_expire - now).days
    update_time = now.strftime("%H:%M:%S")

    cursor.execute("UPDATE autolikes SET expire_date=? WHERE uid=?", (new_expire.isoformat(), uid))
    db.commit()

    # Send notification to the user
    send_extend_notification(uid, days, total_days, new_expire.strftime("%Y-%m-%d %H:%M:%S"), remaining_days, update_time, telegram_id, user_name)

    # Owner confirmation
    extend_text = (
        f"{stylish('✅ AUTOLIKE EXTENDED')}\n\n"
        f"🆔 ᴜɪᴅ: {uid}\n"
        f"👤 ᴜsᴇʀ: {user_name}\n"
        f"📱 ᴛᴇʟᴇɢʀᴀᴍ ɪᴅ: {telegram_id}\n"
        f"📅 ᴅᴀʏs ᴀᴅᴅᴇᴅ: {days}\n"
        f"📅 ᴛᴏᴛᴀʟ ᴅᴀʏs: {total_days}\n"
        f"📆 ɴᴇᴡ ᴇxᴘɪʀᴇs: {new_expire.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"📅 ʀᴇᴍᴀɪɴɪɴɢ ᴅᴀʏs: {remaining_days}\n"
        f"🦇 ᴜᴘᴅᴀᴛᴇᴅ ᴀᴛ: {update_time} IST"
    )
    send_quote(msg.chat.id, extend_text, reply_to_message_id=msg.message_id)

@bot.message_handler(commands=['remove'])
def remove_uid(msg):
    if not owner_only(msg):
        return
    try:
        _, uid = msg.text.split()
    except:
        return send_quote(msg.chat.id, f"{stylish('USAGE')}: /remove UID", reply_to_message_id=msg.message_id)

    cursor.execute("SELECT uid FROM autolikes WHERE uid=?", (uid,))
    if not cursor.fetchone():
        return send_quote(
            msg.chat.id,
            header("NOT FOUND") + f"🆔 UID {uid} is not in auto‑like list.",
            reply_to_message_id=msg.message_id
        )

    cursor.execute("DELETE FROM autolikes WHERE uid=?", (uid,))
    db.commit()

    send_quote(
        msg.chat.id,
        header("AUTOLIKE DISABLED") +
        f"🆔 UID: {uid}",
        reply_to_message_id=msg.message_id
    )

@bot.message_handler(commands=['list'])
def list_uids(msg):
    if not owner_only(msg):
        return
    show_page(msg, 1)

def show_page(msg, page):
    all_uids = get_all_uids_with_details()
    total = len(all_uids)
    if total == 0:
        send_quote(msg.chat.id, stylish("No UIDs in database."), reply_to_message_id=msg.message_id)
        return

    now = datetime.now(IST)
    active_count = 0
    expired_count = 0
    for uid, exp_str, user_name, tid in all_uids:
        expire = datetime.fromisoformat(exp_str)
        if expire > now:
            active_count += 1
        else:
            expired_count += 1

    total_pages = (total + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
    if page < 1:
        page = 1
    if page > total_pages:
        page = total_pages

    start = (page - 1) * ITEMS_PER_PAGE
    end = start + ITEMS_PER_PAGE
    page_uids = all_uids[start:end]

    text = header("📊 AUTOLIKE STATUS")
    text += f"📈 Total UIDs: {total}\n✅ Active: {active_count}\n❌ Expired: {expired_count}\n"
    text += f"📌 Page: {page}/{total_pages}\n\n"

    for i, (uid, exp_str, user_name, tid) in enumerate(page_uids, start=start+1):
        expire = datetime.fromisoformat(exp_str)
        days_left = (expire - now).days
        status = "✅ Active" if expire > now else "❌ Expired"
        expire_date = expire.strftime("%Y-%m-%d")
        user_display = user_name if user_name else str(tid)
        text += (
            f"{i}. UID: {uid}\n"
            f"   Region: ind\n"
            f"   Days Left: {days_left} {'✅' if expire > now else '❌'}\n"
            f"   Status: {status}\n"
            f"   User: {user_display}\n"
            f"   Expire: {expire_date}\n"
            f"   ───────\n"
        )

    markup = InlineKeyboardMarkup(row_width=2)
    buttons = []
    if page > 1:
        buttons.append(InlineKeyboardButton("◀️ Prev", callback_data=f"list_page_{page-1}"))
    if page < total_pages:
        buttons.append(InlineKeyboardButton("Next ▶️", callback_data=f"list_page_{page+1}"))
    markup.add(*buttons)

    bot.send_message(
        msg.chat.id,
        f"<blockquote>{text}</blockquote>",
        reply_markup=markup if buttons else None,
        parse_mode='HTML'
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith('list_page_'))
def list_page_callback(call):
    page = int(call.data.split('_')[2])
    all_uids = get_all_uids_with_details()
    total = len(all_uids)
    now = datetime.now(IST)
    active_count = sum(1 for uid, exp, uname, tid in all_uids if datetime.fromisoformat(exp) > now)
    expired_count = total - active_count
    total_pages = (total + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
    if page < 1:
        page = 1
    if page > total_pages:
        page = total_pages

    start = (page - 1) * ITEMS_PER_PAGE
    end = start + ITEMS_PER_PAGE
    page_uids = all_uids[start:end]

    text = header("📊 AUTOLIKE STATUS")
    text += f"📈 Total UIDs: {total}\n✅ Active: {active_count}\n❌ Expired: {expired_count}\n"
    text += f"📌 Page: {page}/{total_pages}\n\n"

    for i, (uid, exp_str, user_name, tid) in enumerate(page_uids, start=start+1):
        expire = datetime.fromisoformat(exp_str)
        days_left = (expire - now).days
        status = "✅ Active" if expire > now else "❌ Expired"
        expire_date = expire.strftime("%Y-%m-%d")
        user_display = user_name if user_name else str(tid)
        text += (
            f"{i}. UID: {uid}\n"
            f"   Region: ind\n"
            f"   Days Left: {days_left} {'✅' if expire > now else '❌'}\n"
            f"   Status: {status}\n"
            f"   User: {user_display}\n"
            f"   Expire: {expire_date}\n"
            f"   ───────\n"
        )

    markup = InlineKeyboardMarkup(row_width=2)
    buttons = []
    if page > 1:
        buttons.append(InlineKeyboardButton("◀️ Prev", callback_data=f"list_page_{page-1}"))
    if page < total_pages:
        buttons.append(InlineKeyboardButton("Next ▶️", callback_data=f"list_page_{page+1}"))
    markup.add(*buttons)

    bot.edit_message_text(
        f"<blockquote>{text}</blockquote>",
        call.message.chat.id,
        call.message.message_id,
        reply_markup=markup if buttons else None,
        parse_mode='HTML'
    )
    bot.answer_callback_query(call.id)

@bot.message_handler(commands=['expirelist'])
def expire_list(msg):
    if not owner_only(msg):
        return
    expired = get_expired_uids()
    if not expired:
        send_quote(msg.chat.id, stylish("No expired UIDs found."), reply_to_message_id=msg.message_id)
        return

    now = datetime.now(IST)
    text = header("📊 EXPIRE STATUS")
    text += f"📈 Total UIDs: {len(expired)}\n\n"

    for uid, expire_str, user_name, tid, start_str in expired:
        expire = datetime.fromisoformat(expire_str)
        start = datetime.fromisoformat(start_str)
        days_left = (expire - now).days
        added_date = start.strftime("%Y-%m-%d")
        text += (
            f"UID: {uid}\n"
            f"   Region: ind\n"
            f"   Days Left: {days_left} ❌\n"
            f"   Status: Expire\n"
            f"   Added: {added_date}\n"
            f"   ───────\n"
        )

    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton(stylish("REMOVE ALL"), callback_data="expire_remove_all"))

    bot.send_message(
        msg.chat.id,
        f"<blockquote>{text}</blockquote>",
        reply_markup=markup,
        parse_mode='HTML'
    )

@bot.callback_query_handler(func=lambda call: call.data == "expire_remove_all")
def expire_remove_all_callback(call):
    if not is_owner(call.from_user.id):
        bot.answer_callback_query(call.id, stylish("❌ OWNER ONLY"))
        return
    now = datetime.now(IST).isoformat()
    cursor.execute("DELETE FROM autolikes WHERE expire_date < ?", (now,))
    db.commit()
    bot.answer_callback_query(call.id, stylish("✅ ALL EXPIRED UIDS REMOVED"))
    bot.edit_message_text(
        f"<blockquote>{stylish('✅ ALL EXPIRED UIDS HAVE BEEN REMOVED.')}</blockquote>",
        call.message.chat.id,
        call.message.message_id,
        parse_mode='HTML'
    )

@bot.message_handler(commands=['info'])
def info_uid(msg):
    if not owner_only(msg):
        return
    try:
        _, uid = msg.text.split()
    except:
        return send_quote(msg.chat.id, f"{stylish('USAGE')}: /info UID", reply_to_message_id=msg.message_id)

    info = get_uid_info(uid)
    if not info:
        return send_quote(msg.chat.id, stylish("❌ UID NOT FOUND IN AUTOLIKE LIST."), reply_to_message_id=msg.message_id)

    uid, chat_id, start_date, expire_date, telegram_id, user_name = info
    start = datetime.fromisoformat(start_date)
    expire = datetime.fromisoformat(expire_date)
    now = datetime.now(IST)
    days_left = (expire - now).days
    total_days = (expire - start).days
    added_time = start.strftime("%Y-%m-%d %H:%M:%S")
    expire_str = expire.strftime("%Y-%m-%d %H:%M:%S")

    info_text = (
        header("UID INFORMATION") +
        f"🆔 UID: {uid}\n"
        f"👤 User: {user_name}\n"
        f"📱 Telegram ID: {telegram_id}\n"
        f"🔗 Region: ind\n"
        f"📅 Added: {added_time}\n"
        f"📆 Expires: {expire_str}\n"
        f"⏳ Days Left: {days_left}\n"
        f"📊 Total Days: {total_days}\n"
        f"📌 Status: {'✅ Active' if expire > now else '❌ Expired'}"
    )
    send_quote(msg.chat.id, info_text, reply_to_message_id=msg.message_id)

@bot.message_handler(commands=['setvideo'])
def set_video(msg):
    if not owner_only(msg):
        return
    if not msg.reply_to_message or not msg.reply_to_message.video:
        return send_quote(
            msg.chat.id,
            stylish("❌ PLEASE REPLY TO A VIDEO MESSAGE WITH /setvideo"),
            reply_to_message_id=msg.message_id
        )

    file_id = msg.reply_to_message.video.file_id
    set_setting("video_file_id", file_id)
    send_quote(
        msg.chat.id,
        header("VIDEO SET") + stylish("Default video updated successfully."),
        reply_to_message_id=msg.message_id
    )

@bot.message_handler(commands=['like'])
def manual_like(msg):
    if not owner_only(msg):
        return
    try:
        _, uid = msg.text.split()
    except:
        return send_quote(msg.chat.id, f"{stylish('USAGE')}: /like UID", reply_to_message_id=msg.message_id)

    processing_msg = send_quote(
        msg.chat.id,
        header("MANUAL LIKE PROCESSING") + stylish("⏳ Please wait...")
    )

    data, err = call_api(uid)
    if err:
        error_caption = header("MANUAL LIKE FAILED") + f"❌ {err}"
        send_video_with_caption(msg.chat.id, error_caption)
        delete_message(msg.chat.id, processing_msg.message_id)
        return

    # Safely extract all fields with .get() and proper defaults
    player = data.get("PlayerNickname")
    if player is None:
        player = "N/A"

    uid_from_api = data.get("UID")
    if uid_from_api is None:
        uid_from_api = uid   # fallback to the input UID

    before = data.get("LikesbeforeCommand")
    if before is None:
        before = 0
    else:
        before = int(before)

    after = data.get("LikesafterCommand")
    if after is None:
        after = 0
    else:
        after = int(after)

    likes = data.get("LikesGivenByAPI")
    if likes is None:
        likes = 0
    else:
        likes = int(likes)

    add_daily_usage(uid, likes)

    result_caption = (
        header("MANUAL LIKE SUCCESS") +
        f"👤 𝐏ʟᴀʏᴇʀ: {player}\n"
        f"🆔 𝐔ɪᴅ: {uid_from_api}\n"
        f"👍 𝐁ᴇғᴏʀᴇ: {before}\n"
        f"🚀 𝐀ғᴛᴇʀ: {after}\n"
        f"🎯 𝐆ɪᴠᴇɴ: {likes}"
    )

    send_video_with_caption(msg.chat.id, result_caption)
    delete_message(msg.chat.id, processing_msg.message_id)

@bot.message_handler(commands=['broadcast'])
def broadcast(msg):
    if not owner_only(msg):
        return
    sent = send_quote(msg.chat.id, stylish("📢 SEND THE MESSAGE YOU WANT TO BROADCAST TO ALL USERS."))
    bot.register_next_step_handler(msg, process_broadcast)

def process_broadcast(msg):
    if not owner_only(msg):
        return
    broadcast_text = msg.text
    if not broadcast_text:
        send_quote(msg.chat.id, stylish("❌ NO MESSAGE PROVIDED."))
        return

    chat_ids = get_all_chat_ids()
    if not chat_ids:
        send_quote(msg.chat.id, stylish("❌ NO USERS FOUND."))
        return

    success = 0
    failed = 0
    for chat_id in chat_ids:
        try:
            send_quote(chat_id, header("📢 BROADCAST") + broadcast_text)
            success += 1
            time.sleep(0.05)
        except:
            failed += 1

    send_quote(
        msg.chat.id,
        header("BROADCAST COMPLETE") +
        f"✅ Sent to: {success}\n❌ Failed: {failed}"
    )

@bot.message_handler(commands=['backup'])
def backup(msg):
    if not owner_only(msg):
        return
    cursor.execute("SELECT uid, chat_id, start_date, expire_date, telegram_id, user_name FROM autolikes")
    rows = cursor.fetchall()

    data = []
    for uid, chat_id, start_date, expire_date, telegram_id, user_name in rows:
        data.append({
            "uid": uid,
            "chat_id": chat_id,
            "start_date": start_date,
            "expire_date": expire_date,
            "telegram_id": telegram_id,
            "user_name": user_name
        })

    filename = f"autolikes_backup_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.json"
    with open(filename, "w") as f:
        json.dump(data, f, indent=2)

    with open(filename, "rb") as f:
        bot.send_document(msg.chat.id, f, caption=stylish("📦 AUTO‑LIKE DATA BACKUP"))

    os.remove(filename)

@bot.message_handler(commands=['restore'])
def restore(msg):
    if not owner_only(msg):
        return
    send_quote(
        msg.chat.id,
        stylish("📤 PLEASE SEND THE BACKUP JSON FILE."),
        reply_to_message_id=msg.message_id
    )
    bot.register_next_step_handler(msg, process_restore)

def process_restore(msg):
    if not owner_only(msg):
        return
    if not msg.document:
        send_quote(msg.chat.id, stylish("❌ NO DOCUMENT RECEIVED. PLEASE SEND A JSON FILE."))
        return

    file_info = bot.get_file(msg.document.file_id)
    downloaded_file = bot.download_file(file_info.file_path)

    try:
        data = json.loads(downloaded_file.decode('utf-8'))
    except Exception as e:
        send_quote(msg.chat.id, f"❌ {stylish('INVALID JSON')}: {e}")
        return

    if not isinstance(data, list):
        send_quote(msg.chat.id, stylish("❌ JSON MUST BE A LIST OF OBJECTS."))
        return

    cursor.execute("DELETE FROM autolikes")
    db.commit()

    count = 0
    for item in data:
        try:
            uid = item["uid"]
            chat_id = item["chat_id"]
            start_date = item["start_date"]
            expire_date = item["expire_date"]
            telegram_id = item.get("telegram_id")
            user_name = item.get("user_name")
            cursor.execute(
                "INSERT INTO autolikes (uid, chat_id, start_date, expire_date, telegram_id, user_name) VALUES (?,?,?,?,?,?)",
                (uid, chat_id, start_date, expire_date, telegram_id, user_name)
            )
            count += 1
        except:
            continue

    db.commit()
    send_quote(msg.chat.id, f"✅ {stylish('RESTORED')} {count} {stylish('ENTRIES SUCCESSFULLY.')}")

@bot.message_handler(commands=['status'])
def status(msg):
    if not owner_only(msg):
        return
    used_uids_today, total_likes_today = get_today_stats()
    slot_limit = get_slot_limit()
    total_uids = get_total_uids_count()
    all_uids = get_all_uids_with_details()
    active_uids = sum(1 for uid, exp, uname, tid in all_uids if datetime.fromisoformat(exp) > datetime.now(IST))

    status_text = (
        header("DAILY STATUS") +
        f"📊 𝐃ᴀɪʟʏ 𝐋ɪᴍɪᴛ: {slot_limit}\n"
        f"✅ 𝐔sᴇᴅ 𝐓ᴏᴅᴀʏ: {used_uids_today}\n"
        f"⏳ 𝐑ᴇᴍᴀɪɴɪɴɢ 𝐓ᴏᴅᴀʏ: {slot_limit - used_uids_today}\n"
        f"❤️ 𝐓ᴏᴅᴀʏ 𝐋ɪᴋᴇ 𝐆ɪᴠᴇɴ: {total_likes_today}\n\n"
        f"👥 𝐀ᴄᴛɪᴠᴇ 𝐔ɪᴅs: {active_uids}\n\n"
        f"<b>{stylish('AUTOLIKE SLOTS')}</b>\n"
        f"📦 𝐓ᴏᴛᴀʟ 𝐒ʟᴏᴛs: {slot_limit}\n"
        f"🟢 𝐑ᴇᴍᴀɪɴɪɴɢ: {slot_limit - total_uids}\n"
        f"🔴 𝐔sᴇᴅ: {total_uids}"
    )
    send_quote(msg.chat.id, status_text, reply_to_message_id=msg.message_id)

@bot.message_handler(commands=['setslots'])
def set_slots(msg):
    if not owner_only(msg):
        return
    try:
        _, num = msg.text.split()
        num = int(num)
    except:
        return send_quote(msg.chat.id, f"{stylish('USAGE')}: /setslots NUMBER", reply_to_message_id=msg.message_id)

    if num < 0:
        return send_quote(msg.chat.id, stylish("❌ NUMBER CANNOT BE NEGATIVE."), reply_to_message_id=msg.message_id)

    current = get_slot_limit()
    set_slot_limit(num)

    send_quote(
        msg.chat.id,
        header("SLOTS SET") +
        f"✅ {stylish('TOTAL SLOTS SET FROM')} {current} {stylish('TO')} {num}.",
        reply_to_message_id=msg.message_id
    )

# ================= PAGINATED DAILY SUMMARY FUNCTION =================
def send_paginated_daily_summary(chat_id, data, page=1):
    items = data['items']
    total_items = len(items)
    total_pages = (total_items + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
    if page < 1:
        page = 1
    if page > total_pages:
        page = total_pages

    start = (page - 1) * ITEMS_PER_PAGE
    end = start + ITEMS_PER_PAGE
    page_items = items[start:end]

    text = header("📢 AUTOLIKE SUMMARY")
    text += f"📈 Total UIDs: {data['total']}\n✅ Success: {data['success']}\n❌ Failed: {data['failed']}\n"
    text += f"📌 Page: {page}/{total_pages}\n\n"

    for idx, (uid, likes) in enumerate(page_items, start=start+1):
        text += f"{idx}. ♻️UID: {uid}\n"
        text += f"   💞 Like: {likes}\n"
        text += f"   ─────\n"

    markup = InlineKeyboardMarkup(row_width=2)
    buttons = []
    if page > 1:
        buttons.append(InlineKeyboardButton("◀️ Prev", callback_data=f"daily_summary_page_{page-1}"))
    if page < total_pages:
        buttons.append(InlineKeyboardButton("Next ▶️", callback_data=f"daily_summary_page_{page+1}"))
    if buttons:
        markup.add(*buttons)

    bot.send_message(
        chat_id,
        f"<blockquote>{text}</blockquote>",
        reply_markup=markup if buttons else None,
        parse_mode='HTML'
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith('daily_summary_page_'))
def daily_summary_page_callback(call):
    if not is_owner(call.from_user.id):
        bot.answer_callback_query(call.id, stylish("❌ OWNER ONLY"))
        return
    page = int(call.data.split('_')[-1])
    global _last_daily_summary
    if _last_daily_summary is None:
        bot.answer_callback_query(call.id, "No summary data available.")
        return

    items = _last_daily_summary['items']
    total_items = len(items)
    total_pages = (total_items + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
    if page < 1:
        page = 1
    if page > total_pages:
        page = total_pages

    start = (page - 1) * ITEMS_PER_PAGE
    end = start + ITEMS_PER_PAGE
    page_items = items[start:end]

    text = header("📊 AUTOLIKE SUMMARY")
    text += f"📈 Total UIDs: {_last_daily_summary['total']}\n✅ Success: {_last_daily_summary['success']}\n❌ Failed: {_last_daily_summary['failed']}\n"
    text += f"      Page: {page}/{total_pages}\n\n"

    for idx, (uid, likes) in enumerate(page_items, start=start+1):
        text += f"{idx}. UID: {uid}\n"
        text += f"   Like: {likes}\n"
        text += f"   ─────\n"

    markup = InlineKeyboardMarkup(row_width=2)
    buttons = []
    if page > 1:
        buttons.append(InlineKeyboardButton("◀️ Prev", callback_data=f"daily_summary_page_{page-1}"))
    if page < total_pages:
        buttons.append(InlineKeyboardButton("Next ▶️", callback_data=f"daily_summary_page_{page+1}"))
    if buttons:
        markup.add(*buttons)

    bot.edit_message_text(
        f"<blockquote>{text}</blockquote>",
        call.message.chat.id,
        call.message.message_id,
        reply_markup=markup if buttons else None,
        parse_mode='HTML'
    )
    bot.answer_callback_query(call.id)

# ================= AUTOLIKE PROCESS =================
def process_autolike(uid, group_id, expire, summary):
    try:
        processing_msg = send_quote(
            group_id,
            header("AUTOLIKE PROCESSING") +
            f"🆔 UID: {uid}\n⏳ {stylish('CONNECTING TO API...')}"
        )

        data, err = call_api(uid)
        if err:
            error_caption = header("AUTOLIKE FAILED") + f"🆔 UID: {uid}\n❌ {err}"
            send_video_with_caption(group_id, error_caption)
            delete_message(group_id, processing_msg.message_id)
            summary["failed"].append(uid)
            return

        # Safely extract fields
        player = data.get("PlayerNickname")
        if player is None:
            player = "N/A"

        uid_from_api = data.get("UID")
        if uid_from_api is None:
            uid_from_api = uid

        before = data.get("LikesbeforeCommand")
        if before is None:
            before = 0
        else:
            before = int(before)

        after = data.get("LikesafterCommand")
        if after is None:
            after = 0
        else:
            after = int(after)

        likes = data.get("LikesGivenByAPI")
        if likes is None:
            likes = 0
        else:
            likes = int(likes)

        days_left = (expire - datetime.now(IST)).days

        add_daily_usage(uid, likes)

        result_caption = (
            header("AUTOLIKE SUCCESS") +
            f"👤 𝐏ʟᴀʏᴇʀ: {player}\n"
            f"🆔 𝐔ɪᴅ: {uid_from_api}\n"
            f"👍 𝐁ᴇғᴏʀᴇ: {before}\n"
            f"🚀 𝐀ғᴛᴇʀ: {after}\n"
            f"🎯 𝐆ɪᴠᴇɴ: {likes}\n"
            f"⏳ 𝐃ᴀʏs 𝐋ᴇғᴛ: {days_left}"
        )

        send_video_with_caption(group_id, result_caption)
        delete_message(group_id, processing_msg.message_id)

        summary["success"].append((uid, likes))

    except Exception as e:
        try:
            error_caption = header("AUTOLIKE CRASH") + f"🆔 UID: {uid}\n❌ {str(e)}"
            send_video_with_caption(group_id, error_caption)
            delete_message(group_id, processing_msg.message_id)
        except:
            pass
        summary["failed"].append(uid)

# ================= DAILY AUTOLIKE LOOP =================
def daily_loop():
    global last_run_date, _last_daily_summary
    while True:
        now = datetime.now(IST)
        if now.hour == 20 and now.minute == 28:
            if last_run_date != now.date():
                rows = get_active_users()
                summary = {"success": [], "failed": []}

                send_quote(
                    OWNER_ID,
                    header("DAILY AUTOLIKE STARTED") +
                    f"📌 Total UID: {len(rows)}"
                )

                for uid, chat_id, exp, tid, uname in rows:
                    expire = datetime.fromisoformat(exp)
                    if expire < now:
                        cursor.execute("DELETE FROM autolikes WHERE uid=?", (uid,))
                        db.commit()
                        continue

                    # Send result to the fixed group
                    process_autolike(uid, AUTOLIKE_GROUP_ID, expire, summary)
                    time.sleep(3)

                total = len(summary["success"]) + len(summary["failed"])
                success_count = len(summary["success"])
                failed_count = len(summary["failed"])

                # Prepare paginated summary data
                items = summary["success"] + [(uid, 0) for uid in summary["failed"]]
                _last_daily_summary = {
                    'items': items,
                    'total': total,
                    'success': success_count,
                    'failed': failed_count
                }

                # Send paginated summary to owner
                send_paginated_daily_summary(OWNER_ID, _last_daily_summary, page=1)

                last_run_date = now.date()
        time.sleep(30)

# ================= REMINDER LOOP =================
def reminder_loop():
    """Daily loop to send expiry reminders at 9:00 AM IST."""
    while True:
        now = datetime.now(IST)
        if now.hour == 9 and now.minute == 0:
            today = now.strftime('%Y-%m-%d')
            cursor.execute("SELECT uid, expire_date, telegram_id, user_name FROM autolikes")
            all_uids = cursor.fetchall()

            for uid, expire_str, telegram_id, user_name in all_uids:
                expire = datetime.fromisoformat(expire_str)
                days_left = (expire - now).days

                if days_left <= 3:
                    cursor.execute("SELECT last_reminder_date FROM expiry_reminders WHERE uid=?", (uid,))
                    row = cursor.fetchone()
                    last_date = row[0] if row else None

                    if last_date != today:
                        send_expiry_reminder(uid, telegram_id, user_name, days_left)
                        update_reminder_date(uid, today)

            time.sleep(60)
        time.sleep(30)

# ================= UNKNOWN / TEXT =================
@bot.message_handler(func=lambda m: m.text and m.text.startswith('/'))
def unknown(msg):
    if not owner_only(msg):
        return
    send_quote(
        msg.chat.id,
        header("UNKNOWN COMMAND") + stylish("/start use karo"),
        reply_to_message_id=msg.message_id
    )

@bot.message_handler(func=lambda m: True)
def text(msg):
    if not owner_only(msg):
        return
    send_quote(
        msg.chat.id,
        header("INFO") + stylish("Command use karo\nExample: /like UID"),
        reply_to_message_id=msg.message_id
    )

# ================= START =================
if __name__ == "__main__":
    threading.Thread(target=daily_loop, daemon=True).start()
    threading.Thread(target=reminder_loop, daemon=True).start()
    print("🤖 VIP AutoLikes Bot Running...")
    try:
        bot.infinity_polling()
    except Exception as e:
        print(f"Bot crashed: {e}")