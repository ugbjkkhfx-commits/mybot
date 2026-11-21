import os
import re
import json
import time
import shutil
import asyncio
import logging
import tempfile
import zipfile
import queue
import threading
import secrets
import sys
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from dotenv import load_dotenv
from telegram import (
    Update, InlineKeyboardButton as TelegramInlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardRemove, BotCommand
)
from telegram.error import TelegramError
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)


def InlineKeyboardButton(text, **kwargs):
    """Create a colored Telegram button when the installed PTB version supports it.

    Existing button labels, callbacks, URLs, and row order are preserved.
    """
    callback = str(kwargs.get("callback_data", "") or "")
    if "style" not in kwargs:
        danger_words = ("cancel", "delete", "remove", "block", "clear")
        success_words = ("batch", "continue", "check_sub", "sub_test", "confirm")
        if any(word in callback for word in danger_words):
            kwargs["style"] = "danger"
        elif any(word in callback for word in success_words):
            kwargs["style"] = "success"
        else:
            kwargs["style"] = "primary"
    try:
        return TelegramInlineKeyboardButton(text=text, **kwargs)
    except TypeError:
        # Older python-telegram-bot versions do not know the style argument.
        kwargs.pop("style", None)
        return TelegramInlineKeyboardButton(text=text, **kwargs)

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
try:
    OWNER_ID = int(os.getenv("OWNER_ID", "0"))
except ValueError:
    OWNER_ID = 0

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
LOGS = BASE / "logs"
BACKUPS = DATA / "backups"
for folder in (DATA, LOGS, BACKUPS):
    folder.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler(LOGS / "bot.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

FILES = {
    "users": DATA / "users.json",
    "settings": DATA / "settings.json",
    "mods": DATA / "mods.json",
    "platforms": DATA / "platforms.json",
    "stats": DATA / "stats.json",
    "content": DATA / "content.json",
    "account_sessions": DATA / "account_sessions.json",
    "required_channels": DATA / "required_channels.json",
    "archive_channels": DATA / "archive_channels.json",
    "operations": DATA / "operations.json",
}

DEFAULTS = {
    "users": {},
    "settings": {
        "max_batch": 200, "max_size_mb": 49, "quality": "720",
        "welcome": "أهلاً بك في بوت تحميل من السوشيال ميديا 🌐",
        "bot_name": "تحميل من السوشيال ميديا", "maintenance": False,
        "allow_users": True, "show_progress": True,
        "force_sub_enabled": False, "force_sub_text": "للاستخدام، اشترك في القنوات التالية ثم اضغط تحقق من الاشتراك."
    },
    "mods": [],
    "platforms": {
        "youtube": True, "tiktok": True, "instagram": True,
        "facebook": True, "twitter": True, "other": True
    },
    "stats": {"downloads": 0, "failed": 0, "started": 0},
    "content": {"welcome": "حياك الله في بوت تحميل من السوشيال ميديا ❤️", "announcement": ""},
    "account_sessions": {},
    "required_channels": [],
    "archive_channels": {"fetch": "", "download": ""},
    "operations": {}
}

TEXTS = {
    "ar": {
        "welcome": "أهلاً بك في بوت تحميل من السوشيال ميديا 🌐",
        "hello": "حياك الله يا {name} ❤️",
        "send": "أرسل رابط فيديو أو اختر الخدمة من الأزرار.",
        "batch": "📥 تحميل دفعة واحدة", "account": "👤 جلب محتوى الحساب",
        "settings": "⚙️ الإعدادات", "owner": "👑 إعدادات المالك",
        "language": "🌍 اختر اللغة:", "home": "🏠 الرئيسية",
        "choose": "اختر الخدمة:", "batch_hint": "أرسل حتى 200 رابط في رسالة واحدة.",
        "account_hint": "أرسل رابط الحساب العام.",
        "busy": "⏳ لديك عملية تحميل جارية، انتظر انتهاءها.",
        "no_link": "أرسل رابطًا صحيحًا.", "failed": "❌ تعذر تحميل الرابط.",
        "maintenance": "🔧 البوت في وضع الصيانة. حاول لاحقًا.",
        "unauthorized": "غير مصرح لك."
    },
    "en": {
        "welcome": "Welcome to Social Media Downloader 🌐",
        "hello": "Welcome {name} ❤️", "send": "Send a video link or choose a service.",
        "batch": "📥 Batch download", "account": "👤 Download account content",
        "settings": "⚙️ Settings", "owner": "👑 Owner panel",
        "language": "🌍 Choose your language:", "home": "🏠 Home",
        "choose": "Choose a service:", "batch_hint": "Send up to 200 links in one message.",
        "account_hint": "Send a public account URL.", "busy": "⏳ A task is already running.",
        "no_link": "Please send a valid link.", "failed": "❌ Download failed.",
        "maintenance": "🔧 Bot is under maintenance.", "unauthorized": "Not authorized."
    },
    "fr": {
        "welcome": "Bienvenue sur Social Media Downloader 🌐",
        "hello": "Bienvenue {name} ❤️", "send": "Envoyez un lien vidéo ou choisissez un service.",
        "batch": "📥 Téléchargement groupé", "account": "👤 Contenu du compte",
        "settings": "⚙️ Paramètres", "owner": "👑 Panneau propriétaire",
        "language": "🌍 Choisissez la langue :", "home": "🏠 Accueil",
        "choose": "Choisissez un service :", "batch_hint": "Envoyez jusqu'à 200 liens.",
        "account_hint": "Envoyez le lien du compte.", "busy": "⏳ Un téléchargement est en cours.",
        "no_link": "Envoyez un lien valide.", "failed": "❌ Échec du téléchargement.",
        "maintenance": "🔧 Maintenance en cours.", "unauthorized": "Accès refusé."
    },
    "zh": {
        "welcome": "欢迎使用社交媒体下载器 🌐", "hello": "欢迎你 {name} ❤️",
        "send": "发送视频链接或选择服务。", "batch": "📥 批量下载",
        "account": "👤 下载账号内容", "settings": "⚙️ 设置",
        "owner": "👑 管理员面板", "language": "🌍 选择语言：",
        "home": "🏠 首页", "choose": "请选择服务：",
        "batch_hint": "最多发送 200 个链接。", "account_hint": "请发送公开账号链接。",
        "busy": "⏳ 下载正在进行中。", "no_link": "请发送有效链接。",
        "failed": "❌ 下载失败。", "maintenance": "🔧 系统维护中。",
        "unauthorized": "无权访问。"
    }
}

# In-memory task controls. Persistent progress is stored in account_sessions/operations.
active_downloads = set()
cancel_events = {}
quality_prompts = {}
running_tasks = {}
user_locks = {}
data_lock = threading.RLock()


def read_json(name):
    path = FILES[name]
    with data_lock:
        if not path.exists():
            write_json(name, DEFAULTS[name])
        try:
            with path.open("r", encoding="utf-8") as f:
                value = json.load(f)
            default = DEFAULTS[name]
            if isinstance(value, dict) and isinstance(default, dict):
                merged = default.copy()
                merged.update(value)
                return merged
            return value
        except Exception:
            logger.exception("Cannot read %s", name)
            # Keep the damaged original for recovery; do not overwrite it.
            broken = path.with_name(path.name + f".corrupt_{int(time.time())}")
            try:
                shutil.copy2(path, broken)
            except OSError:
                pass
            return DEFAULTS[name].copy() if isinstance(DEFAULTS[name], dict) else DEFAULTS[name]


def write_json(name, data):
    path = FILES[name]
    temp = path.with_suffix(path.suffix + ".tmp")
    with data_lock:
        with temp.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)


def backup_data():
    stamp = time.strftime("%Y%m%d_%H%M%S")
    target = BACKUPS / f"auto_backup_{stamp}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in DATA.glob("*.json"):
            if p.exists():
                z.write(p, p.relative_to(BASE))
    # Keep the latest 20 automatic backups.
    old = sorted(BACKUPS.glob("auto_backup_*.zip"), key=lambda p: p.stat().st_mtime)
    for p in old[:-20]:
        p.unlink(missing_ok=True)
    return target


def get_lang(uid):
    return read_json("users").get(str(uid), {}).get("language", "ar")


def tr(uid, key):
    return TEXTS.get(get_lang(uid), TEXTS["ar"]).get(key, TEXTS["ar"].get(key, key))


def is_owner(uid):
    return uid == OWNER_ID


def is_admin(uid):
    return is_owner(uid) or uid in read_json("mods")


def user_record(user):
    users = read_json("users")
    key = str(user.id)
    now = int(time.time())
    is_new = key not in users
    if is_new:
        users[key] = {
            "name": user.first_name or "", "last_name": user.last_name or "",
            "username": user.username or "", "language": "ar",
            "joined": now, "last_active": now, "downloads": 0,
            "fetches": 0, "success": 0, "failed": 0, "blocked": False,
            "new_notice_sent": False
        }
    else:
        users[key].update({
            "name": user.first_name or "",
            "last_name": user.last_name or "",
            "username": user.username or "",
            "last_active": now
        })
        users[key].setdefault("downloads", 0)
        users[key].setdefault("fetches", 0)
        users[key].setdefault("success", 0)
        users[key].setdefault("failed", 0)
        users[key].setdefault("quality", "720")
        users[key].setdefault("blocked", False)
        users[key].setdefault("new_notice_sent", True)
    write_json("users", users)
    return is_new


