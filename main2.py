# -*- coding: utf-8 -*-
"""
MARKET BOT
Python + pyTelegramBotAPI + SQLite
"""

import math
import sqlite3
import time
import logging
import os
import shutil
import tempfile
from datetime import datetime
import telebot
from telebot import types

# ===================== AYARLAR =====================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9168394816:AAEMRGoEKZW4UuP_u9xhF3AU7HcDzRb-dNs")
ADMIN_IDS = [9133102727]
LOG_CHANNEL = "@leonmarketsiparis"
REQUIRED_CHANNELS = [
    "@LeonHackYnd","@leonmarketsiparis"
]
SUPPORT_USERNAME = "@cihangir_dev"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_legacy_db = os.path.abspath("market_bot.db")
_script_db = os.path.join(BASE_DIR, "market_bot.db")
DB_PATH = _legacy_db if os.path.isfile(_legacy_db) else _script_db
BACKUP_DIR = os.path.join(BASE_DIR, "market_bot_backups")

STARS_PER_REF_NUMERATOR = 15
STARS_PER_REF_DENOMINATOR = 7

# ===================================================
if BOT_TOKEN == "BOT_TOKEN_BURAYA":
    raise SystemExit("Önce BOT_TOKEN değerini düzenleyin.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
user_states = {}
STYLE_ENABLED = True


def make_btn(text, callback_data=None, url=None, style=None):
    global STYLE_ENABLED
    kwargs = {"text": text}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    if style and STYLE_ENABLED:
        kwargs["style"] = style
    try:
        return types.InlineKeyboardButton(**kwargs)
    except (TypeError, Exception):
        STYLE_ENABLED = False
        kwargs.pop("style", None)
        return types.InlineKeyboardButton(**kwargs)


def db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def backup_database():
    if not os.path.isfile(DB_PATH):
        return None
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = os.path.join(BACKUP_DIR, f"market_bot_{stamp}.db")
    with sqlite3.connect(DB_PATH, timeout=30) as source:
        with sqlite3.connect(backup_path, timeout=30) as target:
            source.backup(target)
    return backup_path


def current_ref_reward():
    now = int(time.time())
    with db() as con:
        row = con.execute("SELECT bonus_refs, ends_at FROM ref_campaign WHERE id=1").fetchone()
    return int(row["bonus_refs"]) if row and row["ends_at"] > now else 2


def init_db():
    try:
        saved = backup_database()
        if saved:
            logging.info("Veritabanı yedeği oluşturuldu: %s", saved)
    except Exception:
        logging.exception("Veritabanı yedeği oluşturulamadı; mevcut DB korunuyor.")
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            refs INTEGER NOT NULL DEFAULT 0,
            banned INTEGER NOT NULL DEFAULT 0,
            joined_at INTEGER NOT NULL,
            last_daily INTEGER NOT NULL DEFAULT 0,
            invited_by INTEGER,
            ref_leave_penalty_applied INTEGER NOT NULL DEFAULT 0,
            ref_counted INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price INTEGER NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            product_name TEXT NOT NULL,
            price INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'Bekliyor',
            created_at INTEGER NOT NULL,
            completed_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS promo_codes (
            code TEXT PRIMARY KEY,
            refs INTEGER NOT NULL,
            max_uses INTEGER NOT NULL,
            uses INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS promo_uses (
            code TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            PRIMARY KEY(code, user_id)
        );
        CREATE TABLE IF NOT EXISTS payments (
            charge_id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            refs INTEGER NOT NULL,
            stars INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            refs INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ref_campaign (
            id INTEGER PRIMARY KEY CHECK(id=1),
            bonus_refs INTEGER NOT NULL DEFAULT 2,
            ends_at INTEGER NOT NULL DEFAULT 0,
            started_at INTEGER NOT NULL DEFAULT 0
        );
        INSERT OR IGNORE INTO ref_campaign(id, bonus_refs, ends_at, started_at)
        VALUES(1, 2, 0, 0);
        CREATE TABLE IF NOT EXISTS captcha_sessions (
            user_id INTEGER PRIMARY KEY,
            answer INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            expires_at INTEGER NOT NULL,
            locked_until INTEGER NOT NULL DEFAULT 0
        );
        """)
        user_columns = {r[1] for r in con.execute("PRAGMA table_info(users)").fetchall()}
        if "captcha_verified_until" not in user_columns:
            con.execute("ALTER TABLE users ADD COLUMN captcha_verified_until INTEGER NOT NULL DEFAULT 0")
        if "ref_leave_penalty_applied" not in user_columns:
            con.execute(
                "ALTER TABLE users ADD COLUMN ref_leave_penalty_applied INTEGER NOT NULL DEFAULT 0"
            )
        if "ref_counted" not in user_columns:
            con.execute(
                "ALTER TABLE users ADD COLUMN ref_counted INTEGER NOT NULL DEFAULT 0"
            )
    logging.info("Veritabanı hazır.")
    

def is_admin(user_id):
    return user_id in ADMIN_IDS


def get_user(user_id):
    with db() as con:
        return con.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def captcha_verified(user_id):
    if is_admin(user_id):
        return True
    row = get_user(user_id)
    return bool(row and row["captcha_verified_until"] > int(time.time()))


def issue_captcha(chat_id, user_id, force=False):
    """Send a short arithmetic challenge before any bot feature is available."""
    if is_admin(user_id) or captcha_verified(user_id):
        return False
    now = int(time.time())
    with db() as con:
        row = con.execute(
            "SELECT answer, attempts, expires_at, locked_until FROM captcha_sessions WHERE user_id=?",
            (user_id,)
        ).fetchone()
        if row and row["locked_until"] > now:
            remaining = max(1, (row["locked_until"] - now + 59) // 60)
            bot.send_message(chat_id, f"⛔ Çok fazla hatalı deneme. {remaining} dakika sonra tekrar dene.")
            return True
        if row and row["expires_at"] > now and not force:
            bot.send_message(chat_id, "🔐 CAPTCHA doğrulaması gerekli. Aşağıdaki işlemi çöz ve yalnızca sonucu gönder.")
            # Re-send challenge without exposing the stored answer.
            return True
        a, b = __import__("random").randint(2, 9), __import__("random").randint(1, 9)
        answer = a + b
        con.execute(
            "INSERT INTO captcha_sessions(user_id,answer,attempts,expires_at,locked_until) VALUES(?,?,0,?,0) "
            "ON CONFLICT(user_id) DO UPDATE SET answer=excluded.answer, attempts=0, expires_at=excluded.expires_at, locked_until=0",
            (user_id, answer, now + 300)
        )
    bot.send_message(chat_id, f"🔐 <b>Güvenlik doğrulaması</b>\nBotu kullanmadan önce sonucu yaz: <b>{a} + {b} = ?</b>\n\n⏳ Süre: 5 dakika | 3 hatalı denemede 10 dakika bekleme.")
    return True


def handle_captcha_message(message):
    uid = message.from_user.id
    if is_admin(uid) or captcha_verified(uid):
        return False
    now = int(time.time())
    with db() as con:
        row = con.execute("SELECT * FROM captcha_sessions WHERE user_id=?", (uid,)).fetchone()
        if not row:
            issue_captcha(message.chat.id, uid, force=True)
            return True
        if row["locked_until"] > now:
            issue_captcha(message.chat.id, uid)
            return True
        if row["expires_at"] <= now:
            con.execute("DELETE FROM captcha_sessions WHERE user_id=?", (uid,))
            issue_captcha(message.chat.id, uid, force=True)
            return True
        try:
            answer = int((message.text or "").strip())
        except ValueError:
            bot.send_message(message.chat.id, "❌ Yalnızca sayısal cevap gönder.")
            return True
        if answer != row["answer"]:
            attempts = int(row["attempts"]) + 1
            if attempts >= 3:
                con.execute("UPDATE captcha_sessions SET attempts=?, locked_until=? WHERE user_id=?", (attempts, now + 600, uid))
                bot.send_message(message.chat.id, "⛔ 3 yanlış cevap. Doğrulama 10 dakika kilitlendi.")
            else:
                con.execute("UPDATE captcha_sessions SET attempts=? WHERE user_id=?", (attempts, uid))
                bot.send_message(message.chat.id, f"❌ Yanlış cevap. Kalan deneme: {3-attempts}")
            return True
        con.execute("UPDATE users SET captcha_verified_until=? WHERE user_id=?", (now + 30*86400, uid))
        con.execute("DELETE FROM captcha_sessions WHERE user_id=?", (uid,))
    bot.send_message(message.chat.id, "✅ CAPTCHA doğrulaması başarılı!")
    if not check_channels(uid):
        show_join(message)
    else:
        credit_referral_if_eligible(uid)
        send_home(message.chat.id, uid)
    return True


def require_captcha_callback(call):
    uid = call.from_user.id
    if captcha_verified(uid):
        return True
    bot.answer_callback_query(call.id, "Önce CAPTCHA doğrulamasını tamamla.", show_alert=True)
    issue_captcha(call.message.chat.id, uid)
    return False


def add_user(tg_user, invited_by=None):
    with db() as con:
        old = con.execute("SELECT user_id FROM users WHERE user_id=?", (tg_user.id,)).fetchone()
        if old:
            con.execute(
                "UPDATE users SET username=?, first_name=? WHERE user_id=?",
                (tg_user.username or "", tg_user.first_name or "", tg_user.id)
            )
            return False
        valid_inviter = invited_by if invited_by and invited_by != tg_user.id else None
        if valid_inviter:
            inviter = con.execute("SELECT user_id FROM users WHERE user_id=?", (valid_inviter,)).fetchone()
            if not inviter:
                valid_inviter = None
        con.execute(
            """INSERT INTO users(user_id,username,first_name,joined_at,invited_by)
               VALUES(?,?,?,?,?)""",
            (tg_user.id, tg_user.username or "", tg_user.first_name or "", int(time.time()), valid_inviter)
        )
    return True


def credit_referral_if_eligible(user_id):
    """Davet edilen kişi tüm zorunlu kanallara katıldıysa davet edene REF verir.
    Her kullanıcı için yalnızca bir kez çalışır."""
    with db() as con:
        row = con.execute(
            "SELECT invited_by, ref_counted FROM users WHERE user_id=?", (user_id,)
        ).fetchone()
        if not row or not row["invited_by"] or row["ref_counted"]:
            return False

    if not is_admin(user_id):
        for channel in REQUIRED_CHANNELS:
            try:
                member = bot.get_chat_member(channel, user_id)
                if member.status in ("left", "kicked"):
                    return False
                if member.status == "restricted" and not getattr(member, "is_member", False):
                    return False
            except Exception as exc:
                logging.warning("Ref sayım kanal kontrolü başarısız (%s): %s", channel, exc)
                return False

    with db() as con:
        row = con.execute(
            "SELECT invited_by, ref_counted FROM users WHERE user_id=?", (user_id,)
        ).fetchone()
        if not row or not row["invited_by"] or row["ref_counted"]:
            return False
        inviter_id = row["invited_by"]
        reward = 2
        campaign = con.execute(
            "SELECT bonus_refs, ends_at FROM ref_campaign WHERE id=1"
        ).fetchone()
        if campaign and campaign["ends_at"] > int(time.time()):
            reward = int(campaign["bonus_refs"])
        con.execute("UPDATE users SET ref_counted=1 WHERE user_id=?", (user_id,))
        con.execute("UPDATE users SET refs=refs+? WHERE user_id=?", (reward, inviter_id))

    try:
        bot.send_message(
            inviter_id,
            "🎉 <b>Yeni referans!</b>\nDavet ettiğin kişi tüm kanallara katıldı.\n"
            f"🎁 Kazancın: <b>+{reward} REF</b>"
        )
    except Exception:
        pass
    return True


def is_banned(user_id):
    row = get_user(user_id)
    return bool(row and row["banned"])


def check_channels(user_id):
    if is_admin(user_id):
        return True
    for channel in REQUIRED_CHANNELS:
        try:
            member = bot.get_chat_member(channel, user_id)
            if member.status in ("left", "kicked"):
                return False
        except Exception as exc:
            logging.warning("Kanal kontrolü başarısız (%s): %s", channel, exc)
            return False
    return True


def join_keyboard():
    kb = types.InlineKeyboardMarkup(row_width=1)
    for channel in REQUIRED_CHANNELS:
        kb.add(make_btn("📢 " + channel, url="https://t.me/" + channel.lstrip("@"), style="primary"))
    kb.add(make_btn("✅ KATILDIĞIMI KONTROL ET", callback_data="check_join", style="success"))
    return kb


def main_keyboard(user_id):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(
        make_btn("🛒 MARKET", callback_data="menu:market", style="success"),
        make_btn("⭐ REF SATIN AL", url="https://t.me/cihangir_dev", style="success"))
    kb.row(
        make_btn("🔗 REFERANS LİNKİM", callback_data="menu:ref_link", style="primary"),
        make_btn("🔄 REF TRANSFER", callback_data="menu:transfer", style="primary"))
    kb.row(
        make_btn("🎁 GÜNLÜK ÖDÜL", callback_data="menu:daily", style="success"),
        make_btn("🎟 PROMO KOD", callback_data="menu:promo", style="primary"))
    kb.row(
        make_btn("👥 DAVETLERİM", callback_data="menu:invites", style="primary"),
        make_btn("💬 DESTEK", callback_data="menu:support", style="primary"))
    if is_admin(user_id):
        kb.add(make_btn("👑 ADMIN PANELİ", callback_data="menu:admin", style="danger"))
    return kb


def show_join(message):
    bot.send_message(
        message.chat.id,
        "🔒 <b>Devam etmek için aşağıdaki kanallara katılmalısın.</b>\n"
        "Katıldıktan sonra kontrol butonuna bas.",
        reply_markup=join_keyboard()
    )


def ensure_access(message):
    uid = message.from_user.id
    if not captcha_verified(uid):
        issue_captcha(message.chat.id, uid)
        return False
    if is_banned(uid):
        bot.send_message(message.chat.id, "⛔ Bota erişimin kapatıldı.")
        return False
    if not check_channels(uid):
        show_join(message)
        return False
    return True


def send_home(chat_id, user_id):
    row = get_user(user_id)
    refs = row["refs"] if row else 0
    bot.send_message(
        chat_id,
        f"🛒 <b>MARKET BOT'A HOŞ GELDİN!</b>\n\n"
        f"🆔 ID: <code>{user_id}</code>\n"
        f"⭐ Bakiyen: <b>{refs} REF</b>\n\n"
        "Aşağıdaki menüden işlem seçebilirsin.",
        reply_markup=main_keyboard(user_id)
    )


def stars_price(refs):
    return math.ceil(refs * STARS_PER_REF_NUMERATOR / STARS_PER_REF_DENOMINATOR)


@bot.message_handler(commands=["start"])
def start(message):
    uid = message.from_user.id
    payload = message.text.split(maxsplit=1)[1] if len(message.text.split()) > 1 else ""
    inviter = None
    if payload.startswith("ref_"):
        try:
            inviter = int(payload[4:])
        except ValueError:
            inviter = None
    add_user(message.from_user, inviter)
    if not captcha_verified(uid):
        issue_captcha(message.chat.id, uid, force=True)
        return
    if is_banned(uid):
        return bot.send_message(message.chat.id, "⛔ Bota erişimin kapatıldı.")
    if not check_channels(uid):
        return show_join(message)
    credit_referral_if_eligible(uid)
    send_home(message.chat.id, uid)


@bot.callback_query_handler(func=lambda c: c.data == "check_join")
def check_join_callback(call):
    if not require_captcha_callback(call):
        return
    if is_banned(call.from_user.id):
        return bot.answer_callback_query(call.id, "Bota erişimin kapalı.", show_alert=True)
    if check_channels(call.from_user.id):
        bot.answer_callback_query(call.id, "Kanal doğrulaması başarılı!")
        credit_referral_if_eligible(call.from_user.id)
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except Exception:
            pass
        send_home(call.message.chat.id, call.from_user.id)
    else:
        bot.answer_callback_query(call.id, "Önce tüm kanallara katılmalısın.", show_alert=True)


@bot.chat_member_handler()
def referral_channel_leave_handler(update):
    """Referansla gelen kişi zorunlu kanallardan birinden ayrılırsa tek seferlik 3 REF kes."""
    try:
        chat = update.chat
        username = getattr(chat, "username", None)
        channel_name = ("@" + username.lower()) if username else None
        required_names = {name.lower() for name in REQUIRED_CHANNELS}
        if not channel_name or channel_name not in required_names:
            return

        old_member = update.old_chat_member
        new_member = update.new_chat_member
        old_status = old_member.status
        new_status = new_member.status

        was_member = old_status in ("member", "administrator", "creator")
        if old_status == "restricted":
            was_member = bool(getattr(old_member, "is_member", False))

        has_left = new_status in ("left", "kicked")
        if new_status == "restricted":
            has_left = not bool(getattr(new_member, "is_member", False))

        if not was_member or not has_left:
            return

        departed_user_id = new_member.user.id
        deducted = False
        inviter_id = None

        with db() as con:
            referred = con.execute(
                """SELECT invited_by, ref_leave_penalty_applied, ref_counted
                   FROM users WHERE user_id=?""",
                (departed_user_id,)
            ).fetchone()

            if not referred or not referred["invited_by"]:
                return
            if referred["ref_leave_penalty_applied"]:
                return
            if not referred["ref_counted"]:
                return

            inviter_id = referred["invited_by"]
            inviter = con.execute(
                "SELECT user_id FROM users WHERE user_id=?",
                (inviter_id,)
            ).fetchone()

            con.execute(
                "UPDATE users SET ref_leave_penalty_applied=1 WHERE user_id=?",
                (departed_user_id,)
            )
            if inviter:
                con.execute(
                    "UPDATE users SET refs=MAX(0, refs-3) WHERE user_id=?",
                    (inviter_id,)
                )
                deducted = True

        if deducted:
            try:
                bot.send_message(
                    inviter_id,
                    "⚠️ <b>REFERANS CEZASI</b>\n"
                    f"Davet ettiğin kullanıcı (<code>{departed_user_id}</code>) "
                    f"{channel_name} kanalından ayrıldı.\n"
                    "Bakiyenden <b>3 REF</b> kesildi.\n"
                    "Bu kullanıcı için ceza yalnızca bir kez uygulanır."
                )
            except Exception:
                logging.warning("Referans cezası bildirimi gönderilemedi: %s", inviter_id)

            logging.info(
                "Referans cezası uygulandı: davet edilen=%s, davet eden=%s, kanal=%s",
                departed_user_id, inviter_id, channel_name
            )
    except Exception:
        logging.exception("Referans kanal çıkış kontrolünde hata oluştu.")
        

def admin_panel(chat_id):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(make_btn("🚫 BAN", callback_data="admin:ban", style="danger"),
           make_btn("🔓 BAN AÇ", callback_data="admin:unban", style="success"))
    kb.row(make_btn("📦 STOK EKLE", callback_data="admin:add_product", style="success"),
           make_btn("🗑 STOK SİL", callback_data="admin:delete_product", style="danger"))
    kb.row(make_btn("⭐ REF VER", callback_data="admin:give_refs", style="success"),
           make_btn("📥 REF AL", callback_data="admin:take_refs", style="danger"))
    kb.row(make_btn("👥 KULLANICILAR", callback_data="admin:users", style="primary"),
           make_btn("🎟 PROMO OLUŞTUR", callback_data="admin:create_promo", style="primary"))
    kb.row(make_btn("📢 DUYURU", callback_data="admin:broadcast", style="primary"),
           make_btn("🌧 REF YAĞMURU", callback_data="admin:ref_rain", style="success"))
    kb.row(make_btn("🛑 YAĞMURU DURDUR", callback_data="admin:ref_rain_stop", style="danger"),
           make_btn("💾 YEDEK GÖNDER", callback_data="admin:backup", style="primary"))
    kb.row(make_btn("📥 YEDEK YÜKLE", callback_data="admin:restore", style="success"),
           make_btn("📊 İSTATİSTİK", callback_data="admin:stats", style="primary"))
    kb.row(make_btn("🏠 ANA MENÜ", callback_data="menu:home", style="danger"))
    bot.send_message(chat_id, "👑 <b>ADMIN PANELİ</b>\nİşlem seç:", reply_markup=kb)


@bot.message_handler(content_types=["document"])
def database_document_handler(message):
    uid = message.from_user.id
    state = user_states.get(uid, {})
    if not is_admin(uid) or state.get("step") != "await_db_restore":
        return
    doc = message.document
    filename = (doc.file_name or "").lower()
    if not filename.endswith((".db", ".sqlite", ".sqlite3")):
        return bot.send_message(message.chat.id, "❌ Yalnızca .db / .sqlite yedek dosyası gönder.")
    if doc.file_size and doc.file_size > 20 * 1024 * 1024:
        return bot.send_message(message.chat.id, "❌ Dosya 20 MB sınırını aşıyor.")

    upload_path = ready_path = None
    try:
        os.makedirs(BASE_DIR, exist_ok=True)
        fd, upload_path = tempfile.mkstemp(prefix="market_restore_upload_", suffix=".db", dir=BASE_DIR)
        with os.fdopen(fd, "wb") as out:
            file_info = bot.get_file(doc.file_id)
            out.write(bot.download_file(file_info.file_path))
            out.flush()
            os.fsync(out.fileno())

        required_columns = {
            "users": {"user_id", "username", "first_name", "refs", "banned", "joined_at", "last_daily", "invited_by"},
            "products": {"id", "name", "price", "active", "created_at"},
            "orders": {"id", "user_id", "product_id", "product_name", "price", "status", "created_at", "completed_at"},
            "promo_codes": {"code", "refs", "max_uses", "uses", "created_at"},
            "promo_uses": {"code", "user_id"},
            "payments": {"charge_id", "user_id", "refs", "stars", "created_at"},
            "transfers": {"id", "sender_id", "receiver_id", "refs", "created_at"},
        }
        with sqlite3.connect(upload_path, timeout=30) as check:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Yedek dosyası bozuk; mevcut veriler değiştirilmedi.")
            tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table, required in required_columns.items():
                if table not in tables:
                    raise ValueError(f"Yedekte '{table}' tablosu bulunamadı.")
                columns = {r[1] for r in check.execute(f"PRAGMA table_info({table})")}
                missing = required - columns
                if missing:
                    raise ValueError(f"'{table}' tablosunda eksik sütunlar var: {', '.join(sorted(missing))}")
            check.execute("""CREATE TABLE IF NOT EXISTS ref_campaign (
                id INTEGER PRIMARY KEY CHECK(id=1), bonus_refs INTEGER NOT NULL DEFAULT 2,
                ends_at INTEGER NOT NULL DEFAULT 0, started_at INTEGER NOT NULL DEFAULT 0)""")
            check.execute("INSERT OR IGNORE INTO ref_campaign(id, bonus_refs, ends_at, started_at) VALUES(1,2,0,0)")
            ucols = {r[1] for r in check.execute("PRAGMA table_info(users)")}
            if "ref_counted" not in ucols:
                check.execute("ALTER TABLE users ADD COLUMN ref_counted INTEGER NOT NULL DEFAULT 0")
            if "ref_leave_penalty_applied" not in ucols:
                check.execute("ALTER TABLE users ADD COLUMN ref_leave_penalty_applied INTEGER NOT NULL DEFAULT 0")
            check.commit()
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Yedek dosyası doğrulama kontrolünden geçmedi.")

        db_dir = os.path.dirname(os.path.abspath(DB_PATH)) or BASE_DIR
        os.makedirs(db_dir, exist_ok=True)
        fd, ready_path = tempfile.mkstemp(prefix="market_restore_ready_", suffix=".db", dir=db_dir)
        os.close(fd)
        shutil.copyfile(upload_path, ready_path)
        with open(ready_path, "rb") as copied:
            os.fsync(copied.fileno())

        previous_backup = backup_database() if os.path.isfile(DB_PATH) else None
        os.replace(ready_path, DB_PATH)
        ready_path = None
        user_states.pop(uid, None)
        reply = ("✅ <b>YEDEK BAŞARIYLA YÜKLENDİ!</b>\n"
                 "Kullanıcılar, REF bakiyeleri, referanslar, ürünler ve siparişler aktarıldı.\n"
                 "Botu durdurup yeniden başlat.")
        if previous_backup:
            reply += "\nÖnceki veritabanının güvenlik yedeği oluşturuldu."
        return bot.send_message(message.chat.id, reply)
    except Exception as exc:
        logging.exception("DB geri yükleme hatası")
        return bot.send_message(message.chat.id,
            f"❌ Yedek yüklenemedi: <code>{str(exc)[:500]}</code>\nMevcut veritabanı değiştirilmedi.")
    finally:
        for path in (upload_path, ready_path):
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    logging.warning("Geçici yedek dosyası silinemedi: %s", path)


@bot.message_handler(func=lambda m: True, content_types=["text"])
def text_router(message):
    uid = message.from_user.id
    text = message.text.strip()

    if not captcha_verified(uid):
        handle_captcha_message(message)
        return

    if uid in user_states:
        handle_state(message)
        return

    if is_banned(uid):
        return bot.send_message(message.chat.id, "⛔ Bota erişimin kapatıldı.")

    if text == "🏠 ANA MENÜ":
        if ensure_access(message):
            send_home(message.chat.id, uid)
        return

    if not ensure_access(message):
        return

    if text == "🛒 MARKET":
        show_market(message.chat.id)
    elif text == "⭐ REF SATIN AL":
        kb = types.InlineKeyboardMarkup()
        kb.add(make_btn("💬 @cihangir_dev İLE İLETİŞİM", url="https://t.me/cihangir_dev", style="success"))
        bot.send_message(message.chat.id, "⭐ <b>REF SATIN ALMA</b>\nREF almak için aşağıdaki butona basıp benimle iletişime geç:", reply_markup=kb)
    elif text == "🔗 REFERANS LİNKİM":
        me = bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{uid}"
        row = get_user(uid)
        bot.send_message(
            message.chat.id,
            f"🔗 <b>Sana özel davet bağlantın:</b>\n<code>{link}</code>\n\n"
            f"Her yeni katılan kişi için <b>+2 REF</b> kazanırsın.\n"
            f"⭐ Mevcut bakiyen: <b>{row['refs']} REF</b>"
        )
    elif text == "👥 DAVETLERİM":
        with db() as con:
            count = con.execute("SELECT COUNT(*) FROM users WHERE invited_by=?", (uid,)).fetchone()[0]
        bot.send_message(message.chat.id, f"👥 Davet ettiğin kişi sayısı: <b>{count}</b>")
    elif text == "🔄 REF TRANSFER":
        user_states[uid] = {"step": "transfer"}
        bot.send_message(message.chat.id, "Alıcının Telegram ID'sini ve miktarı şu şekilde yaz:\n<code>ID MİKTAR</code>\nÖrnek: <code>123456789 5</code>")
    elif text == "🎁 GÜNLÜK ÖDÜL":
        claim_daily(message.chat.id, uid)
    elif text == "🎟 PROMO KOD":
        user_states[uid] = {"step": "promo"}
        bot.send_message(message.chat.id, "Promo kodunu yaz:")
    elif text == "💬 DESTEK":
        if SUPPORT_USERNAME != "DESTEK_KULLANICI_ADI":
            bot.send_message(message.chat.id, "💬 Destek: https://t.me/" + SUPPORT_USERNAME.lstrip("@"))
        else:
            bot.send_message(message.chat.id, "Destek hesabı henüz ayarlanmamış.")
    elif text == "👑 ADMIN PANELİ" and is_admin(uid):
        admin_panel(message.chat.id)
    elif is_admin(uid):
        admin_router(message)
    else:
        bot.send_message(message.chat.id, "Menüden bir işlem seç.")


@bot.callback_query_handler(func=lambda c: c.data.startswith("menu:"))
def menu_callback(call):
    uid = call.from_user.id
    if not require_captcha_callback(call):
        return
    action = call.data.split(":", 1)[1]
    if is_banned(uid):
        return bot.answer_callback_query(call.id, "Bota erişimin kapatıldı.", show_alert=True)
    if not check_channels(uid):
        return bot.answer_callback_query(call.id, "Önce zorunlu kanallara katılmalısın.", show_alert=True)
    bot.answer_callback_query(call.id)
    if action == "home":
        send_home(call.message.chat.id, uid)
    elif action == "market":
        show_market(call.message.chat.id)
    elif action == "buyrefs":
        kb = types.InlineKeyboardMarkup()
        kb.add(make_btn("💬 @cihangir_dev İLE İLETİŞİM", url="https://t.me/cihangir_dev", style="success"))
        bot.send_message(call.message.chat.id, "⭐ <b>REF SATIN ALMA</b>\nREF almak için aşağıdaki butona basıp benimle iletişime geç:", reply_markup=kb)
    elif action == "ref_link":
        me = bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{uid}"
        row = get_user(uid)
        bot.send_message(call.message.chat.id, f"🔗 <b>Sana özel davet bağlantın:</b>\n<code>{link}</code>\n\nHer yeni katılan kişi için <b>+2 REF</b> kazanırsın.\n⭐ Mevcut bakiyen: <b>{row['refs']} REF</b>")
    elif action == "transfer":
        user_states[uid] = {"step": "transfer"}
        bot.send_message(call.message.chat.id, "Alıcının Telegram ID'sini ve miktarı şu şekilde yaz:\n<code>ID MİKTAR</code>\nÖrnek: <code>123456789 5</code>\nİptal: /iptal")
    elif action == "daily":
        claim_daily(call.message.chat.id, uid)
    elif action == "promo":
        user_states[uid] = {"step": "promo"}
        bot.send_message(call.message.chat.id, "Promo kodunu yaz: (iptal: /iptal)")
    elif action == "invites":
        with db() as con:
            count = con.execute("SELECT COUNT(*) FROM users WHERE invited_by=?", (uid,)).fetchone()[0]
        bot.send_message(call.message.chat.id, f"👥 Davet ettiğin kişi sayısı: <b>{count}</b>")
    elif action == "support":
        if SUPPORT_USERNAME != "DESTEK_KULLANICI_ADI":
            bot.send_message(call.message.chat.id, "💬 Destek: https://t.me/" + SUPPORT_USERNAME.lstrip("@"))
        else:
            bot.send_message(call.message.chat.id, "Destek hesabı henüz ayarlanmamış.")
    elif action == "admin" and is_admin(uid):
        admin_panel(call.message.chat.id)
    elif action.startswith("admin"):
        bot.answer_callback_query(call.id, "Yetkin yok.", show_alert=True)
  

@bot.callback_query_handler(func=lambda c: c.data.startswith("admin:"))
def admin_action_callback(call):
    uid = call.from_user.id
    if not require_captcha_callback(call):
        return
    if not is_admin(uid):
        return bot.answer_callback_query(call.id, "Bu işlem yalnızca admin içindir.", show_alert=True)
    action = call.data.split(":", 1)[1]
    prompts = {
        "ban": ("ban", "Banlanacak kullanıcının ID'sini yaz:"),
        "unban": ("unban", "Banı kaldırılacak kullanıcının ID'sini yaz:"),
        "add_product": ("add_product_name", "Ürün adını yaz:"),
        "give_refs": ("give_refs", "Format: ID MİKTAR\nÖrnek: <code>123456789 20</code>"),
        "take_refs": ("take_refs_reason", "📥 <b>REF AL</b>\n\nÖnce REF alma sebebini yaz:\n(Kullanıcıya gösterilecek)\n\nİptal: /iptal"),
        "create_promo": ("create_promo", "Format: <code>KOD REF_MIKTARI KULLANIM_LIMITI</code>\nÖrnek: <code>HOSGELDIN 5 100</code>"),
        "broadcast": ("broadcast", "Tüm kullanıcılara gönderilecek duyuruyu yaz:"),
        "ref_rain": ("ref_rain_bonus", "🌧 <b>REF YAĞMURU</b>\nHer yeni referans için kaç REF verilsin?\nÖrnek: <code>4</code>"),
    }
    if action in prompts:
        step, prompt = prompts[action]
        user_states[uid] = {"step": step}
        bot.answer_callback_query(call.id)
        return bot.send_message(call.message.chat.id, prompt + "\nİptal: /iptal")
    if action == "delete_product":
        with db() as con:
            products = con.execute("SELECT id,name,price FROM products WHERE active=1").fetchall()
        if not products:
            return bot.answer_callback_query(call.id, "Silinecek stok yok.", show_alert=True)
        user_states[uid] = {"step": "delete_product"}
        lines = [f"ID: <code>{p['id']}</code> — {p['name']} ({p['price']} REF)" for p in products]
        bot.answer_callback_query(call.id)
        return bot.send_message(call.message.chat.id, "Silmek istediğin ürünün ID'sini yaz:\n\n" + "\n".join(lines))
    if action == "users":
        with db() as con:
            rows = con.execute("SELECT user_id,username,refs,banned FROM users ORDER BY refs DESC LIMIT 100").fetchall()
            total = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        lines = [f"<code>{r['user_id']}</code> @{r['username'] or '-'} — {r['refs']} REF {'🚫' if r['banned'] else ''}" for r in rows]
        bot.answer_callback_query(call.id)
        return bot.send_message(call.message.chat.id, f"👥 Toplam kullanıcı: <b>{total}</b>\n\n" + ("\n".join(lines) if lines else "Kullanıcı yok."))
    if action == "ref_rain_stop":
        with db() as con:
            con.execute("UPDATE ref_campaign SET ends_at=0 WHERE id=1")
        bot.answer_callback_query(call.id, "REF yağmuru durduruldu.")
        return bot.send_message(call.message.chat.id, "🛑 <b>REF YAĞMURU DURDURULDU.</b> Yeni referanslar standart +2 REF kazandıracak.")
    if action == "restore":
        user_states[uid] = {"step": "await_db_restore"}
        bot.answer_callback_query(call.id)
        return bot.send_message(call.message.chat.id,
            "📥 <b>YEDEK YÜKLEME</b>\nEski bottan aldığın .db dosyasını gönder.\n"
            "Yedek doğrulanmadan mevcut veritabanı değiştirilmez. İptal: /iptal")
    if action == "backup":
        bot.answer_callback_query(call.id, "Yedek hazırlanıyor...")
        try:
            saved = backup_database()
            if not saved:
                return bot.send_message(call.message.chat.id, "Henüz veritabanı dosyası bulunamadı.")
            with open(saved, "rb") as backup_file:
                return bot.send_document(call.message.chat.id, backup_file,
                    caption="💾 <b>LEGAL MARKET VERİTABANI YEDEĞİ</b>\n"
                            "Kullanıcılar, REF bakiyeleri, referanslar, ürünler ve siparişler.")
        except Exception as exc:
            logging.exception("Manuel DB yedeği hatası")
            return bot.send_message(call.message.chat.id, f"❌ Yedek gönderilemedi: <code>{str(exc)[:300]}</code>")
    if action == "stats":
        with db() as con:
            users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            refs = con.execute("SELECT COALESCE(SUM(refs),0) FROM users").fetchone()[0]
            orders = con.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            pending = con.execute("SELECT COUNT(*) FROM orders WHERE status='Bekliyor'").fetchone()[0]
        bot.answer_callback_query(call.id)
        return bot.send_message(call.message.chat.id, f"📊 <b>İSTATİSTİK</b>\nKullanıcı: {users}\nToplam REF: {refs}\nSipariş: {orders}\nBekleyen sipariş: {pending}")
    bot.answer_callback_query(call.id, "Bilinmeyen işlem.", show_alert=True)


def claim_daily(chat_id, uid):
    now = int(time.time())
    with db() as con:
        row = con.execute("SELECT last_daily FROM users WHERE user_id=?", (uid,)).fetchone()
        if not row:
            return bot.send_message(chat_id, "Önce /start komutuyla botu başlatmalısın.")
        if now - row["last_daily"] < 86400:
            remaining = 86400 - (now - row["last_daily"])
            hours, rem = divmod(remaining, 3600)
            minutes = rem // 60
            return bot.send_message(chat_id, f"⏳ Günlük ödülünü zaten aldın.\nKalan süre: {hours} saat {minutes} dakika.")
        con.execute("UPDATE users SET refs=refs+1,last_daily=? WHERE user_id=?", (now, uid))
    bot.send_message(chat_id, "🎁 Günlük ödülün verildi: <b>+1 REF</b>")


def show_market(chat_id):
    with db() as con:
        products = con.execute("SELECT * FROM products WHERE active=1 ORDER BY id DESC").fetchall()
    if not products:
        return bot.send_message(chat_id, "📦 Şu anda markette stok bulunmuyor.")
    kb = types.InlineKeyboardMarkup(row_width=1)
    for p in products:
        kb.add(make_btn(
            f"📦 {p['name']} — {p['price']} REF",
            callback_data=f"buy_product:{p['id']}", style="success"
        ))
    bot.send_message(chat_id, "🛒 <b>MARKET STOKLARI</b>\nSatın almak istediğin ürünü seç:", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("buy_product:"))
def buy_product(call):
    uid = call.from_user.id
    if not require_captcha_callback(call):
        return
    if is_banned(uid) or not check_channels(uid):
        return bot.answer_callback_query(call.id, "Erişim veya kanal doğrulaması gerekli.", show_alert=True)
    pid = int(call.data.split(":")[1])
    with db() as con:
        product = con.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
        user = con.execute("SELECT refs FROM users WHERE user_id=?", (uid,)).fetchone()
        if not product or not user:
            return bot.answer_callback_query(call.id, "Ürün bulunamadı.", show_alert=True)
        if user["refs"] < product["price"]:
            return bot.answer_callback_query(call.id, "Yeterli REF bakiyen yok.", show_alert=True)
        con.execute("UPDATE users SET refs=refs-? WHERE user_id=?", (product["price"], uid))
        cur = con.execute(
            "INSERT INTO orders(user_id,product_id,product_name,price,created_at) VALUES(?,?,?,?,?)",
            (uid, pid, product["name"], product["price"], int(time.time()))
        )
        order_id = cur.lastrowid
    bot.answer_callback_query(call.id, "Sipariş oluşturuldu!")
    bot.send_message(call.message.chat.id, f"✅ Siparişin alındı.\nSipariş No: <code>#{order_id}</code>\nTeslimat için bekleyebilirsin.")
    try:
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.row(
            make_btn("✅ ONAYLA", callback_data=f"approve_order:{order_id}", style="success"),
            make_btn("❌ REDDET", callback_data=f"reject_order:{order_id}", style="danger")
        )
        bot.send_message(
            LOG_CHANNEL,
            f"🛒 <b>YENİ SİPARİŞ</b>\n\n"
            f"📦 Ürün: <b>{product['name']}</b>\n"
            f"🧾 Sipariş: <code>#{order_id}</code>\n"
            f"👤 Kullanıcı: <a href='tg://user?id={uid}'>profil</a>\n"
            f"🆔 ID: <code>{uid}</code>\n"
            f"⭐ Ödenen: <b>{product['price']} REF</b>\n"
            f"🕒 Tarih: {datetime.now().strftime('%d.%m.%Y %H:%M:%S')}",
            reply_markup=kb
        )
    except Exception as exc:
        logging.exception("LOG kanalına sipariş gönderilemedi: %s", exc)
        bot.send_message(uid, "⚠️ Sipariş kaydedildi ancak LOG kanalına iletilemedi. Lütfen destekle iletişime geç.")


@bot.callback_query_handler(func=lambda c: c.data.startswith("approve_order:"))
def approve_order(call):
    if not require_captcha_callback(call):
        return
    if not is_admin(call.from_user.id):
        return bot.answer_callback_query(call.id, "Bu işlem yalnızca admin içindir.", show_alert=True)
    oid = int(call.data.split(":", 1)[1])
    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not order:
            return bot.answer_callback_query(call.id, "Sipariş bulunamadı.", show_alert=True)
        if order["status"] != "Bekliyor":
            return bot.answer_callback_query(call.id, f"Sipariş durumu: {order['status']}", show_alert=True)
        con.execute("UPDATE orders SET status='Onaylandı' WHERE id=?", (oid,))
    kb = types.InlineKeyboardMarkup()
    kb.add(make_btn("📦 TAMAMLANDI — ÜRÜN VERİLDİ", callback_data=f"complete_order:{oid}", style="success"))
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=kb)
    except Exception:
        pass
    try:
        bot.send_message(order["user_id"], f"✅ Siparişin onaylandı!\nSipariş No: <code>#{oid}</code>\nÜrün: <b>{order['product_name']}</b>\nTeslimat için hazırlanıyor.")
    except Exception:
        pass
    bot.answer_callback_query(call.id, "Sipariş onaylandı. Ürün verildiğinde TAMAMLANDI'ya bas.")
    bot.send_message(call.message.chat.id, f"✅ Sipariş #{oid} onaylandı. Ürün teslim edilince TAMAMLANDI butonuna bas.")


@bot.callback_query_handler(func=lambda c: c.data.startswith("reject_order:"))
def reject_order(call):
    if not require_captcha_callback(call):
        return
    if not is_admin(call.from_user.id):
        return bot.answer_callback_query(call.id, "Bu işlem yalnızca admin içindir.", show_alert=True)
    oid = int(call.data.split(":", 1)[1])
    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not order:
            return bot.answer_callback_query(call.id, "Sipariş bulunamadı.", show_alert=True)
        if order["status"] != "Bekliyor":
            return bot.answer_callback_query(call.id, f"Sipariş durumu: {order['status']}", show_alert=True)
        con.execute("UPDATE orders SET status='Reddedildi' WHERE id=?", (oid,))
        con.execute("UPDATE users SET refs=refs+? WHERE user_id=?", (order["price"], order["user_id"]))
    try:
        bot.send_message(order["user_id"], f"❌ Siparişin reddedildi.\nSipariş No: <code>#{oid}</code>\nÜcretin olan <b>{order['price']} REF</b> bakiyene iade edildi.")
    except Exception:
        pass
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
    except Exception:
        pass
    bot.answer_callback_query(call.id, "Sipariş reddedildi, REF iade edildi.")
    bot.send_message(call.message.chat.id, f"❌ Sipariş #{oid} reddedildi. {order['price']} REF kullanıcıya iade edildi.")


@bot.callback_query_handler(func=lambda c: c.data.startswith("complete_order:"))
def complete_order(call):
    if not require_captcha_callback(call):
        return
    if not is_admin(call.from_user.id):
        return bot.answer_callback_query(call.id, "Bu işlem yalnızca admin içindir.", show_alert=True)
    oid = int(call.data.split(":")[1])
    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not order:
            return bot.answer_callback_query(call.id, "Sipariş bulunamadı.", show_alert=True)
        if order["status"] == "Tamamlandı":
            return bot.answer_callback_query(call.id, "Bu sipariş zaten tamamlandı.", show_alert=True)
        if order["status"] != "Onaylandı":
            return bot.answer_callback_query(call.id, "Önce siparişi ONAYLA.", show_alert=True)
        con.execute("UPDATE orders SET status='Tamamlandı',completed_at=? WHERE id=?", (int(time.time()), oid))
    try:
        bot.send_message(order["user_id"], f"✅ <b>Siparişin tamamlandı!</b>\nSipariş No: <code>#{oid}</code>\nÜrün: {order['product_name']}")
    except Exception:
        pass
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
    except Exception:
        pass
    bot.answer_callback_query(call.id, "Sipariş tamamlandı.")
    bot.send_message(call.message.chat.id, f"✅ Sipariş #{oid} tamamlandı olarak işaretlendi.")
    

def handle_state(message):
    uid = message.from_user.id
    state = user_states.get(uid, {})
    step = state.get("step")
    value = message.text.strip()

    if value.lower() in ("/iptal", "iptal"):
        user_states.pop(uid, None)
        return bot.send_message(message.chat.id, "İşlem iptal edildi.", reply_markup=main_keyboard(uid))

    if step == "ref_rain_bonus":
        try:
            bonus = int(value)
            if bonus < 1 or bonus > 100000:
                raise ValueError
        except ValueError:
            return bot.send_message(message.chat.id, "1 ile 100000 arasında pozitif REF miktarı yaz.")
        state["bonus_refs"] = bonus
        state["step"] = "ref_rain_hours"
        return bot.send_message(message.chat.id, "⏰ REF yağmuru kaç saat sürsün?\nÖrnek: <code>2</code>")

    elif step == "ref_rain_hours":
        try:
            hours = float(value.replace(",", "."))
            if hours <= 0 or hours > 720:
                raise ValueError
        except ValueError:
            return bot.send_message(message.chat.id, "0 ile 720 saat arasında süre yaz. Örnek: <code>2</code>")
        bonus = int(state.get("bonus_refs", 0))
        now = int(time.time())
        ends_at = int(now + hours * 3600)
        with db() as con:
            con.execute("UPDATE ref_campaign SET bonus_refs=?, ends_at=?, started_at=? WHERE id=1",
                        (bonus, ends_at, now))
            notify_ids = [r["user_id"] for r in con.execute(
                "SELECT user_id FROM users WHERE banned=0"
            ).fetchall()]
        user_states.pop(uid, None)
        until = datetime.fromtimestamp(ends_at).strftime("%d.%m.%Y %H:%M")
        announcement = ("🌧 <b>REF YAĞMURU BAŞLADI!</b>\n\n"
                        f"🎁 Kampanya boyunca her yeni başarılı referans için <b>+{bonus} REF</b>!\n"
                        f"⏰ Bitiş zamanı: <b>{until}</b>\n"
                        "🔗 Referans bağlantını paylaş ve bonus kazan!")
        sent = 0
        for target in notify_ids:
            try:
                bot.send_message(target, announcement)
                sent += 1
            except Exception:
                pass
        return bot.send_message(message.chat.id,
            f"✅ <b>REF YAĞMURU AKTİF!</b>\nHer referans: +{bonus} REF\n"
            f"Süre: {hours:g} saat\nBitiş: {until}\nBildirim: {sent}/{len(notify_ids)} kullanıcı.")

    elif step == "buy_refs":
        try:
            qty = int(value)
            if qty < 1 or qty > 100000:
                raise ValueError
        except ValueError:
            return bot.send_message(message.chat.id, "Geçerli bir REF miktarı yaz. İptal için /iptal.")
        stars = stars_price(qty)
        user_states.pop(uid, None)
        prices = [types.LabeledPrice(label=f"{qty} REF", amount=stars)]
        bot.send_invoice(
            message.chat.id,
            title=f"{qty} REF satın al",
            description=f"Market hesabına {qty} REF yüklenecek.",
            invoice_payload=f"refbuy:{uid}:{qty}",
            provider_token="",
            currency="XTR",
            prices=prices
        )

    elif step == "transfer":
        parts = value.split()
        if len(parts) != 2 or not all(x.isdigit() for x in parts):
            return bot.send_message(message.chat.id, "Format hatalı. Örnek: <code>123456789 5</code>")
        target, qty = map(int, parts)
        if target == uid or qty < 1:
            return bot.send_message(message.chat.id, "Kendine transfer yapamazsın. Miktar en az 1 olmalı.")
        with db() as con:
            sender = con.execute("SELECT refs FROM users WHERE user_id=?", (uid,)).fetchone()
            receiver = con.execute("SELECT user_id FROM users WHERE user_id=?", (target,)).fetchone()
            if not receiver:
                return bot.send_message(message.chat.id, "Alıcı botu başlatmamış.")
            if sender["refs"] < qty:
                return bot.send_message(message.chat.id, "Yeterli REF bakiyen yok.")
            con.execute("UPDATE users SET refs=refs-? WHERE user_id=?", (qty, uid))
            con.execute("UPDATE users SET refs=refs+? WHERE user_id=?", (qty, target))
            con.execute("INSERT INTO transfers(sender_id,receiver_id,refs,created_at) VALUES(?,?,?,?)",
                        (uid, target, qty, int(time.time())))
        user_states.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ <b>{qty} REF</b> başarıyla transfer edildi.")
        try:
            bot.send_message(target, f"🎉 Sana <b>{qty} REF</b> transfer edildi.")
        except Exception:
            pass

    elif step == "promo":
        code = value.upper()
        with db() as con:
            promo = con.execute("SELECT * FROM promo_codes WHERE code=?", (code,)).fetchone()
            used = con.execute("SELECT 1 FROM promo_uses WHERE code=? AND user_id=?", (code, uid)).fetchone()
            if not promo:
                return bot.send_message(message.chat.id, "❌ Promo kod bulunamadı.")
            if used:
                return bot.send_message(message.chat.id, "❌ Bu kodu daha önce kullandın.")
            if promo["uses"] >= promo["max_uses"]:
                return bot.send_message(message.chat.id, "❌ Promo kod kullanım limiti doldu.")
            con.execute("INSERT INTO promo_uses(code,user_id) VALUES(?,?)", (code, uid))
            con.execute("UPDATE promo_codes SET uses=uses+1 WHERE code=?", (code,))
            con.execute("UPDATE users SET refs=refs+? WHERE user_id=?", (promo["refs"], uid))
        user_states.pop(uid, None)
        bot.send_message(message.chat.id, f"🎉 Promo kod başarılı! <b>+{promo['refs']} REF</b> kazandın.")

    elif step == "add_product_name":
        state["name"] = value[:80]
        state["step"] = "add_product_price"
        bot.send_message(message.chat.id, "Ürünün REF fiyatını yaz:")

    elif step == "add_product_price":
        try:
            price = int(value)
            if price < 1:
                raise ValueError
        except ValueError:
            return bot.send_message(message.chat.id, "Fiyat pozitif bir tam sayı olmalı.")
        with db() as con:
            con.execute("INSERT INTO products(name,price,created_at) VALUES(?,?,?)",
                        (state["name"], price, int(time.time())))
        user_states.pop(uid, None)
        bot.send_message(message.chat.id, f"✅ <b>{state['name']}</b> markete eklendi. Fiyat: {price} REF.")
        with db() as con:
            notify_ids = [r["user_id"] for r in con.execute("SELECT user_id FROM users WHERE banned=0").fetchall()]
        announcement = (f"🆕 <b>MARKETE YENİ ÜRÜN EKLENDİ!</b>\n\n"
                        f"📦 Ürün: <b>{state['name']}</b>\n"
                        f"⭐ Fiyat: <b>{price} REF</b>\n\n"
                        "🛒 Satın almak için market bölümüne göz atabilirsin.")
        sent = 0
        for target in notify_ids:
            try:
                bot.send_message(target, announcement)
                sent += 1
            except Exception:
                pass
        bot.send_message(message.chat.id, f"📢 Yeni stok bildirimi gönderildi: {sent}/{len(notify_ids)} kullanıcı.")

    elif step == "delete_product":
        try:
            pid = int(value)
        except ValueError:
            return bot.send_message(message.chat.id, "Silmek için ürün ID'sini yaz.")
        with db() as con:
            cur = con.execute("UPDATE products SET active=0 WHERE id=? AND active=1", (pid,))
        user_states.pop(uid, None)
        bot.send_message(message.chat.id, "✅ Ürün silindi." if cur.rowcount else "Ürün bulunamadı.")

    elif step == "take_refs_reason":
        reason = value[:200]
        state["take_refs_reason"] = reason
        state["step"] = "take_refs_target"
        return bot.send_message(
            message.chat.id,
            "📥 <b>REF AL</b>\n"
            f"📝 Sebep: <b>{reason}</b>\n\n"
            "Şimdi kimden ve ne kadar REF alınacağını yaz:\n"
            "Format: <code>ID MİKTAR</code>\n"
            "Örnek: <code>123456789 20</code>\n"
            "İptal: /iptal"
        )

    elif step == "take_refs_target":
        parts = value.split()
        if len(parts) != 2 or not all(x.isdigit() for x in parts):
            return bot.send_message(message.chat.id, "Format: <code>ID MİKTAR</code>\nÖrnek: <code>123456789 20</code>")
        target, amount = map(int, parts)
        if amount < 1:
            return bot.send_message(message.chat.id, "Miktar en az 1 olmalı.")
        if target == uid:
            return bot.send_message(message.chat.id, "Kendinden REF alamazsın.")
        reason = state.get("take_refs_reason", "")
        remaining_refs = 0
        with db() as con:
            exists = con.execute("SELECT refs, banned FROM users WHERE user_id=?", (target,)).fetchone()
            if not exists:
                return bot.send_message(message.chat.id, "Kullanıcı veritabanında bulunamadı.")
            if exists["banned"]:
                return bot.send_message(message.chat.id, "Bu kullanıcı banlıdır, REF alınamaz.")
            if exists["refs"] < amount:
                return bot.send_message(
                    message.chat.id,
                    f"❌ Kullanıcının yeterli REF'i yok.\nMevcut: <b>{exists['refs']} REF</b>"
                )
            con.execute("UPDATE users SET refs=refs-? WHERE user_id=?", (amount, target))
            con.execute("UPDATE users SET refs=refs+? WHERE user_id=?", (amount, uid))
            con.execute(
                "INSERT INTO transfers(sender_id,receiver_id,refs,created_at) VALUES(?,?,?,?)",
                (target, uid, amount, int(time.time()))
            )
            remaining_refs = exists["refs"] - amount
        user_states.pop(uid, None)

        bot.send_message(
            message.chat.id,
            "✅ <b>REF ALINDI</b>\n"
            f"👤 Kimden: <code>{target}</code>\n"
            f"⭐ Miktar: <b>{amount} REF</b>\n"
            f"📝 Sebep: <b>{reason}</b>\n\n"
            "Kullanıcıya bilgi mesajı gönderildi."
        )

        try:
            bot.send_message(
                target,
                "ℹ️ <b>REF BİLDİRİMİ</b>\n"
                f"Hesabından <b>{amount} REF</b> admin tarafından alındı.\n"
                f"📝 Sebep: <b>{reason}</b>\n\n"
                f"⭐ Kalan bakiye: <b>{remaining_refs} REF</b>"
            )
        except Exception:
            logging.warning("REF alma bildirimi gönderilemedi: %s", target)

    elif step in ("ban", "unban", "give_refs"):
        try:
            parts = value.split()
            target = int(parts[0])
            amount = int(parts[1]) if len(parts) > 1 else None
        except (ValueError, IndexError):
            return bot.send_message(message.chat.id, "Geçerli kullanıcı ID'si yaz.")
        with db() as con:
            exists = con.execute("SELECT user_id FROM users WHERE user_id=?", (target,)).fetchone()
            if not exists:
                return bot.send_message(message.chat.id, "Kullanıcı veritabanında bulunamadı.")
            if step == "ban":
                con.execute("UPDATE users SET banned=1 WHERE user_id=?", (target,))
            elif step == "unban":
                con.execute("UPDATE users SET banned=0 WHERE user_id=?", (target,))
            else:
                if amount is None or amount < 1:
                    return bot.send_message(message.chat.id, "Format: ID MİKTAR")
                con.execute("UPDATE users SET refs=refs+? WHERE user_id=?", (amount, target))
        user_states.pop(uid, None)
        if step == "ban":
            bot.send_message(message.chat.id, "🚫 Kullanıcı banlandı.")
            try:
                bot.send_message(target, "⛔ Bota erişimin kapatıldı.")
            except Exception:
                pass
        elif step == "unban":
            bot.send_message(message.chat.id, "🔓 Kullanıcının banı kaldırıldı.")
            try:
                bot.send_message(target, "✅ Bota erişimin yeniden açıldı.")
            except Exception:
                pass
        else:
            bot.send_message(message.chat.id, f"✅ {target} ID'li kullanıcıya {amount} REF verildi.")
            try:
                bot.send_message(target, f"🎁 Admin tarafından hesabına {amount} REF eklendi.")
            except Exception:
                pass

    elif step == "create_promo":
        parts = value.split()
        if len(parts) != 3:
            return bot.send_message(message.chat.id, "Format: KOD REF_MIKTARI KULLANIM_LIMITI\nÖrnek: HOSGELDIN 5 100")
        code = parts[0].upper()
        try:
            refs, limit = int(parts[1]), int(parts[2])
            if refs < 1 or limit < 1:
                raise ValueError
        except ValueError:
            return bot.send_message(message.chat.id, "REF ve kullanım limiti pozitif sayı olmalı.")
        try:
            with db() as con:
                con.execute("INSERT INTO promo_codes(code,refs,max_uses,created_at) VALUES(?,?,?,?)",
                            (code, refs, limit, int(time.time())))
            user_states.pop(uid, None)
            bot.send_message(message.chat.id, f"✅ Promo oluşturuldu: <code>{code}</code>\n{refs} REF / {limit} kullanım")
        except sqlite3.IntegrityError:
            bot.send_message(message.chat.id, "Bu promo kod zaten mevcut.")

    elif step == "broadcast":
        user_states.pop(uid, None)
        with db() as con:
            ids = [r["user_id"] for r in con.execute("SELECT user_id FROM users WHERE banned=0").fetchall()]
        sent = 0
        for target in ids:
            try:
                bot.send_message(target, "📢 <b>DUYURU</b>\n\n" + value)
                sent += 1
            except Exception:
                pass
        bot.send_message(message.chat.id, f"✅ Duyuru tamamlandı. Gönderilen: {sent}/{len(ids)}")
    else:
        user_states.pop(uid, None)
        bot.send_message(message.chat.id, "İşlem sıfırlandı.")


def admin_router(message):
    uid = message.from_user.id
    text = message.text.strip()
    if text == "🚫 BAN":
        user_states[uid] = {"step": "ban"}
        bot.send_message(message.chat.id, "Banlanacak kullanıcının ID'sini yaz:")
    elif text == "🔓 BAN AÇ":
        user_states[uid] = {"step": "unban"}
        bot.send_message(message.chat.id, "Banı kaldırılacak kullanıcının ID'sini yaz:")
    elif text == "📦 STOK EKLE":
        user_states[uid] = {"step": "add_product_name"}
        bot.send_message(message.chat.id, "Ürün adını yaz:")
    elif text == "🗑 STOK SİL":
        with db() as con:
            products = con.execute("SELECT id,name,price FROM products WHERE active=1").fetchall()
        if not products:
            return bot.send_message(message.chat.id, "Silinecek stok yok.")
        lines = [f"ID: <code>{p['id']}</code> — {p['name']} ({p['price']} REF)" for p in products]
        user_states[uid] = {"step": "delete_product"}
        bot.send_message(message.chat.id, "Silmek istediğin ürünün ID'sini yaz:\n\n" + "\n".join(lines))
    elif text == "⭐ REF VER":
        user_states[uid] = {"step": "give_refs"}
        bot.send_message(message.chat.id, "Format: ID MİKTAR\nÖrnek: <code>123456789 20</code>")
    elif text == "📥 REF AL":
        user_states[uid] = {"step": "take_refs_reason"}
        bot.send_message(
            message.chat.id,
            "📥 <b>REF AL</b>\n\nÖnce REF alma sebebini yaz:\n"
            "(Kullanıcıya gösterilecek)\n\nİptal: /iptal"
        )
    elif text == "👥 KULLANICILAR":
        with db() as con:
            rows = con.execute("SELECT user_id,username,refs,banned FROM users ORDER BY refs DESC LIMIT 100").fetchall()
            total = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        lines = [f"<code>{r['user_id']}</code> @{r['username'] or '-'} — {r['refs']} REF {'🚫' if r['banned'] else ''}" for r in rows]
        bot.send_message(message.chat.id, f"👥 Toplam kullanıcı: <b>{total}</b>\n\n" + ("\n".join(lines) if lines else "Kullanıcı yok."))
    elif text == "🎟 PROMO OLUŞTUR":
        user_states[uid] = {"step": "create_promo"}
        bot.send_message(message.chat.id, "Şu formatta yaz:\n<code>KOD REF_MIKTARI KULLANIM_LIMITI</code>\nÖrnek: <code>HOSGELDIN 5 100</code>")
    elif text == "📢 DUYURU":
        user_states[uid] = {"step": "broadcast"}
        bot.send_message(message.chat.id, "Tüm kullanıcılara gönderilecek duyuruyu yaz:")
    elif text == "📊 İSTATİSTİK":
        with db() as con:
            users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            refs = con.execute("SELECT COALESCE(SUM(refs),0) FROM users").fetchone()[0]
            orders = con.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            pending = con.execute("SELECT COUNT(*) FROM orders WHERE status='Bekliyor'").fetchone()[0]
        bot.send_message(message.chat.id, f"📊 <b>İSTATİSTİK</b>\nKullanıcı: {users}\nToplam REF: {refs}\nSipariş: {orders}\nBekleyen sipariş: {pending}")
    else:
        bot.send_message(message.chat.id, "Admin panelinden bir işlem seç.")


@bot.pre_checkout_query_handler(func=lambda q: True)
def pre_checkout(pre_checkout_query):
    if not captcha_verified(pre_checkout_query.from_user.id):
        try:
            bot.answer_pre_checkout_query(pre_checkout_query.id, ok=False, error_message="Önce CAPTCHA doğrulamasını tamamlayın.")
        except Exception:
            logging.exception("CAPTCHA ödeme kontrolü başarısız")
        return
    try:
        bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)
    except Exception as exc:
        logging.exception("Ödeme ön kontrol hatası: %s", exc)


@bot.message_handler(content_types=["successful_payment"])
def successful_payment(message):
    if not captcha_verified(message.from_user.id):
        logging.warning("CAPTCHA doğrulaması olmayan ödeme bildirimi: %s", message.from_user.id)
        return
    payment = message.successful_payment
    payload = payment.invoice_payload.split(":")
    if len(payload) != 3 or payload[0] != "refbuy":
        return
    try:
        uid, qty = int(payload[1]), int(payload[2])
    except ValueError:
        return
    if uid != message.from_user.id:
        return
    with db() as con:
        exists = con.execute("SELECT charge_id FROM payments WHERE charge_id=?",
                             (payment.telegram_payment_charge_id,)).fetchone()
        if exists:
            return
        con.execute("INSERT INTO payments(charge_id,user_id,refs,stars,created_at) VALUES(?,?,?,?,?)",
                    (payment.telegram_payment_charge_id, uid, qty, payment.total_amount, int(time.time())))
        con.execute("UPDATE users SET refs=refs+? WHERE user_id=?", (qty, uid))
    bot.send_message(message.chat.id, f"⭐ Ödeme başarılı!\nHesabına <b>{qty} REF</b> eklendi.")

    owner_notice = (
        "⭐ <b>Yeni Stars ödemesi alındı</b>\n"
        f"Kullanıcı: <code>{uid}</code>\n"
        f"Alınan REF: <b>{qty}</b>\n"
        f"Ödeme: <b>{payment.total_amount} ⭐</b>\n"
        f"Telegram işlem ID: <code>{payment.telegram_payment_charge_id}</code>"
    )
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(admin_id, owner_notice)
        except Exception as exc:
            logging.warning("Yöneticiye ödeme bildirimi gönderilemedi (%s): %s", admin_id, exc)


if __name__ == "__main__":
    init_db()
    logging.info("MARKET BOT çalışıyor...")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30, allowed_updates=["message", "callback_query", "chat_member", "pre_checkout_query"])