async def notify_new_user(context, user):
    users = read_json("users")
    key = str(user.id)
    record = users.get(key, {})
    if not record or record.get("new_notice_sent"):
        return
    record["new_notice_sent"] = True
    users[key] = record
    write_json("users", users)
    if not OWNER_ID:
        return
    joined = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(record.get("joined", time.time())))
    total = len(users)
    text = (
        "🆕 مستخدم جديد دخل البوت\n\n"
        f"👤 الاسم: {(user.full_name or user.first_name or '')[:150]}\n"
        f"🔗 username: @{user.username}" if user.username else
        f"👤 الاسم: {(user.full_name or user.first_name or '')[:150]}\n🔗 username: غير موجود"
    )
    text += (
        f"\n🆔 ID: {user.id}\n"
        f"🔢 ترتيبه: {total}\n"
        f"🕒 أول دخول: {joined}\n"
        f"🌐 اللغة: {record.get('language', 'ar')}\n"
        f"👥 إجمالي المستخدمين: {total}"
    )
    try:
        await context.bot.send_message(OWNER_ID, text)
    except TelegramError:
        logger.exception("Could not notify owner about new user")


def extract_urls(text):
    if not text:
        return []
    found = re.findall(r'https?://[^\s<>]+', text)
    out = []
    for u in found:
        u = u.rstrip(".,،؛!؟)]}")
        parsed = urlparse(u)
        if parsed.scheme in ("http", "https") and parsed.netloc and u not in out:
            out.append(u)
    return out


def platform_allowed(url):
    host = urlparse(url).netloc.lower().split(":")[0]
    p = read_json("platforms")
    checks = {
        "youtube": ("youtube.com", "youtu.be"), "tiktok": ("tiktok.com",),
        "instagram": ("instagram.com",), "facebook": ("facebook.com", "fb.watch"),
        "twitter": ("twitter.com", "x.com")
    }
    for key, domains in checks.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return p.get(key, True)
    return p.get("other", True)


async def subscription_status(bot, uid):
    settings = read_json("settings")
    if not settings.get("force_sub_enabled") or is_admin(uid):
        return True, []
    channels = [c for c in read_json("required_channels") if c.get("enabled", True)]
    missing = []
    for ch in channels:
        chat = ch.get("chat_id")
        if not chat:
            missing.append(ch)
            continue
        try:
            member = await bot.get_chat_member(chat_id=chat, user_id=uid)
            if member.status in ("left", "kicked"):
                missing.append(ch)
        except TelegramError:
            # A channel that the bot cannot inspect must be fixed by its owner.
            missing.append(ch)
    return not missing, missing


async def subscription_prompt(message, bot, uid):
    settings = read_json("settings")
    channels = [c for c in read_json("required_channels") if c.get("enabled", True)]
    rows = []
    for ch in channels:
        url = ch.get("url") or ""
        title = ch.get("title") or ch.get("chat_id") or "القناة"
        if url:
            rows.append([InlineKeyboardButton(f"📢 {title}", url=url, style="danger")])
    rows.append([InlineKeyboardButton("🔄 تحقق من الاشتراك", callback_data="check_sub", style="primary")])
    await message.reply_text(
        settings.get("force_sub_text") or "اشترك في القنوات التالية ثم تحقق.",
        reply_markup=InlineKeyboardMarkup(rows)
    )


def main_keyboard(uid):
    rows = [
        [InlineKeyboardButton(tr(uid, "batch"), callback_data="batch")],
        [InlineKeyboardButton(tr(uid, "account"), callback_data="account")],
        [InlineKeyboardButton(tr(uid, "settings"), callback_data="settings")]
    ]
    if is_admin(uid):
        rows.append([InlineKeyboardButton(tr(uid, "owner"), callback_data="owner")])
    return InlineKeyboardMarkup(rows)


def menu(rows, target="owner"):
    rows.append([InlineKeyboardButton("⬅️ رجوع", callback_data=target)])
    return InlineKeyboardMarkup(rows)


def owner_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🌐 إدارة المنصات", callback_data="admin_platforms"),
         InlineKeyboardButton("⚙️ إعدادات البوت", callback_data="admin_settings")],
        [InlineKeyboardButton("🎨 تخصيص الواجهة", callback_data="admin_design"),
         InlineKeyboardButton("📢 الرسائل والإعلانات", callback_data="admin_ads")],
        [InlineKeyboardButton("👨‍💻 إدارة المشرفين", callback_data="admin_mods"),
         InlineKeyboardButton("🧰 أدوات الصيانة", callback_data="admin_tools")],
        [InlineKeyboardButton("🧪 مختبر التجارب", callback_data="admin_lab"),
         InlineKeyboardButton("🎨 استوديو المحتوى", callback_data="admin_content")],
        [InlineKeyboardButton("🛰️ مركز المراقبة", callback_data="admin_monitor")],
        [InlineKeyboardButton("🔐 الاشتراك الإجباري", callback_data="admin_subs")],
        [InlineKeyboardButton("📡 قنوات أرشيف الفيديوهات", callback_data="admin_archive")],
        [InlineKeyboardButton("👥 إدارة المستخدمين", callback_data="admin_users")],
        [InlineKeyboardButton("⬅️ الرئيسية", callback_data="home")]
    ])


async def post_init(app):
    await app.bot.set_my_commands([
        BotCommand("start", "ابدأ"),
        BotCommand("cancel", "إلغاء العملية"),
    ])


async def show_owner(q):
    await q.edit_message_text("👑 لوحة المالك\nاختر القسم المطلوب:", reply_markup=owner_keyboard())


async def show_platforms(q):
    p = read_json("platforms")
    names = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram",
             "facebook": "Facebook", "twitter": "X / Twitter", "other": "منصات أخرى"}
    rows = [[InlineKeyboardButton(f"{name}: {'🟢 يعمل' if p.get(key, True) else '🔴 متوقف'}",
                                  callback_data=f"platform_{key}")]
            for key, name in names.items()]
    await q.edit_message_text("🌐 إدارة المنصات\nاضغط على المنصة لتغيير حالتها:", reply_markup=menu(rows))


async def show_settings(q):
    s = read_json("settings")
    rows = [
        [InlineKeyboardButton(f"🎞 جودة YouTube: {s['quality']}p", callback_data="set_quality")],
        [InlineKeyboardButton(f"📦 أقصى حجم: {s['max_size_mb']} MB", callback_data="set_size")],
        [InlineKeyboardButton("📥 الحد الأقصى للروابط: 200", callback_data="batch_info")],
        [InlineKeyboardButton(f"📊 إظهار التقدم: {'نعم' if s['show_progress'] else 'لا'}", callback_data="toggle_progress")],
        [InlineKeyboardButton(f"🔧 الصيانة: {'مفعلة' if s['maintenance'] else 'متوقفة'}", callback_data="toggle_maintenance")],
        [InlineKeyboardButton(f"👥 استقبال المستخدمين: {'مفتوح' if s['allow_users'] else 'مغلق'}", callback_data="toggle_allow_users")]
    ]
    await q.edit_message_text("⚙️ إعدادات البوت:", reply_markup=menu(rows))


async def show_design(q):
    await q.edit_message_text("🎨 تخصيص الواجهة", reply_markup=menu([
        [InlineKeyboardButton("✏️ تغيير رسالة الترحيب", callback_data="design_welcome")],
        [InlineKeyboardButton("🏷 تغيير اسم البوت المعروض", callback_data="design_name")]
    ]))


async def show_ads(q):
    await q.edit_message_text("📢 الرسائل والإعلانات", reply_markup=menu([
        [InlineKeyboardButton("📨 إرسال إعلان لجميع المستخدمين", callback_data="ads_broadcast")],
        [InlineKeyboardButton("📝 تعديل الإعلان المحفوظ", callback_data="ads_save")],
        [InlineKeyboardButton("📤 إرسال الإعلان المحفوظ", callback_data="ads_send")]
    ]))


async def show_mods(q):
    mods = read_json("mods")
    txt = "👨‍💻 إدارة المشرفين\n\n" + ("\n".join(map(str, mods)) if mods else "لا يوجد مشرفون إضافيون.")
    await q.edit_message_text(txt, reply_markup=menu([
        [InlineKeyboardButton("➕ إضافة مشرف", callback_data="mod_add")],
        [InlineKeyboardButton("➖ حذف مشرف", callback_data="mod_remove")]
    ]))


async def show_tools(q):
    await q.edit_message_text("🧰 أدوات الصيانة", reply_markup=menu([
        [InlineKeyboardButton("💾 إنشاء نسخة احتياطية", callback_data="tool_backup")],
        [InlineKeyboardButton("🧹 تنظيف الملفات المؤقتة", callback_data="tool_clean")],
        [InlineKeyboardButton("🔍 فحص ملفات المشروع", callback_data="tool_check")],
        [InlineKeyboardButton("📥 تصدير بيانات المستخدمين", callback_data="tool_export")]
    ]))


async def show_lab(q):
    await q.edit_message_text("🧪 مختبر التجارب", reply_markup=menu([
        [InlineKeyboardButton("🔗 اختبار رابط", callback_data="lab_url")],
        [InlineKeyboardButton("📦 فحص محرك yt-dlp", callback_data="lab_engine")]
    ]))


async def show_content(q):
    c = read_json("content")
    await q.edit_message_text("🎨 استوديو المحتوى\n\n📢 الإعلان الحالي:\n" +
                              (c.get("announcement") or "لا يوجد إعلان محفوظ.")[:1000],
                              reply_markup=menu([
                                  [InlineKeyboardButton("✏️ تعديل الإعلان", callback_data="content_announcement")],
                                  [InlineKeyboardButton("✏️ تعديل رسالة الترحيب", callback_data="design_welcome")]
                              ]))


async def show_monitor(q):
    users, st = read_json("users"), read_json("stats")
    await q.edit_message_text(
        "🛰️ مركز المراقبة\n\n"
        f"👥 المستخدمون: {len(users)}\n📥 الناجح: {st.get('downloads', 0)}\n"
        f"❌ الفاشل: {st.get('failed', 0)}\n👨‍💻 المشرفون: {len(read_json('mods'))}\n"
        f"📡 المنصات المفعلة: {sum(bool(x) for x in read_json('platforms').values())}",
        reply_markup=back_keyboard()
    )


def back_keyboard(target="owner"):
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data=target)]])


async def show_subs(q):
    settings = read_json("settings")
    channels = read_json("required_channels")
    lines = [f"الحالة العامة: {'🟢 مفعّل' if settings.get('force_sub_enabled') else '🔴 متوقف'}"]
    for i, ch in enumerate(channels, 1):
        lines.append(f"{i}) {ch.get('title','قناة')} | {ch.get('chat_id')} | {'🟢' if ch.get('enabled', True) else '🔴'}")
    if not channels:
        lines.append("لا توجد قنوات مضافة.")
    rows = [
        [InlineKeyboardButton("تشغيل/إيقاف النظام", callback_data="sub_toggle")],
        [InlineKeyboardButton("➕ إضافة قناة/مجموعة", callback_data="sub_add")],
        [InlineKeyboardButton("➖ حذف قناة/مجموعة", callback_data="sub_remove")],
        [InlineKeyboardButton("🔄 تفعيل/إيقاف قناة منفردة", callback_data="sub_switch")],
        [InlineKeyboardButton("✏️ تعديل رسالة الاشتراك", callback_data="sub_text")],
        [InlineKeyboardButton("🧪 اختبار القنوات", callback_data="sub_test")]
    ]
    await q.edit_message_text("🔐 إدارة الاشتراك الإجباري\n" + "\n".join(lines),
                              reply_markup=menu(rows))


async def show_archive(q):
    a = read_json("archive_channels")
    await q.edit_message_text(
        "📡 قنوات أرشيف الفيديوهات\n\n"
        f"👤 قناة الجلب: {a.get('fetch') or 'غير محددة'}\n"
        f"📥 قناة التحميل: {a.get('download') or 'غير محددة'}\n\n"
        "قناة الجلب تحفظ فيديوهات جلب الحسابات. قناة التحميل تحفظ التحميل الفردي والدفعات.",
        reply_markup=menu([
            [InlineKeyboardButton("تعيين قناة الجلب", callback_data="archive_fetch")],
            [InlineKeyboardButton("تعيين قناة التحميل", callback_data="archive_download")],
            [InlineKeyboardButton("استخدام قناة واحدة للقسمين", callback_data="archive_both")],
            [InlineKeyboardButton("حذف قناة الجلب", callback_data="archive_clear_fetch")],
            [InlineKeyboardButton("حذف قناة التحميل", callback_data="archive_clear_download")]
        ])
    )


async def show_users(q, page=0):
    users = read_json("users")
    ids = sorted(users.keys(), key=lambda k: users[k].get("joined", 0), reverse=True)
    page_size = 8
    selected = ids[page * page_size:(page + 1) * page_size]
    lines = [f"👥 إدارة المستخدمين | الإجمالي: {len(ids)}"]
    rows = []
    for uid in selected:
        u = users[uid]
        name = (u.get("name") or "بدون اسم")[:25]
        rows.append([InlineKeyboardButton(f"{name} | {uid}", callback_data=f"user_view_{uid}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ السابق", callback_data=f"users_page_{page-1}"))
    if (page + 1) * page_size < len(ids):
        nav.append(InlineKeyboardButton("التالي ➡️", callback_data=f"users_page_{page+1}"))
    if nav:
        rows.append(nav)
    rows += [
        [InlineKeyboardButton("🔎 البحث عن مستخدم", callback_data="users_search")],
        [InlineKeyboardButton("📊 إحصائيات الجدد", callback_data="users_stats")]
    ]
    await q.edit_message_text("\n".join(lines), reply_markup=menu(rows))


async def show_user(q, target):
    users = read_json("users")
    u = users.get(str(target))
    if not u:
        return await q.answer("المستخدم غير موجود.", show_alert=True)
    joined = time.strftime("%Y-%m-%d %H:%M", time.localtime(u.get("joined", 0)))
    active = time.strftime("%Y-%m-%d %H:%M", time.localtime(u.get("last_active", 0)))
    blocked = bool(u.get("blocked"))
    text = (
        f"👤 {u.get('name','')} (@{u.get('username') or 'لا يوجد'})\n🆔 {target}\n"
        f"🕒 أول دخول: {joined}\n🕘 آخر نشاط: {active}\n🌐 اللغة: {u.get('language','ar')}\n"
        f"📥 التحميل: {u.get('downloads',0)} | جلب: {u.get('fetches',0)}\n"
        f"✅ ناجح: {u.get('success',0)} | ❌ فاشل: {u.get('failed',0)}\n"
        f"🚫 الحظر: {'مفعل' if blocked else 'غير مفعل'}"
    )
    await q.edit_message_text(text, reply_markup=menu([
        [InlineKeyboardButton("فك الحظر" if blocked else "🚫 حظر المستخدم", callback_data=f"user_block_{target}")]
    ], target="admin_users"))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    context.user_data.clear()
    is_new = user_record(user)
    if is_new:
        await notify_new_user(context, user)
    users = read_json("users")
    if users.get(str(user.id), {}).get("blocked") and not is_admin(user.id):
        return await update.message.reply_text("🚫 تم إيقاف استخدامك للبوت.")
    if not is_admin(user.id):
        ok, _ = await subscription_status(context.bot, user.id)
        if not ok:
            return await subscription_prompt(update.message, context.bot, user.id)
    settings = read_json("settings")
    if settings.get("maintenance") and not is_admin(user.id):
        return await update.message.reply_text(tr(user.id, "maintenance"))
    if not settings.get("allow_users", True) and not is_admin(user.id):
        return await update.message.reply_text("استقبال المستخدمين مغلق حاليًا.")
    await update.message.reply_text("\u2060", reply_markup=ReplyKeyboardRemove())

    # If the owner customized the welcome, send that text alone. Do not append
    # the built-in greeting/instructions underneath it. This also supports
    # older saved custom messages that predate the welcome_custom flag.
    default_welcome = DEFAULTS["settings"]["welcome"]
    welcome_template = str(settings.get("welcome") or default_welcome)
    is_custom_welcome = bool(settings.get("welcome_custom", welcome_template != default_welcome))
    display_name = user.first_name or user.full_name or "صديقي"
    welcome_text = welcome_template.replace("{name}", display_name)

    if not is_custom_welcome:
        welcome_text = (
            f"{welcome_text}\n\n"
            f"{tr(user.id, 'hello').replace('{name}', display_name)}\n\n"
            f"{tr(user.id, 'send')}"
        )

    await update.message.reply_text(
        welcome_text,
        reply_markup=main_keyboard(user.id)
    )


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Cancel the user's active batch/account download or pending quality choice."""
    uid = update.effective_user.id
    message = update.effective_message
    event = cancel_events.get(uid)

    if event is not None:
        event.set()
        for pending in list(quality_prompts.values()):
            if pending.get("uid") == uid:
                future = pending.get("future")
                if future and not future.done():
                    future.set_result(False)
        context.user_data.pop("mode", None)
        context.user_data.pop("waiting", None)
        await message.reply_text(
            "⏹ تم استلام طلب الإلغاء. سأوقف التحميل أو جلب الحساب الحالي "
            "وأُنظّف الملفات المؤقتة."
        )
        return

    # Also allow cancelling a not-yet-started menu/input mode.
    had_pending = bool(context.user_data.pop("mode", None) or
                       context.user_data.pop("waiting", None))
    if had_pending:
        await message.reply_text("⏹ تم إلغاء الاختيار الحالي. أرسل /start للعودة للقائمة.")
    else:
        await message.reply_text("ℹ️ لا توجد عملية تحميل نشطة لإلغائها.")


async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid, data = q.from_user.id, q.data or ""
    admin_prefixes = (
        "admin_", "platform_", "set_", "toggle_", "design_", "ads_", "mod_",
        "tool_", "lab_", "content_", "sub_", "archive_", "users_",
        "user_view_", "user_block_"
    )
    if (data.startswith(admin_prefixes) or data in ("owner", "batch_info")) and not is_admin(uid):
        return await q.answer(tr(uid, "unauthorized"), show_alert=True)
    await q.answer()

    if data == "check_sub":
        ok, missing = await subscription_status(context.bot, uid)
        if not ok:
            return await q.answer("لم يكتمل الاشتراك في كل القنوات المطلوبة.", show_alert=True)
        await q.edit_message_text("✅ تم التحقق من اشتراكك.", reply_markup=main_keyboard(uid))
        return
    if data == "home":
        context.user_data.clear()
        await q.edit_message_text(tr(uid, "home") + "\n" + tr(uid, "choose"), reply_markup=main_keyboard(uid)); return
    if data == "batch":
        context.user_data["mode"] = "batch"; await q.message.reply_text(tr(uid, "batch_hint")); return
    if data == "account":
        context.user_data["mode"] = "account"; await q.message.reply_text(tr(uid, "account_hint")); return
    if data == "settings":
        current_quality = read_json("users").get(str(uid), {}).get("quality", read_json("settings").get("quality", "720"))
        await q.edit_message_text(tr(uid, "language") + f"\n\n🎞 جودة YouTube الحالية: {current_quality}p", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🇪🇬 العربية", callback_data="lang_ar"), InlineKeyboardButton("🇬🇧 English", callback_data="lang_en")],
            [InlineKeyboardButton("🇫🇷 Français", callback_data="lang_fr"), InlineKeyboardButton("🇨🇳 中文", callback_data="lang_zh")],
            [InlineKeyboardButton("🎞 اختيار جودة YouTube", callback_data="user_set_quality")],
            [InlineKeyboardButton("⬅️ رجوع", callback_data="home")]
        ])); return
    if data == "user_set_quality":
        await q.edit_message_text("🎞 اختر جودة YouTube التي تريدها:", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("360p", callback_data="user_quality_360"), InlineKeyboardButton("480p", callback_data="user_quality_480")],
            [InlineKeyboardButton("720p", callback_data="user_quality_720"), InlineKeyboardButton("1080p", callback_data="user_quality_1080")],
            [InlineKeyboardButton("أفضل جودة", callback_data="user_quality_best")],
            [InlineKeyboardButton("⬅️ رجوع", callback_data="settings")]
        ])); return
    if data.startswith("user_quality_"):
        selected = data[len("user_quality_"):]
        if selected not in ("360", "480", "720", "1080", "best"):
            return await q.answer("جودة غير صالحة.", show_alert=True)
        users = read_json("users")
        users.setdefault(str(uid), {})["quality"] = selected
        write_json("users", users)
        label = "أفضل جودة" if selected == "best" else selected + "p"
        await q.edit_message_text(f"✅ تم حفظ جودة YouTube الخاصة بك: {label}", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🎞 تغيير الجودة", callback_data="user_set_quality")],
            [InlineKeyboardButton("⬅️ الإعدادات", callback_data="settings")]
        ])); return
    if data.startswith("lang_"):
        lang = data[5:]
        if lang in TEXTS:
            users = read_json("users"); users.setdefault(str(uid), {})["language"] = lang; write_json("users", users)
            await q.edit_message_text(TEXTS[lang]["welcome"], reply_markup=main_keyboard(uid))
        return
    if data == "owner": await show_owner(q); return
    if data == "admin_platforms": await show_platforms(q); return
    if data.startswith("platform_"):
        key = data[9:]; p = read_json("platforms")
        if key in p: p[key] = not p[key]; write_json("platforms", p)
        await show_platforms(q); return
    if data == "admin_settings": await show_settings(q); return
    if data == "batch_info": await q.answer("الحد الأقصى 200 رابط.", show_alert=True); return
    if data == "set_quality":
        quality_rows = [
            [InlineKeyboardButton("360p", callback_data="quality_360")],
            [InlineKeyboardButton("480p", callback_data="quality_480")],
            [InlineKeyboardButton("720p", callback_data="quality_720")],
            [InlineKeyboardButton("1080p", callback_data="quality_1080")],
            [InlineKeyboardButton("أفضل جودة", callback_data="quality_best")],
        ]
        await q.edit_message_text(
            "اختر الجودة:",
            reply_markup=menu(quality_rows),
        )
        return
    if data.startswith("quality_"):
        s=read_json("settings"); s["quality"]=data[8:]; write_json("settings",s); await show_settings(q); return
    if data == "set_size":
        context.user_data["waiting"]="set_size"; await q.message.reply_text("أرسل الحد الأقصى للحجم بالميجابايت (حتى 49):"); return
    if data.startswith("toggle_"):
        key=data[7:]; key={"progress":"show_progress"}.get(key,key); s=read_json("settings")
        if key in ("show_progress","maintenance","allow_users"): s[key]=not s.get(key,False); write_json("settings",s)
        await show_settings(q); return
    if data == "admin_design": await show_design(q); return
    if data in ("design_welcome","design_name"):
        context.user_data["waiting"]=data; await q.message.reply_text("أرسل النص الجديد الآن:"); return
    if data == "admin_ads": await show_ads(q); return
    if data in ("ads_broadcast","ads_save","content_announcement"):
        context.user_data["waiting"]=data; await q.message.reply_text("أرسل نص الرسالة الآن:"); return
    if data == "ads_send":
        announcement=read_json("content").get("announcement","")
        if not announcement: return await q.message.reply_text("لا يوجد إعلان محفوظ.")
        sent,failed=await broadcast(context,announcement); await q.message.reply_text(f"انتهى الإرسال.\nنجح: {sent}\nفشل: {failed}"); return
    if data == "admin_mods": await show_mods(q); return
    if data in ("mod_add","mod_remove"):
        context.user_data["waiting"]=data; await q.message.reply_text("أرسل Telegram User ID الرقمي:"); return
    if data == "admin_tools": await show_tools(q); return
    if data == "tool_backup":
        path=BACKUPS/f"backup_{int(time.time())}.zip"
        with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as z:
            for p in DATA.glob("*.json"): z.write(p,p.relative_to(BASE))
        try:
            with path.open("rb") as f: await q.message.reply_document(f,filename=path.name,caption="💾 النسخة الاحتياطية")
        finally: path.unlink(missing_ok=True)
        return
    if data == "tool_clean":
        removed=0
        for p in DATA.glob("social_*"):
            if p.is_dir(): shutil.rmtree(p,ignore_errors=True); removed+=1
        await q.message.reply_text(f"🧹 تم تنظيف {removed} مجلد مؤقت."); return
    if data == "tool_check":
        missing=[n for n,p in FILES.items() if not p.exists()]
        await q.message.reply_text("✅ ملفات البيانات الأساسية موجودة." if not missing else "الملفات الناقصة: "+", ".join(missing)); return
    if data == "tool_export":
        path=DATA/"users_export.json"
        path.write_text(json.dumps(read_json("users"),ensure_ascii=False,indent=2),encoding="utf-8")
        try:
            with path.open("rb") as f: await q.message.reply_document(f,filename=path.name)
        finally: path.unlink(missing_ok=True)
        return
    if data == "admin_lab": await show_lab(q); return
    if data == "lab_url":
        context.user_data["waiting"]="lab_url"; await q.message.reply_text("أرسل رابط الفيديو لاختباره:"); return
    if data == "lab_engine":
        await q.message.reply_text(f"yt-dlp: {yt_dlp.version.__version__}\nمحرك التحميل: جاهز ✅"); return
    if data == "admin_content": await show_content(q); return
    if data == "admin_monitor": await show_monitor(q); return
    if data == "admin_subs": await show_subs(q); return
    if data == "sub_toggle":
        s=read_json("settings"); s["force_sub_enabled"]=not s.get("force_sub_enabled",False); write_json("settings",s); await show_subs(q); return
    if data == "sub_add":
        context.user_data["waiting"]="sub_add"; await q.message.reply_text("أرسل بيانات القناة بهذا الشكل:\n@channelusername | رابط الاشتراك | اسم القناة\nواجعل البوت مشرفًا في القناة."); return
    if data == "sub_remove":
        context.user_data["waiting"]="sub_remove"; await q.message.reply_text("أرسل رقم القناة من القائمة."); return
    if data == "sub_switch":
        context.user_data["waiting"]="sub_switch"; await q.message.reply_text("أرسل رقم القناة لتفعيلها أو إيقافها."); return
    if data == "sub_text":
        context.user_data["waiting"]="sub_text"; await q.message.reply_text("أرسل رسالة الاشتراك الجديدة."); return
    if data == "sub_test":
        channels=read_json("required_channels"); lines=[]
        for ch in channels:
            try:
                me=await context.bot.get_chat_member(ch["chat_id"],context.bot.id)
                lines.append(f"✅ {ch.get('title')} — صلاحية البوت: {me.status}")
            except Exception as e: lines.append(f"❌ {ch.get('title')} — {str(e)[:150]}")
        await q.message.reply_text("\n".join(lines) if lines else "لا توجد قنوات."); return
    if data == "admin_archive": await show_archive(q); return
    if data in ("archive_fetch","archive_download","archive_both"):
        context.user_data["waiting"]=data
        await q.message.reply_text("أرسل @username أو chat_id للقناة. يجب إضافة البوت مشرفًا بها."); return
    if data in ("archive_clear_fetch","archive_clear_download"):
        a=read_json("archive_channels"); a["fetch" if data.endswith("fetch") else "download"]=""; write_json("archive_channels",a); await show_archive(q); return
    if data == "admin_users": await show_users(q); return
    if data.startswith("users_page_"):
        await show_users(q,int(data.rsplit("_",1)[1])); return
    if data == "users_search":
        context.user_data["waiting"]="users_search"; await q.message.reply_text("أرسل الاسم أو Telegram ID للبحث."); return
    if data == "users_stats":
        users=read_json("users"); now=int(time.time())
        day=sum(1 for u in users.values() if now-u.get("joined",now)<=86400)
        week=sum(1 for u in users.values() if now-u.get("joined",now)<=604800)
        month=sum(1 for u in users.values() if now-u.get("joined",now)<=2592000)
        await q.message.reply_text(f"🆕 آخر 24 ساعة: {day}\nآخر 7 أيام: {week}\nآخر 30 يومًا: {month}"); return
    if data.startswith("user_view_"):
        await show_user(q,data[len("user_view_"):]); return
    if data.startswith("user_block_"):
        target=data[len("user_block_"):]; users=read_json("users")
        if target in users: users[target]["blocked"]=not users[target].get("blocked",False); write_json("users",users)
        await show_user(q,target); return
    if data.startswith("qapprove_") or data.startswith("qreject_"):
        action, token = data.split("_", 1)
        pending = quality_prompts.get(token)
        if not pending or pending.get("uid") != uid:
            return await q.answer("انتهت صلاحية هذا الاختيار.", show_alert=True)
        future = pending.get("future")
        if future and not future.done():
            future.set_result(action == "qapprove")
        await q.edit_message_text("✅ تمت الموافقة، سيبدأ التحميل بالجودة الأقل." if action == "qapprove" else "⏹ تم إلغاء تحميل هذا الفيديو بناءً على اختيارك.")
        return
    if data.startswith("acct_"):
        await account_control(q,context,data); return
    if data == "cancel_task":
        event=cancel_events.get(uid)
        if event: event.set()
        for pending in list(quality_prompts.values()):
            if pending.get("uid") == uid and not pending["future"].done():
                pending["future"].set_result(False)
        await q.edit_message_text("⏹ تم طلب إلغاء العملية. سيتم إيقاف التحميل الحالي وتنظيف الملفات المؤقتة."); return


def is_youtube_url(url, info=None):
    """Detect YouTube from yt-dlp metadata first, then from known URL hosts."""
    if info:
        extractor = str(info.get("extractor_key") or info.get("extractor") or "").lower()
        if extractor.startswith("youtube"):
            return True
    host = (urlparse(url).netloc or "").lower().split(":")[0]
    return host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com") or host == "youtube-nocookie.com" or host.endswith(".youtube-nocookie.com")


def ydl_format(quality, youtube=True):
    """Apply user-selected resolution only to YouTube; other sites use best available."""
    if not youtube or quality == "best":
        return "bv*+ba/best"
    h = int(quality)
    # Do not fall back to unrestricted /best: that could silently exceed the
    # resolution selected by the user. If no matching format exists, yt-dlp
    # reports a clear format-selection error instead.
    return f"bv*[height<={h}]+ba/b[height<={h}]"


def _format_size(fmt):
    value = fmt.get("filesize") or fmt.get("filesize_approx")
    try:
        return int(value) if value else None
    except (TypeError, ValueError):
        return None


def _quality_estimates(info):
    """Estimate combined file sizes for each actual available video height."""
    formats = info.get("formats") or []
    video_formats = [f for f in formats if f.get("vcodec") not in (None, "none") and f.get("height")]
    audio_formats = [f for f in formats if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")]
    audio_size = max((_format_size(f) or 0 for f in audio_formats), default=0)
    by_height = {}
    for f in video_formats:
        try:
            height = int(f.get("height") or 0)
        except (TypeError, ValueError):
            continue
        if height <= 0:
            continue
        size = _format_size(f)
        if not size:
            continue
        if f.get("acodec") in (None, "none"):
            if not audio_size:
                continue
            size += audio_size
        # Prefer the largest bitrate/size representation for that height.
        current = by_height.get(height)
        score = (int(f.get("tbr") or 0), size)
        if current is None or score > current[0]:
            by_height[height] = (score, size)
    return {height: value[1] for height, value in by_height.items()}


def _requested_height(quality, estimates):
    if not estimates:
        return None
    if quality == "best":
        return max(estimates)
    target = int(quality)
    available = [h for h in estimates if h <= target]
    return max(available) if available else min(estimates)


async def _ask_lower_quality(context, uid, requested, suggested, requested_size, suggested_size, cancel_event=None):
    token = secrets.token_hex(6)
    future = asyncio.get_running_loop().create_future()
    quality_prompts[token] = {"uid": uid, "future": future}
    max_mb = int(read_json("settings").get("max_size_mb", 49))
    requested_label = "أفضل جودة" if requested == "best" else f"{requested}p"
    requested_mb = requested_size / (1024 * 1024)
    suggested_mb = suggested_size / (1024 * 1024)
    message = (
        f"⚠️ الجودة التي اخترتها ({requested_label}) حجمها المتوقع حوالي {requested_mb:.1f} ميجا، "
        f"وهو أكبر من حد الإرسال ({max_mb} ميجا).\n\n"
        f"📉 نقترح {suggested}p لأن حجمها المتوقع حوالي {suggested_mb:.1f} ميجا، "
        "حتى يمكن إرسال الفيديو عبر تيليجرام.\n\n"
        "هل توافق على التحميل بالجودة الأقل؟ لن يتم تغيير الجودة دون موافقتك."
    )
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("✅ موافق على الجودة الأقل", callback_data="qapprove_" + token),
                                      InlineKeyboardButton("❌ إلغاء", callback_data="qreject_" + token)]])
    try:
        await context.bot.send_message(chat_id=uid, text=message, reply_markup=keyboard)
        deadline = asyncio.get_running_loop().time() + 180
        while not future.done():
            if cancel_event and cancel_event.is_set():
                return None
            if asyncio.get_running_loop().time() >= deadline:
                return None
            await asyncio.sleep(0.25)
        return suggested if future.result() else None
    finally:
        quality_prompts.pop(token, None)


async def extract_info_cancellable(url, opts, cancel_event=None):
    """Run yt-dlp metadata extraction in a child process so Cancel can terminate it."""
    script = (
        "import json,sys,yt_dlp; "
        "opts=json.loads(sys.argv[1]); url=sys.argv[2]; "
        "ydl=yt_dlp.YoutubeDL(opts); "
        "info=ydl.extract_info(url,download=False); "
        "print(json.dumps(ydl.sanitize_info(info),ensure_ascii=False))"
    )
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", script, json.dumps(opts, ensure_ascii=False), url,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    communicate = asyncio.create_task(proc.communicate())
    while not communicate.done():
        if cancel_event is not None and cancel_event.is_set():
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.5)
            except (ProcessLookupError, asyncio.TimeoutError):
                try: proc.kill()
                except ProcessLookupError: pass
                try: await proc.wait()
                except Exception: pass
            try: await communicate
            except Exception: pass
            raise asyncio.CancelledError()
        await asyncio.wait({communicate}, timeout=0.2)
    stdout, stderr = communicate.result()
    if proc.returncode != 0:
        detail = stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(detail[-1200:] or f"yt-dlp انتهى برمز {proc.returncode}")
    try:
        return json.loads(stdout.decode("utf-8", "replace"))
    except Exception as e:
        detail = stderr.decode("utf-8", "replace").strip()
        raise RuntimeError("تعذر قراءة بيانات الرابط من yt-dlp. " + detail[-500:]) from e


async def analyze_video(url, quality, cancel_event=None):
    """Extract metadata only; no media is downloaded during the quality check."""
    opts = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "noplaylist": True, "socket_timeout": 20, "retries": 2,
        "extractor_retries": 2, "cachedir": False,
    }
    info = await extract_info_cancellable(url, opts, cancel_event)
    estimates = _quality_estimates(info or {})
    selected_height = _requested_height(quality, estimates)
    selected_size = estimates.get(selected_height) if selected_height else None
    lower = None
    if selected_height and selected_size:
        limit = int(read_json("settings").get("max_size_mb", 49)) * 1024 * 1024
        lower_candidates = sorted((h for h, size in estimates.items() if h < selected_height and size <= limit), reverse=True)
        if lower_candidates:
            lower = lower_candidates[0]
    return info or {}, selected_height, selected_size, lower, estimates.get(lower) if lower else None, estimates


def download_video(url, folder, progress_queue=None, maximum_retries=3, quality=None, cancel_event=None):
    s=read_json("settings"); quality=str(quality or s.get("quality","720")); maximum=int(s.get("max_size_mb",49))*1024*1024
    last_reported_pct=1
    def hook(d):
        nonlocal last_reported_pct
        if cancel_event is not None and cancel_event.is_set():
            try:
                raise yt_dlp.utils.DownloadCancelled("تم إلغاء العملية بواسطة المستخدم")
            except AttributeError:
                raise RuntimeError("تم إلغاء العملية بواسطة المستخدم")
        if progress_queue is not None and d.get("status")=="downloading":
            total=d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                pct=max(1,min(99,int(d.get("downloaded_bytes",0)*100/total)))
            else:
                fragment_count=d.get("fragment_count") or d.get("fragment_count_estimate")
                fragment_index=d.get("fragment_index")
                if fragment_count and fragment_index:
                    pct=max(1,min(99,int(fragment_index*100/fragment_count)))
                else:
                    pct=1
            # YouTube may download video and audio as separate streams. Keep
            # the visible percentage monotonic and reserve 100% for full completion.
            last_reported_pct=max(last_reported_pct,pct)
            pct=last_reported_pct
            try:
                progress_queue.put_nowait((pct,d.get("speed")))
            except queue.Full:
                try: progress_queue.get_nowait()
                except queue.Empty: pass
                try: progress_queue.put_nowait((pct,d.get("speed")))
                except queue.Full: pass
            except Exception: pass
    opts={"outtmpl":str(Path(folder)/"media_%(id)s.%(ext)s"),"format":ydl_format(quality, youtube=is_youtube_url(url)),
          "merge_output_format":"mp4", "noplaylist":True,"max_filesize":maximum,"socket_timeout":25,
          "retries":maximum_retries,"fragment_retries":maximum_retries,"extractor_retries":2,
          "concurrent_fragment_downloads":2,"quiet":True,"no_warnings":True,
          "restrictfilenames":True,"cachedir":False,"nopart":False,
          "progress_hooks":[hook],"overwrites":True}
    with yt_dlp.YoutubeDL(opts) as ydl: info=ydl.extract_info(url,download=True)
    if progress_queue is not None:
        try:
            progress_queue.put_nowait((100,None))
        except queue.Full:
            try: progress_queue.get_nowait()
            except queue.Empty: pass
            try: progress_queue.put_nowait((100,None))
            except queue.Full: pass
        except Exception: pass
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("تم إلغاء العملية بواسطة المستخدم")
    files=[p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in {".mp4",".mkv",".webm",".mov",".m4v"}]
    if not files: raise RuntimeError("لم يتم العثور على الفيديو بعد انتهاء yt-dlp")
    video=max(files,key=lambda p:p.stat().st_size)
    if video.stat().st_size>maximum: raise RuntimeError(f"حجم الفيديو الفعلي {video.stat().st_size/(1024*1024):.1f} ميجا ويتجاوز حد {maximum/(1024*1024):.0f} ميجا")
    return str(video),info.get("title","Video"),info


async def update_stats(success, uid=None):
    st=read_json("stats"); key="downloads" if success else "failed"
    st[key]=st.get(key,0)+1; write_json("stats",st)
    if uid is not None:
        users=read_json("users"); u=users.get(str(uid))
        if u:
            field="success" if success else "failed"; u[field]=u.get(field,0)+1
            write_json("users",users)


async def send_video_cancellable(context, cancel_event=None, **kwargs):
    """Allow a user's cancel request to abort an in-progress Telegram upload."""
    if cancel_event is None:
        return await context.bot.send_video(**kwargs)
    if cancel_event.is_set():
        raise asyncio.CancelledError()
    task = asyncio.create_task(context.bot.send_video(**kwargs))
    try:
        while not task.done():
            if cancel_event.is_set():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                raise asyncio.CancelledError()
            await asyncio.sleep(0.15)
        return await task
    except asyncio.CancelledError:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        raise


async def archive_video(context, kind, video_path, title, owner_name, source_url, cancel_event=None):
    channels=read_json("archive_channels")
    target=channels.get(kind)
    if not target: return
    caption=f"🎬 {title[:500]}\n👤 صاحب الطلب: {owner_name[:100]}\n🔗 {source_url[:700]}"
    try:
        with open(video_path,"rb") as f:
            await send_video_cancellable(context, cancel_event, chat_id=target,video=f,caption=caption[:1024],supports_streaming=True,
                                         read_timeout=180,write_timeout=180,connect_timeout=30)
    except Exception:
        logger.exception("Archive send failed for %s",kind)


def _is_size_limit_error(error):
    message = str(error).lower()
    indicators = (
        "max-filesize", "file is larger", "larger than", "exceeds",
        "requested format is not available", "requested format not available",
        "حجم الفيديو الفعلي", "يتجاوز حد", "maximum file size",
    )
    return any(item in message for item in indicators)


async def send_download(context, chat_id, url, status, index=None, total=None, kind="download", cancel_event=None, control_markup=None):
    if not platform_allowed(url):
        raise RuntimeError("المنصة متوقفة من الإدارة")

    # Keep only the newest percentage so fast downloads cannot fill the queue
    # and freeze the visible progress at an old value.
    progress_q=queue.Queue(maxsize=1); done=threading.Event()
    label=f"🎞 الفيديو {index}/{total}\n" if index and total else ""

    async def progress_pump():
        last=None
        while not done.is_set():
            latest=None
            try:
                latest=progress_q.get_nowait()
            except queue.Empty:
                pass
            if latest is not None and latest[0] != last:
                last=latest[0]
                try:
                    await status.edit_text(label+f"⬇️ جاري التحميل: {last}%",reply_markup=control_markup)
                except Exception:
                    pass
            await asyncio.sleep(0.45)

    pump=asyncio.create_task(progress_pump())
    try:
        await status.edit_text(label+"🔎 جاري التعرف على المنصة وتجهيز التحميل...",reply_markup=control_markup)
        settings=read_json("settings")
        user_settings=read_json("users").get(str(chat_id), {})
        requested=str(user_settings.get("quality", settings.get("quality","720")))
        chosen="best"  # Default for every non-YouTube platform.
        youtube=is_youtube_url(url)
        title="Video"
        quality_estimates = {}
        selected_height = None

        with tempfile.TemporaryDirectory(prefix="social_",dir=str(DATA)) as folder:
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError()

            if youtube:
                chosen=requested
                await status.edit_text(label+"🔎 جاري تحليل فيديو YouTube وفحص الحجم...",reply_markup=control_markup)
                try:
                    info, selected_height, selected_size, lower_height, lower_size, quality_estimates = await analyze_video(url,requested,cancel_event)
                    title=info.get("title","Video")
                    max_bytes=int(settings.get("max_size_mb",49))*1024*1024
                    if selected_size and selected_size > max_bytes:
                        if lower_height and lower_size:
                            chosen=await _ask_lower_quality(context,chat_id,requested,lower_height,selected_size,lower_size,cancel_event)
                            if not chosen:
                                if cancel_event and cancel_event.is_set():
                                    raise asyncio.CancelledError()
                                raise RuntimeError("تم إلغاء تحميل فيديو YouTube لأن الجودة الأقل لم تتم الموافقة عليها")
                            selected_height = lower_height
                        else:
                            raise RuntimeError(
                                f"الجودة المختارة يتوقع أن تتجاوز {settings.get('max_size_mb',49)} ميجا، "
                                "ولم تتوفر جودة أقل بحجم تقديري موثوق يناسب حد الإرسال. لم يبدأ التحميل."
                            )
                    elif not selected_size:
                        try:
                            await context.bot.send_message(chat_id=chat_id,
                                text="ℹ️ لم يتوفر حجم تقديري موثوق لفيديو YouTube؛ سأحاول بالجودة التي اخترتها، وقد يتعذر الإرسال إذا تجاوز الملف حد تيليجرام.")
                        except Exception:
                            pass
                except asyncio.CancelledError:
                    raise
                except RuntimeError:
                    raise
                except Exception as e:
                    logger.warning("YouTube metadata/quality analysis failed for %s: %s",url,e)
                    raise RuntimeError(f"تعذر تحليل فيديو YouTube قبل التحميل: {str(e)[:350]}") from e
            else:
                # No YouTube quality menu, no YouTube size-estimation flow:
                # let yt-dlp choose the best format supported by this extractor.
                await status.edit_text(label+"🌐 تم التعرف على المنصة؛ جاري تجهيز أفضل جودة متاحة...",reply_markup=control_markup)

            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError()

            if youtube:
                quality_label=('أفضل جودة' if chosen=='best' else chosen+'p')
                start_text=label+f"⬇️ جاري التحميل بجودة YouTube {quality_label}: 1%"
            else:
                start_text=label+"⬇️ جاري التحميل بأفضل جودة متاحة: 1%"
            await status.edit_text(start_text,reply_markup=control_markup)
            while True:
                try:
                    path,title,download_info=await asyncio.to_thread(
                        download_video,url,folder,progress_q,3,chosen,cancel_event
                    )
                    break
                except Exception as e:
                    if cancel_event and cancel_event.is_set():
                        raise asyncio.CancelledError()
                    # A size estimate can be imperfect. If the actual download
                    # still exceeds the configured cap, ask before trying the
                    # next lower YouTube resolution; never downgrade silently.
                    if youtube and _is_size_limit_error(e) and selected_height:
                        max_bytes = int(settings.get("max_size_mb",49)) * 1024 * 1024
                        lower_candidates = sorted(
                            (h for h, size in quality_estimates.items()
                             if h < selected_height and size <= max_bytes),
                            reverse=True
                        )
                        if lower_candidates:
                            next_height = lower_candidates[0]
                            next_size = quality_estimates[next_height]
                            approved = await _ask_lower_quality(
                                context, chat_id, str(chosen), next_height,
                                quality_estimates.get(selected_height) or max_bytes + 1,
                                next_size, cancel_event
                            )
                            if cancel_event and cancel_event.is_set():
                                raise asyncio.CancelledError()
                            if approved:
                                chosen = str(next_height)
                                selected_height = next_height
                                continue
                            raise RuntimeError(
                                "تم إيقاف التحميل؛ لم توافق على تجربة جودة أقل بعد تجاوز حد الحجم."
                            ) from e
                    raise RuntimeError(f"فشل التحميل: {str(e)[:450]}") from e

            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError()
            await status.edit_text(label+"✅ اكتمل التحميل: 100%\n📤 جاري إرسال الفيديو...",reply_markup=control_markup)
            owner=read_json("users").get(str(chat_id),{})
            owner_name=owner.get("name") or str(chat_id)
            await archive_video(context,kind,path,title,owner_name,url,cancel_event)
            with open(path,"rb") as f:
                await send_video_cancellable(context,cancel_event,chat_id=chat_id,video=f,
                    caption=f"✅ تم التحميل بنجاح\n🎬 {title[:700]}",
                    supports_streaming=True,read_timeout=180,write_timeout=180,connect_timeout=30)

        await update_stats(True,chat_id)
        users=read_json("users"); key=str(chat_id)
        if key in users:
            users[key]["downloads"]=users[key].get("downloads",0)+1
            write_json("users",users)
        return True
    finally:
        done.set()
        await asyncio.gather(pump,return_exceptions=True)


async def broadcast(context,message):
    users=read_json("users"); sent=failed=0
    for uid in list(users):
        try: await context.bot.send_message(chat_id=int(uid),text=message); sent+=1; await asyncio.sleep(0.05)
        except Exception: failed+=1
    return sent,failed


async def process_batch(update,context,urls):
    uid=update.effective_user.id; chat_id=update.effective_chat.id
    status=await update.effective_message.reply_text("🚀 بدء معالجة الروابط...")
    event=threading.Event(); cancel_events[uid]=event
    kb=InlineKeyboardMarkup([[InlineKeyboardButton("⏹ إلغاء العملية",callback_data="cancel_task")]])
    await status.edit_reply_markup(reply_markup=kb)
    total=len(urls); success=failed=0; failed_urls=[]
    try:
        for index,url in enumerate(urls,1):
            if event.is_set(): break
            try:
                await status.edit_text(f"📊 تقدم الدفعة: {index}/{total}\n✅ ناجح: {success}\n❌ فاشل: {failed}\n⏳ المتبقي: {total-index+1}",reply_markup=kb)
                await send_download(context,chat_id,url,status,index,total,"download",event,kb)
                success+=1
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("Batch item %s failed: %s",index,e)
                failed+=1
                failed_urls.append((index,url))
                await update_stats(False,uid)
                if event.is_set():
                    break
            # Create a fresh status message after each processed item (including
            # the final one). It therefore sits below the video just delivered,
            # and the final batch summary also appears below the last video.
            status=await context.bot.send_message(
                chat_id=chat_id,
                text=f"📊 تمت معالجة {index}/{total} فيديو\n✅ ناجح: {success} | ❌ فاشل: {failed}",
                reply_markup=kb
            )
        remaining=max(0,total-success-failed)
        if event.is_set():
            await status.edit_text(f"⏹ تم إلغاء العملية.\n✅ ناجح: {success}\n❌ فاشل: {failed}\n⏳ لم يبدأ: {remaining}")
        else:
            await status.edit_text(f"✅ انتهت الدفعة.\n📦 الإجمالي: {total}\n✅ ناجح: {success}\n❌ فاشل: {failed}")
        if failed_urls:
            await context.bot.send_message(chat_id,"❌ الروابط التي فشل تحميلها نهائيًا:\n"+"\n".join(f"{i}. {u}" for i,u in failed_urls)[:3500])
    finally:
        cancel_events.pop(uid,None)


async def extract_account_page(url,start_index,count=20,cancel_event=None):
    opts={"quiet":True,"no_warnings":True,"extract_flat":"in_playlist",
          "playliststart":start_index+1,"playlistend":start_index+count,
          "socket_timeout":20,"retries":2,"extractor_retries":2,
          "skip_download":True,"ignoreerrors":True,"cachedir":False}
    info=await extract_info_cancellable(url,opts,cancel_event)
    if cancel_event is not None and cancel_event.is_set(): return []
    entries=(info or {}).get("entries") or []; result=[]
    for entry in entries:
        if cancel_event is not None and cancel_event.is_set(): break
        if not entry: continue
        video_url=entry.get("webpage_url") or entry.get("url")
        if video_url and str(video_url).startswith("http"): result.append(video_url)
        elif entry.get("id") and entry.get("ie_key"):
            # Flat playlist entries can contain an ID instead of a full URL.
            extractor = str(entry.get("ie_key") or "")
            if extractor.lower() in ("youtube", "youtubeplaylist"):
                result.append("https://www.youtube.com/watch?v=" + str(entry["id"]))
            else:
                result.append({"id":entry["id"],"ie_key":entry["ie_key"]})
    return result


async def run_account(context,uid,url,token,resume=False):
    active_downloads.add(uid); event=threading.Event(); cancel_events[uid]=event
    sessions=read_json("account_sessions"); session=sessions.get(str(uid))
    if not session or session.get("token")!=token:
        active_downloads.discard(uid); cancel_events.pop(uid,None); return
    kb=InlineKeyboardMarkup([[InlineKeyboardButton("⏹ إلغاء العملية",callback_data=f"acct_cancel_{token}")]])
    status=await context.bot.send_message(chat_id=uid,text="🔎 جاري فحص الحساب العام... يمكنك إلغاء العملية في أي وقت.",reply_markup=kb)
    try:
        start_index=int(session.get("next_index",0)) if resume else 0
        entries=await extract_account_page(url,start_index,20,event)
        if event.is_set():
            current=read_json("account_sessions").get(str(uid),session)
            current["status"]="paused"; write_json("account_sessions",{**read_json("account_sessions"),str(uid):current})
            await status.edit_text(f"⏹ تم إيقاف الجلب.\n📍 نقطة الاستكمال: الفيديو {current.get('next_index',start_index)+1}")
            return
        if not entries:
            session["status"]="finished"; sessions[str(uid)]=session; write_json("account_sessions",sessions)
            await status.edit_text("✅ لا توجد فيديوهات إضافية متاحة."); return
        processed=0
        for offset,item in enumerate(entries):
            if event.is_set(): break
            sessions=read_json("account_sessions"); current=sessions.get(str(uid))
            if not current or current.get("token")!=token: break
            index=start_index+offset+1
            if isinstance(item,dict):
                current["next_index"]=index
                sessions[str(uid)]=current; write_json("account_sessions",sessions); continue
            try:
                await send_download(context,uid,item,status,index,None,"fetch",event,kb)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("Account item %s failed: %s",index,e)
                await update_stats(False,uid)
                try: await context.bot.send_message(chat_id=uid,text=f"⚠️ تعذر تحميل الفيديو رقم {index}: {str(e)[:350]}")
                except Exception: pass
            current=read_json("account_sessions").get(str(uid),current)
            current["next_index"]=index
            current["sent_count"]=current.get("sent_count",0)+1
            sessions=read_json("account_sessions"); sessions[str(uid)]=current; write_json("account_sessions",sessions)
            processed+=1
            # Move the account-fetch progress message below the video just sent.
            status=await context.bot.send_message(
                chat_id=uid,
                text=f"📊 تمت معالجة {processed} فيديو من الحساب...",
                reply_markup=kb
            )
        sessions=read_json("account_sessions"); current=sessions.get(str(uid),session)
        current["status"]="paused" if event.is_set() or len(entries)>=20 else "finished"
        sessions[str(uid)]=current; write_json("account_sessions",sessions)
        if event.is_set():
            await status.edit_text(f"⏹ تم إيقاف الجلب.\n📍 نقطة الاستكمال: الفيديو {current['next_index']+1}")
        elif current["status"]=="paused":
            kb2=InlineKeyboardMarkup([[InlineKeyboardButton("▶️ استمرار",callback_data=f"acct_continue_{token}"),
                                       InlineKeyboardButton("⏹ إلغاء العملية",callback_data=f"acct_cancel_{token}")]])
            await status.edit_text(f"✅ انتهت الدفعة الحالية.\n📥 تمت معالجة {processed} فيديو.\n📍 نقطة الاستكمال: {current['next_index']+1}",reply_markup=kb2)
        else:
            await status.edit_text(f"✅ انتهى جلب الحساب. تمت معالجة {processed} فيديو.")
    except asyncio.CancelledError:
        sessions=read_json("account_sessions")
        current=sessions.get(str(uid),session)
        current["status"]="paused"
        sessions[str(uid)]=current
        write_json("account_sessions",sessions)
        try:
            await status.edit_text(f"⏹ تم إيقاف الجلب.\n📍 نقطة الاستكمال: الفيديو {current.get('next_index',start_index)+1}")
        except Exception: pass
    except Exception as e:
        logger.exception("Account extraction/runtime error")
        await status.edit_text(f"❌ حدث خطأ أثناء جلب الحساب: {str(e)[:350]}")
    finally:
        active_downloads.discard(uid); cancel_events.pop(uid,None)


async def account_control(q,context,data):
    uid=q.from_user.id; sessions=read_json("account_sessions"); session=sessions.get(str(uid))
    parts=data.split("_",2)
    if len(parts)!=3: return await q.answer("زر غير صالح.",show_alert=True)
    action,token=parts[1],parts[2]
    if not session or session.get("token")!=token: return await q.answer("هذه الجلسة لم تعد نشطة.",show_alert=True)
    if action=="cancel":
        event=cancel_events.get(uid)
        if event: event.set()
        for pending in list(quality_prompts.values()):
            if pending.get("uid")==uid and not pending["future"].done(): pending["future"].set_result(False)
        session["status"]="paused"; sessions[str(uid)]=session; write_json("account_sessions",sessions)
        await q.edit_message_text("⏹ تم طلب إلغاء الجلب. سيتم إيقاف التحميل الحالي بأسرع ما يمكن، ونقطة الاستكمال محفوظة."); return
    if action=="continue":
        if uid in active_downloads: return await q.answer("العملية تعمل بالفعل.",show_alert=True)
        session["status"]="running"; write_json("account_sessions",sessions)
        asyncio.create_task(run_account(context,uid,session["url"],token,resume=True))


async def handle_waiting(update,context,text):
    uid=update.effective_user.id; action=context.user_data.pop("waiting",None)
    if not action: return False
    if action=="set_size":
        try:
            value=int(text)
            if value<1: raise ValueError
            s=read_json("settings"); s["max_size_mb"]=min(value,49); write_json("settings",s)
            await update.message.reply_text("✅ تم حفظ الإعداد.")
        except ValueError: await update.message.reply_text("أرسل رقمًا صحيحًا موجبًا.")
        return True
    if action=="design_welcome":
        s=read_json("settings")
        s["welcome"]=text[:3000]
        s["welcome_custom"]=True
        write_json("settings",s)
        await update.message.reply_text("✅ تم تحديث رسالة الترحيب. ستظهر الرسالة الجديدة وحدها، وسيتم استبدال {name} باسم المستخدم تلقائيًا.")
        return True
    if action=="design_name":
        s=read_json("settings"); s["bot_name"]=text[:100]; write_json("settings",s)
        await update.message.reply_text("✅ تم حفظ الاسم المعروض."); return True
    if action in ("ads_save","content_announcement"):
        c=read_json("content"); c["announcement"]=text[:4000]; write_json("content",c)
        await update.message.reply_text("✅ تم حفظ الإعلان."); return True
    if action=="ads_broadcast":
        status=await update.message.reply_text("📢 جاري إرسال الإعلان...")
        sent,failed=await broadcast(context,text)
        await status.edit_text(f"✅ انتهى البث.\n📨 تم الإرسال: {sent}\n❌ تعذر الإرسال: {failed}"); return True
    if action in ("mod_add","mod_remove"):
        try:
            target=int(text); mods=read_json("mods")
            if target<=0: raise ValueError
            if action=="mod_add" and target!=OWNER_ID and target not in mods: mods.append(target)
            elif action=="mod_remove" and target in mods: mods.remove(target)
            write_json("mods",mods); await update.message.reply_text("✅ تم تحديث المشرفين.")
        except ValueError: await update.message.reply_text("أرسل User ID رقميًا صحيحًا.")
        return True
    if action=="lab_url":
        urls=extract_urls(text)
        if not urls: await update.message.reply_text("الرابط غير صحيح."); return True
        try:
            def inspect():
                with yt_dlp.YoutubeDL({"quiet":True,"no_warnings":True,"skip_download":True,"socket_timeout":20}) as ydl:
                    return ydl.extract_info(urls[0],download=False)
            info=await asyncio.to_thread(inspect)
            await update.message.reply_text(f"✅ الرابط قابل للتحليل.\n🎬 {info.get('title','غير معروف')}\n📡 {info.get('extractor','غير معروف')}\n⏱ {info.get('duration',0)} ثانية")
        except Exception: await update.message.reply_text("❌ تعذر تحليل الرابط.")
        return True
    if action=="sub_add":
        parts=[x.strip() for x in text.split("|")]
        if len(parts)<2: await update.message.reply_text("الصيغة: @channelusername | رابط الاشتراك | اسم القناة"); return True
        chat_id=parts[0]; url=parts[1]; title=parts[2] if len(parts)>2 else chat_id
        try:
            await context.bot.get_chat(chat_id)
            channels=read_json("required_channels")
            if any(str(c.get("chat_id"))==chat_id for c in channels): await update.message.reply_text("القناة موجودة بالفعل."); return True
            channels.append({"chat_id":chat_id,"url":url,"title":title,"enabled":True})
            write_json("required_channels",channels); await update.message.reply_text("✅ تمت إضافة القناة. تأكد أن البوت مشرف فيها.")
        except Exception as e: await update.message.reply_text(f"تعذر الوصول للقناة: {str(e)[:200]}")
        return True
    if action in ("sub_remove","sub_switch"):
        try:
            n=int(text)-1; channels=read_json("required_channels")
            if n<0 or n>=len(channels): raise ValueError
            if action=="sub_remove": channels.pop(n)
            else: channels[n]["enabled"]=not channels[n].get("enabled",True)
            write_json("required_channels",channels); await update.message.reply_text("✅ تم تحديث قائمة الاشتراك.")
        except ValueError: await update.message.reply_text("رقم غير صحيح.")
        return True
    if action=="sub_text":
        s=read_json("settings"); s["force_sub_text"]=text[:1500]; write_json("settings",s)
        await update.message.reply_text("✅ تم تحديث رسالة الاشتراك."); return True
    if action in ("archive_fetch","archive_download","archive_both"):
        target=text.strip()
        try:
            chat=await context.bot.get_chat(target)
            me=await context.bot.get_chat_member(chat.id,context.bot.id)
            if me.status not in ("administrator","creator"): raise RuntimeError("يجب إضافة البوت مشرفًا في القناة أولًا.")
            a=read_json("archive_channels")
            if action=="archive_fetch": a["fetch"]=chat.id
            elif action=="archive_download": a["download"]=chat.id
            else: a["fetch"]=a["download"]=chat.id
            write_json("archive_channels",a); await update.message.reply_text("✅ تم حفظ قناة الأرشيف.")
        except Exception as e: await update.message.reply_text(f"تعذر ضبط القناة: {str(e)[:250]}")
        return True
    if action=="users_search":
        users=read_json("users"); found=[]
        for k,u in users.items():
            if text.lower() in k.lower() or text.lower() in (u.get("name","").lower()) or text.lower() in (u.get("username","").lower()):
                found.append((k,u))
        if not found: await update.message.reply_text("لم يتم العثور على مستخدم."); return True
        lines=[f"{u.get('name','')} | @{u.get('username') or '-'} | ID: {k}" for k,u in found[:30]]
        await update.message.reply_text("نتائج البحث:\n"+"\n".join(lines)); return True
    return False


async def handle_message(update: Update,context: ContextTypes.DEFAULT_TYPE):
    user=update.effective_user; msg=update.effective_message; uid=user.id
    is_new=user_record(user)
    if is_new: await notify_new_user(context,user)
    users=read_json("users")
    if users.get(str(uid),{}).get("blocked") and not is_admin(uid):
        return await msg.reply_text("🚫 تم إيقاف استخدامك للبوت.")
    if not is_admin(uid):
        ok,_=await subscription_status(context.bot,uid)
        if not ok: return await subscription_prompt(msg,context.bot,uid)
        s=read_json("settings")
        if not s.get("allow_users",True): return await msg.reply_text("استقبال المستخدمين مغلق حاليًا.")
        if s.get("maintenance"): return await msg.reply_text(tr(uid,"maintenance"))
    text=(msg.text or "").strip()
    if context.user_data.get("waiting"):
        if not is_admin(uid): context.user_data.pop("waiting",None)
        elif await handle_waiting(update,context,text): return
    urls=extract_urls(text)
    if not urls: return await msg.reply_text(tr(uid,"no_link"))
    if uid in active_downloads: return await msg.reply_text(tr(uid,"busy"))
    mode=context.user_data.pop("mode",None)
    if mode=="account":
        url=urls[0]
        if not platform_allowed(url): return await msg.reply_text("⛔ هذه المنصة متوقفة حاليًا.")
        sessions=read_json("account_sessions"); old=sessions.get(str(uid)); normalized=url.rstrip("/").split("?")[0]
        if old and old.get("normalized_url")==normalized and old.get("status")=="paused":
            token=old["token"]; old["status"]="running"; sessions[str(uid)]=old; write_json("account_sessions",sessions)
            asyncio.create_task(run_account(context,uid,old["url"],token,resume=True))
        else:
            token=secrets.token_hex(5)
            sessions[str(uid)]={"url":url,"normalized_url":normalized,"next_index":0,"sent_count":0,
                                "status":"running","token":token,"created":int(time.time())}
            write_json("account_sessions",sessions)
            asyncio.create_task(run_account(context,uid,url,token,resume=False))
        users=read_json("users"); users[str(uid)]["fetches"]=users[str(uid)].get("fetches",0)+1; write_json("users",users)
        await msg.reply_text("🚀 بدأت جلسة جلب الحساب. زر إلغاء العملية سيظهر فورًا في رسالة حالة الجلب."); return
    if len(urls)>200: return await msg.reply_text("❌ الحد الأقصى هو 200 رابط.")
    if len(urls)>1 and mode!="batch": return await msg.reply_text("لتحميل عدة روابط اضغط زر تحميل دفعة واحدة أولًا.")
    active_downloads.add(uid)
    try: await process_batch(update,context,urls)
    finally: active_downloads.discard(uid)


async def error_handler(update,context):
    logger.error("Application error",exc_info=context.error)


def cleanup_old_temp():
    cutoff=time.time()-6*3600
    for p in DATA.glob("social_*"):
        try:
            if p.is_dir() and p.stat().st_mtime<cutoff: shutil.rmtree(p,ignore_errors=True)
        except OSError: pass


def main():
    if not TOKEN or not OWNER_ID:
        raise RuntimeError("تحقق من BOT_TOKEN و OWNER_ID في ملف .env")
    cleanup_old_temp()
    # Keep a recoverable snapshot of existing JSON data before startup changes.
    try: backup_data()
    except Exception: logger.exception("Automatic backup failed")
    for name in FILES: read_json(name)
    sessions=read_json("account_sessions"); changed=False
    for session in sessions.values():
        if session.get("status")=="running": session["status"]="paused"; changed=True
    if changed: write_json("account_sessions",sessions)
    app=(Application.builder().token(TOKEN).post_init(post_init).build())
    app.add_handler(CommandHandler("start",start))
    app.add_handler(CommandHandler("cancel",cancel_command))
    app.add_handler(CallbackQueryHandler(callbacks))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,handle_message))
    app.add_error_handler(error_handler)
    print("="*45); print("Social Media Downloader"); print("Bot is running..."); print("="*45)
    app.run_polling(drop_pending_updates=True)


if __name__=="__main__":
    main()
