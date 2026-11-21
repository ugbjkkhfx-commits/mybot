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
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from dotenv import load_dotenv

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardRemove, BotCommand
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
try:
    OWNER_ID = int(os.getenv("OWNER_ID", "0"))
except ValueError:
    OWNER_ID = 0

BASE = Path(__file__).resolve().parent
DATA, LOGS, BACKUPS = BASE / "data", BASE / "logs", BASE / "data" / "backups"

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

# منع تشغيل أكثر من عملية للمستخدم نفسه.
active_downloads = set()

FILES = {
    "users": DATA / "users.json",
    "settings": DATA / "settings.json",
    "mods": DATA / "mods.json",
    "platforms": DATA / "platforms.json",
    "stats": DATA / "stats.json",
    "content": DATA / "content.json",
    "account_sessions": DATA / "account_sessions.json"
}

DEFAULTS = {
    "users": {},
    "settings": {
        "max_batch": 200,
        "max_size_mb": 49,
        "quality": "720",
        "welcome": "أهلاً بك في بوت تحميل من السوشيال ميديا 🌐",
        "bot_name": "تحميل من السوشيال ميديا",
        "maintenance": False,
        "allow_users": True,
        "show_progress": True
    },
    "mods": [],
    "platforms": {
        "youtube": True,
        "tiktok": True,
        "instagram": True,
        "facebook": True,
        "twitter": True,
        "other": True
    },
    "stats": {
        "downloads": 0,
        "failed": 0,
        "started": 0
    },
    "content": {
        "welcome": "حياك الله في بوت تحميل من السوشيال ميديا ❤️",
        "announcement": ""
    },
    "account_sessions": {}
}

TEXTS = {
    "ar": {
        "welcome": "أهلاً بك في بوت تحميل من السوشيال ميديا 🌐",
        "hello": "حياك الله يا {name} ❤️",
        "send": "أرسل رابط فيديو أو اختر الخدمة من الأزرار.",
        "batch": "📥 تحميل دفعة واحدة",
        "account": "👤 جلب محتوى الحساب",
        "settings": "⚙️ الإعدادات",
        "owner": "👑 إعدادات المالك",
        "language": "🌍 اختر اللغة:",
        "home": "🏠 الرئيسية",
        "choose": "اختر الخدمة:",
        "batch_hint": "أرسل حتى 200 رابط في رسالة واحدة.",
        "account_hint": "أرسل رابط الحساب العام.",
        "busy": "⏳ لديك عملية تحميل جارية، انتظر انتهاءها.",
        "no_link": "أرسل رابطًا صحيحًا.",
        "failed": "❌ تعذر تحميل الرابط.",
        "maintenance": "🔧 البوت في وضع الصيانة. حاول لاحقًا.",
        "unauthorized": "غير مصرح لك."
    },
    "en": {
        "welcome": "Welcome to Social Media Downloader 🌐",
        "hello": "Welcome {name} ❤️",
        "send": "Send a video link or choose a service.",
        "batch": "📥 Batch download",
        "account": "👤 Download account content",
        "settings": "⚙️ Settings",
        "owner": "👑 Owner panel",
        "language": "🌍 Choose your language:",
        "home": "🏠 Home",
        "choose": "Choose a service:",
        "batch_hint": "Send up to 200 links in one message.",
        "account_hint": "Send a public account URL.",
        "busy": "⏳ A download is already running.",
        "no_link": "Please send a valid link.",
        "failed": "❌ Download failed.",
        "maintenance": "🔧 Bot is under maintenance.",
        "unauthorized": "Not authorized."
    },
    "fr": {
        "welcome": "Bienvenue sur Social Media Downloader 🌐",
        "hello": "Bienvenue {name} ❤️",
        "send": "Envoyez un lien vidéo ou choisissez un service.",
        "batch": "📥 Téléchargement groupé",
        "account": "👤 Contenu du compte",
        "settings": "⚙️ Paramètres",
        "owner": "👑 Panneau propriétaire",
        "language": "🌍 Choisissez la langue :",
        "home": "🏠 Accueil",
        "choose": "Choisissez un service :",
        "batch_hint": "Envoyez jusqu'à 200 liens.",
        "account_hint": "Envoyez le lien du compte.",
        "busy": "⏳ Un téléchargement est en cours.",
        "no_link": "Envoyez un lien valide.",
        "failed": "❌ Échec du téléchargement.",
        "maintenance": "🔧 Maintenance en cours.",
        "unauthorized": "Accès refusé."
    },
    "zh": {
        "welcome": "欢迎使用社交媒体下载器 🌐",
        "hello": "欢迎你 {name} ❤️",
        "send": "发送视频链接或选择服务。",
        "batch": "📥 批量下载",
        "account": "👤 下载账号内容",
        "settings": "⚙️ 设置",
        "owner": "👑 管理员面板",
        "language": "🌍 选择语言：",
        "home": "🏠 首页",
        "choose": "请选择服务：",
        "batch_hint": "最多发送 200 个链接。",
        "account_hint": "请发送公开账号链接。",
        "busy": "⏳ 下载正在进行中。",
        "no_link": "请发送有效链接。",
        "failed": "❌ 下载失败。",
        "maintenance": "🔧 系统维护中。",
        "unauthorized": "无权访问。"
    }
}


def read_json(name):
    path = FILES[name]
    if not path.exists():
        write_json(name, DEFAULTS[name])
    try:
        with path.open("r", encoding="utf-8") as f:
            value = json.load(f)
        if isinstance(value, dict) and isinstance(DEFAULTS[name], dict):
            merged = DEFAULTS[name].copy()
            merged.update(value)
            return merged
        return value
    except Exception:
        logger.exception("Cannot read %s", name)
        return DEFAULTS[name].copy() if isinstance(DEFAULTS[name], dict) else DEFAULTS[name]


def write_json(name, data):
    path = FILES[name]
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(temp, path)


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
    if key not in users:
        users[key] = {
            "name": user.first_name or "",
            "username": user.username or "",
            "language": "ar",
            "joined": int(time.time()),
            "downloads": 0
        }
    else:
        users[key]["name"] = user.first_name or ""
        users[key]["username"] = user.username or ""
    write_json("users", users)


def main_keyboard(uid):
    rows = [
        [InlineKeyboardButton(tr(uid, "batch"), callback_data="batch")],
        [InlineKeyboardButton(tr(uid, "account"), callback_data="account")],
        [InlineKeyboardButton(tr(uid, "settings"), callback_data="settings")]
    ]
    if is_admin(uid):
        rows.append([InlineKeyboardButton(tr(uid, "owner"), callback_data="owner")])
    return InlineKeyboardMarkup(rows)


def back_keyboard(target="owner"):
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data=target)]])


def owner_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🌐 إدارة المنصات", callback_data="admin_platforms"),
            InlineKeyboardButton("⚙️ إعدادات البوت", callback_data="admin_settings")
        ],
        [
            InlineKeyboardButton("🎨 تخصيص الواجهة", callback_data="admin_design"),
            InlineKeyboardButton("📢 الرسائل والإعلانات", callback_data="admin_ads")
        ],
        [
            InlineKeyboardButton("👨‍💻 إدارة المشرفين", callback_data="admin_mods"),
            InlineKeyboardButton("🧰 أدوات الصيانة", callback_data="admin_tools")
        ],
        [
            InlineKeyboardButton("🧪 مختبر التجارب", callback_data="admin_lab"),
            InlineKeyboardButton("🎨 استوديو المحتوى", callback_data="admin_content")
        ],
        [InlineKeyboardButton("🛰️ مركز المراقبة", callback_data="admin_monitor")],
        [InlineKeyboardButton("⬅️ الرئيسية", callback_data="home")]
    ])


def menu(rows, target="owner"):
    rows.append([InlineKeyboardButton("⬅️ رجوع", callback_data=target)])
    return InlineKeyboardMarkup(rows)


async def post_init(app):
    await app.bot.set_my_commands([BotCommand("start", "ابدأ")])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    context.user_data.clear()
    user_record(user)
    settings = read_json("settings")
    if settings.get("maintenance") and not is_admin(user.id):
        return await update.message.reply_text(tr(user.id, "maintenance"))
    if not settings.get("allow_users", True) and not is_admin(user.id):
        return await update.message.reply_text("استقبال المستخدمين مغلق حاليًا.")
    await update.message.reply_text("\u2060", reply_markup=ReplyKeyboardRemove())
    welcome = settings.get("welcome", tr(user.id, "welcome"))
    await update.message.reply_text(
        f"{welcome}\n\n{tr(user.id, 'hello').format(name=user.first_name or '')}\n\n{tr(user.id, 'send')}",
        reply_markup=main_keyboard(user.id)
    )


async def show_owner(q):
    await q.edit_message_text("👑 لوحة المالك\nاختر القسم المطلوب:", reply_markup=owner_keyboard())


async def show_platforms(q):
    p = read_json("platforms")
    names = {
        "youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram",
        "facebook": "Facebook", "twitter": "X / Twitter", "other": "منصات أخرى"
    }
    rows = [
        [InlineKeyboardButton(
            f"{name}: {'🟢 يعمل' if p.get(key, True) else '🔴 متوقف'}",
            callback_data=f"platform_{key}"
        )]
        for key, name in names.items()
    ]
    await q.edit_message_text("🌐 إدارة المنصات\nاضغط على المنصة لتغيير حالتها:", reply_markup=menu(rows))


async def show_settings(q):
    s = read_json("settings")
    rows = [
        [InlineKeyboardButton(f"🎞 الجودة: {s['quality']}p", callback_data="set_quality")],
        [InlineKeyboardButton(f"📦 أقصى حجم: {s['max_size_mb']} MB", callback_data="set_size")],
        [InlineKeyboardButton("📥 الحد الأقصى للروابط: 200", callback_data="batch_info")],
        [InlineKeyboardButton(f"📊 إظهار التقدم: {'نعم' if s['show_progress'] else 'لا'}", callback_data="toggle_progress")],
        [InlineKeyboardButton(f"🔧 الصيانة: {'مفعلة' if s['maintenance'] else 'متوقفة'}", callback_data="toggle_maintenance")],
        [InlineKeyboardButton(f"👥 استقبال المستخدمين: {'مفتوح' if s['allow_users'] else 'مغلق'}", callback_data="toggle_allow_users")]
    ]
    await q.edit_message_text("⚙️ إعدادات البوت\nاختر الإعداد الذي تريد تغييره:", reply_markup=menu(rows))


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
    await q.edit_message_text("🧪 مختبر التجارب\n\nاختر اختبارًا:", reply_markup=menu([
        [InlineKeyboardButton("🔗 اختبار رابط", callback_data="lab_url")],
        [InlineKeyboardButton("📦 فحص محرك yt-dlp", callback_data="lab_engine")]
    ]))


async def show_content(q):
    c = read_json("content")
    await q.edit_message_text(
        "🎨 استوديو المحتوى\n\n📢 الإعلان الحالي:\n" + (c.get("announcement") or "لا يوجد إعلان محفوظ.")[:1000],
        reply_markup=menu([
            [InlineKeyboardButton("✏️ تعديل الإعلان", callback_data="content_announcement")],
            [InlineKeyboardButton("✏️ تعديل رسالة الترحيب", callback_data="design_welcome")]
        ])
    )


async def show_monitor(q):
    users, st = read_json("users"), read_json("stats")
    await q.edit_message_text(
        "🛰️ مركز المراقبة\n\n"
        + f"👥 المستخدمون: {len(users)}\n"
        + f"📥 الناجح: {st.get('downloads', 0)}\n"
        + f"❌ الفاشل: {st.get('failed', 0)}\n"
        + f"👨‍💻 المشرفون: {len(read_json('mods'))}\n"
        + f"📡 المنصات المفعلة: {sum(bool(x) for x in read_json('platforms').values())}",
        reply_markup=back_keyboard()
    )


async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q, uid, data = update.callback_query, update.callback_query.from_user.id, update.callback_query.data or ""
    admin_prefixes = (
        "admin_", "platform_", "set_", "toggle_", "design_",
        "ads_", "mod_", "tool_", "lab_", "content_"
    )
    if data.startswith(admin_prefixes) or data in ("owner", "batch_info"):
        if not is_admin(uid):
            return await q.answer(tr(uid, "unauthorized"), show_alert=True)
    await q.answer()

    if data == "home":
        context.user_data.clear()
        await q.edit_message_text(tr(uid, "home") + "\n" + tr(uid, "choose"), reply_markup=main_keyboard(uid)); return
    if data == "batch":
        context.user_data["mode"] = "batch"
        await q.message.reply_text(tr(uid, "batch_hint")); return
    if data == "account":
        context.user_data["mode"] = "account"
        await q.message.reply_text(tr(uid, "account_hint")); return
    if data == "settings":
        await q.edit_message_text(tr(uid, "language"), reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🇪🇬 العربية", callback_data="lang_ar"), InlineKeyboardButton("🇬🇧 English", callback_data="lang_en")],
            [InlineKeyboardButton("🇫🇷 Français", callback_data="lang_fr"), InlineKeyboardButton("🇨🇳 中文", callback_data="lang_zh")],
            [InlineKeyboardButton("⬅️ رجوع", callback_data="home")]
        ])); return
    if data.startswith("lang_"):
        lang = data[5:]
        if lang in TEXTS:
            u = read_json("users"); u.setdefault(str(uid), {})["language"] = lang; write_json("users", u)
            await q.edit_message_text(TEXTS[lang]["welcome"], reply_markup=main_keyboard(uid))
        return
    if data == "owner": await show_owner(q); return
    if data == "admin_platforms": await show_platforms(q); return
    if data.startswith("platform_"):
        key = data[9:]; p = read_json("platforms")
        if key in p: p[key] = not p[key]; write_json("platforms", p)
        await show_platforms(q); return
    if data == "admin_settings": await show_settings(q); return
    if data == "batch_info":
        await q.answer("الحد ثابت: 200 رابط في الرسالة الواحدة.", show_alert=True); return
    if data == "set_quality":
        await q.edit_message_text("اختر الجودة الافتراضية:", reply_markup=menu([
            [InlineKeyboardButton(x, callback_data="quality_" + v)]
            for x, v in [("360p", "360"), ("480p", "480"), ("720p", "720"), ("1080p", "1080"), ("أفضل جودة متاحة", "best")]
        ])); return
    if data.startswith("quality_"):
        s = read_json("settings"); s["quality"] = data[8:]; write_json("settings", s); await show_settings(q); return
    if data == "set_size":
        context.user_data["waiting"] = data
        await q.message.reply_text("أرسل الحد الأقصى للحجم بالميجابايت (حتى 49):"); return
    if data.startswith("toggle_"):
        key = data[7:]
        if key == "progress": key = "show_progress"
        s = read_json("settings")
        if key in ("show_progress", "maintenance", "allow_users"): s[key] = not s.get(key, False); write_json("settings", s)
        await show_settings(q); return
    if data == "admin_design": await show_design(q); return
    if data in ("design_welcome", "design_name"):
        context.user_data["waiting"] = data; await q.message.reply_text("أرسل النص الجديد الآن:"); return
    if data == "admin_ads": await show_ads(q); return
    if data in ("ads_broadcast", "ads_save", "content_announcement"):
        context.user_data["waiting"] = data; await q.message.reply_text("أرسل نص الرسالة الآن:"); return
    if data == "ads_send":
        announcement = read_json("content").get("announcement", "")
        if not announcement: await q.message.reply_text("لا يوجد إعلان محفوظ."); return
        sent, failed = await broadcast(context, announcement)
        await q.message.reply_text(f"انتهى الإرسال.\nنجح: {sent}\nفشل: {failed}"); return
    if data == "admin_mods": await show_mods(q); return
    if data in ("mod_add", "mod_remove"):
        context.user_data["waiting"] = data; await q.message.reply_text("أرسل Telegram User ID الرقمي:"); return
    if data == "admin_tools": await show_tools(q); return
    if data == "tool_backup":
        path = BACKUPS / f"backup_{int(time.time())}.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, p in FILES.items():
                if p.exists(): z.write(p, p.relative_to(BASE))
        try:
            with path.open("rb") as f: await q.message.reply_document(f, filename=path.name, caption="💾 النسخة الاحتياطية")
        finally: path.unlink(missing_ok=True)
        return
    if data == "tool_clean":
        removed = 0
        for p in DATA.glob("tmp_*"):
            if p.is_file(): p.unlink(missing_ok=True); removed += 1
        await q.message.reply_text(f"🧹 انتهى التنظيف. الملفات المحذوفة: {removed}"); return
    if data == "tool_check":
        missing = [n for n, p in FILES.items() if not p.exists()]
        await q.message.reply_text("✅ ملفات البيانات الأساسية سليمة." if not missing else "الملفات الناقصة: " + ", ".join(missing)); return
    if data == "tool_export":
        path = DATA / "users_export.json"
        with path.open("w", encoding="utf-8") as f: json.dump(read_json("users"), f, ensure_ascii=False, indent=2)
        try:
            with path.open("rb") as f: await q.message.reply_document(f, filename=path.name)
        finally: path.unlink(missing_ok=True)
        return
    if data == "admin_lab": await show_lab(q); return
    if data == "lab_url":
        context.user_data["waiting"] = data; await q.message.reply_text("أرسل رابط الفيديو لاختباره:"); return
    if data == "lab_engine":
        await q.message.reply_text(f"yt-dlp: {yt_dlp.version.__version__}\nمحرك التحميل: جاهز ✅"); return
    if data == "admin_content": await show_content(q); return
    if data == "admin_monitor": await show_monitor(q); return
    if data.startswith("acct_"):
        await account_control(q, context, data); return


def extract_urls(text):
    if not text: return []
    found = re.findall(r'https?://[^\s<>]+', text)
    out = []
    for u in found:
        u = u.rstrip(".,،؛!؟)]}")
        parsed = urlparse(u)
        if parsed.scheme in ("http", "https") and parsed.netloc and u not in out: out.append(u)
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
        if any(host == d or host.endswith("." + d) for d in domains): return p.get(key, True)
    return p.get("other", True)


def ydl_format(quality):
    if quality == "best": return "best[ext=mp4]/best"
    return f"best[height<={quality}][ext=mp4]/best[height<={quality}]/best"


def download_video(url, folder, progress_queue=None, maximum_retries=1):
    s = read_json("settings")
    quality = str(s.get("quality", "720"))
    maximum = int(s.get("max_size_mb", 49)) * 1024 * 1024

    def hook(d):
        if progress_queue is not None and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                pct = max(0, min(100, int(d.get("downloaded_bytes", 0) * 100 / total)))
                try: progress_queue.put_nowait((pct, d.get("speed")))
                except Exception: pass
        elif progress_queue is not None and d.get("status") == "finished":
            try: progress_queue.put_nowait((100, None))
            except Exception: pass

    opts = {
        "outtmpl": str(Path(folder) / "media_%(id)s.%(ext)s"),
        "format": ydl_format(quality), "noplaylist": True, "max_filesize": maximum,
        "socket_timeout": 20, "retries": maximum_retries, "fragment_retries": maximum_retries,
        "concurrent_fragment_downloads": 1, "quiet": True, "no_warnings": True,
        "restrictfilenames": True, "cachedir": False, "nopart": False,
        "progress_hooks": [hook], "overwrites": True
    }
    with yt_dlp.YoutubeDL(opts) as ydl: info = ydl.extract_info(url, download=True)
    files = [p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov", ".m4v"}]
    if not files: raise RuntimeError("لم يتم العثور على الفيديو")
    video = max(files, key=lambda p: p.stat().st_size)
    if video.stat().st_size > maximum: raise RuntimeError("الفيديو أكبر من الحد المسموح")
    return str(video), info.get("title", "Video")


async def update_stats(success):
    st = read_json("stats"); key = "downloads" if success else "failed"
    st[key] = st.get(key, 0) + 1; write_json("stats", st)


async def send_download(context, chat_id, url, status, index=None, total=None):
    if not platform_allowed(url): raise RuntimeError("المنصة متوقفة من الإدارة")
    progress_q = queue.Queue(maxsize=8); done = threading.Event()

    async def progress_pump():
        last = -1
        while not done.is_set():
            latest = None
            try:
                while True: latest = progress_q.get_nowait()
            except queue.Empty: pass
            if latest and latest[0] != last:
                last = latest[0]
                label = f"🎞 الفيديو {index}/{total}\n" if index and total else ""
                try: await status.edit_text(label + f"⬇️ جاري التحميل: {last}%")
                except Exception: pass
            await asyncio.sleep(0.8)

    pump = asyncio.create_task(progress_pump())
    try:
        label = f"🎞 الفيديو {index}/{total}\n" if index and total else ""
        await status.edit_text(label + "🔎 جاري تحليل الرابط...")
        with tempfile.TemporaryDirectory(prefix="social_", dir=str(DATA)) as folder:
            path, title = await asyncio.to_thread(download_video, url, folder, progress_q, 1)
            await status.edit_text(label + "📤 اكتمل التحميل، جاري الإرسال...")
            with open(path, "rb") as f:
                await context.bot.send_video(
                    chat_id=chat_id, video=f, caption=f"✅ تم التحميل بنجاح\n🎬 {title[:700]}",
                    supports_streaming=True, read_timeout=180, write_timeout=180, connect_timeout=30
                )
        await update_stats(True)
        users = read_json("users"); key = str(chat_id)
        if key in users:
            users[key]["downloads"] = users[key].get("downloads", 0) + 1
            write_json("users", users)
        return True
    finally:
        done.set()
        await asyncio.gather(pump, return_exceptions=True)


async def broadcast(context, message):
    users = read_json("users"); sent = failed = 0
    for uid in list(users):
        try:
            await context.bot.send_message(chat_id=int(uid), text=message); sent += 1
            await asyncio.sleep(0.05)
        except Exception: failed += 1
    return sent, failed


async def retry_worker(context, chat_id, status, retry_q, failed_map, progress_state):
    while True:
        item = await retry_q.get()
        if item is None:
            retry_q.task_done(); break
        job_id, url = item; recovered = False
        for attempt in range(1, 6):
            try:
                await status.edit_text(
                    f"🔁 إعادة محاولة رابط فاشل\nالمحاولة {attempt}/5\n"
                    f"الروابط الأساسية: {progress_state['done']}/{progress_state['total']}"
                )
                await send_download(context, chat_id, url, status)
                failed_map.pop(job_id, None); recovered = True; break
            except Exception as e:
                logger.warning("Retry %s attempt %s failed: %s", job_id, attempt, e)
                await update_stats(False); await asyncio.sleep(min(attempt * 2, 10))
        if not recovered: failed_map[job_id] = url
        retry_q.task_done()


async def process_batch(update, context, urls):
    uid = update.effective_user.id; chat_id = update.effective_chat.id
    status = await update.effective_message.reply_text("🚀 بدء معالجة الروابط...")
    retry_q = asyncio.Queue(maxsize=200); failed_map = {}
    progress = {"done": 0, "total": len(urls)}
    worker = asyncio.create_task(retry_worker(context, chat_id, status, retry_q, failed_map, progress))
    try:
        for index, url in enumerate(urls, 1):
            progress["done"] = index - 1
            if not platform_allowed(url):
                failed_map[str(index)] = url
                await status.edit_text(f"⛔ الفيديو {index}/{len(urls)}: المنصة متوقفة.\nسيتم متابعة بقية الروابط.")
                await update_stats(False); progress["done"] = index; continue
            try:
                await send_download(context, chat_id, url, status, index, len(urls))
            except Exception as e:
                logger.warning("Primary download %s failed: %s", index, e)
                await update_stats(False); await retry_q.put((str(index), url))
            progress["done"] = index
        await status.edit_text("⏳ انتهى التحميل الأساسي. جاري إنهاء محاولات الروابط المتعثرة...")
        await retry_q.join(); await retry_q.put(None); await worker
        if failed_map:
            lines = [f"{i}. {u}" for i, u in sorted(failed_map.items(), key=lambda x: int(x[0]))]
            chunks = []; current = ""
            for line in lines:
                if len(current) + len(line) + 1 > 3500: chunks.append(current); current = ""
                current += line + "\n"
            if current: chunks.append(current)
            await status.edit_text("⚠️ انتهت العملية. بعض الروابط لم تنجح بعد إعادة المحاولة.")
            for chunk in chunks: await context.bot.send_message(chat_id=chat_id, text="❌ روابط فشل تحميلها نهائيًا:\n" + chunk)
        else:
            await status.edit_text(f"✅ اكتملت العملية بنجاح.\n📥 عدد الروابط: {len(urls)}")
    finally:
        if not worker.done():
            await retry_q.put(None); await asyncio.gather(worker, return_exceptions=True)


async def extract_account_page(url, start_index, count=20):
    def work():
        opts = {
            "quiet": True, "no_warnings": True, "extract_flat": "in_playlist",
            "playliststart": start_index + 1, "playlistend": start_index + count,
            "socket_timeout": 25, "skip_download": True, "ignoreerrors": True
        }
        with yt_dlp.YoutubeDL(opts) as ydl: return ydl.extract_info(url, download=False)
    info = await asyncio.to_thread(work); entries = info.get("entries") or []; result = []
    for entry in entries:
        if not entry: continue
        video_url = entry.get("webpage_url") or entry.get("url")
        if video_url and str(video_url).startswith("http"): result.append(video_url)
        elif entry.get("id") and entry.get("ie_key"): result.append({"id": entry["id"], "ie_key": entry["ie_key"]})
    return result


async def account_control(q, context, data):
    uid = q.from_user.id; sessions = read_json("account_sessions"); session = sessions.get(str(uid))
    parts = data.split("_", 2)
    if len(parts) != 3: return await q.answer("زر غير صالح.", show_alert=True)
    action, token = parts[1], parts[2]
    if not session or session.get("token") != token:
        return await q.answer("هذه الجلسة لم تعد نشطة.", show_alert=True)
    if action == "cancel":
        session["status"] = "paused"; write_json("account_sessions", sessions)
        await q.edit_message_text("⏸ تم إيقاف الجلب. يمكنك إرسال نفس رابط الحساب لاستكماله من الفيديو " + str(session.get("next_index", 0) + 1) + ".")
        return
    if action == "continue":
        if uid in active_downloads: return await q.answer("العملية تعمل بالفعل.", show_alert=True)
        await q.answer(); session["status"] = "running"; write_json("account_sessions", sessions)
        asyncio.create_task(run_account(context, uid, session["url"], session["token"], resume=True))


async def run_account(context, uid, url, token, resume=False):
    active_downloads.add(uid); chat_id = uid
    sessions = read_json("account_sessions"); session = sessions.get(str(uid))
    if not session or session.get("token") != token:
        active_downloads.discard(uid); return
    status = await context.bot.send_message(chat_id=chat_id, text="🔎 جاري فحص الحساب العام...")
    try:
        start_index = int(session.get("next_index", 0)) if resume else 0
        try: entries = await extract_account_page(url, start_index, 20)
        except Exception as e:
            logger.warning("Account extraction failed: %s", e)
            await status.edit_text("❌ تعذر استخراج محتوى الحساب. قد لا تدعم المنصة جلب الحسابات العامة.")
            return
        if not entries:
            session["status"] = "finished"; sessions[str(uid)] = session; write_json("account_sessions", sessions)
            await status.edit_text("✅ لا توجد فيديوهات إضافية متاحة في الحساب."); return
        sent = 0
        for offset, item in enumerate(entries):
            sessions = read_json("account_sessions"); current = sessions.get(str(uid))
            if not current or current.get("token") != token or current.get("status") == "paused":
                await status.edit_text("⏸ تم إيقاف الجلسة."); return
            if isinstance(item, dict):
                index = start_index + offset + 1
                await status.edit_text(f"⚠️ تعذر تحديد رابط الفيديو رقم {index} من نتائج المنصة؛ تم تجاوزه.")
                current["next_index"] = index; sessions[str(uid)] = current; write_json("account_sessions", sessions); continue
            video_url = item; index = start_index + offset + 1
            try: await send_download(context, chat_id, video_url, status, index, None)
            except Exception as e:
                logger.warning("Account item %s failed: %s", index, e); await update_stats(False)
            current["next_index"] = index; current["sent_count"] = current.get("sent_count", 0) + 1
            sessions[str(uid)] = current; write_json("account_sessions", sessions); sent += 1
        sessions = read_json("account_sessions"); current = sessions.get(str(uid))
        if not current or current.get("token") != token: return
        current["status"] = "paused"; write_json("account_sessions", sessions)
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("▶️ استمرار", callback_data=f"acct_continue_{token}"),
            InlineKeyboardButton("❌ إلغاء", callback_data=f"acct_cancel_{token}")
        ]])
        await status.edit_text(
            f"✅ انتهت الدفعة الحالية.\n📥 تمت معالجة {sent} فيديو.\n📍 نقطة الاستكمال: {current['next_index'] + 1}",
            reply_markup=kb
        )
    finally:
        active_downloads.discard(uid)


async def handle_waiting(update, context, text):
    action = context.user_data.pop("waiting", None)
    if not action: return False
    if action == "set_size":
        try:
            value = int(text)
            if value < 1: raise ValueError
            s = read_json("settings"); s["max_size_mb"] = min(value, 49); write_json("settings", s)
            await update.message.reply_text("✅ تم حفظ الإعداد.")
        except ValueError: await update.message.reply_text("أرسل رقمًا صحيحًا موجبًا.")
        return True
    if action == "design_welcome":
        s = read_json("settings"); s["welcome"] = text[:3000]; write_json("settings", s)
        await update.message.reply_text("✅ تم تحديث رسالة الترحيب."); return True
    if action == "design_name":
        s = read_json("settings"); s["bot_name"] = text[:100]; write_json("settings", s)
        await update.message.reply_text("✅ تم حفظ الاسم المعروض."); return True
    if action in ("ads_save", "content_announcement"):
        c = read_json("content"); c["announcement"] = text[:4000]; write_json("content", c)
        await update.message.reply_text("✅ تم حفظ الإعلان."); return True
    if action == "ads_broadcast":
        status = await update.message.reply_text("📢 جاري إرسال الإعلان...")
        sent, failed = await broadcast(context, text)
        await status.edit_text(f"✅ انتهى البث.\n📨 تم الإرسال: {sent}\n❌ تعذر الإرسال: {failed}"); return True
    if action in ("mod_add", "mod_remove"):
        try:
            target = int(text)
            if target <= 0: raise ValueError
            mods = read_json("mods")
            if action == "mod_add":
                if target == OWNER_ID: await update.message.reply_text("هذا المستخدم هو المالك بالفعل.")
                elif target not in mods:
                    mods.append(target); write_json("mods", mods); await update.message.reply_text("✅ تمت إضافة المشرف.")
                else: await update.message.reply_text("المستخدم مشرف بالفعل.")
            elif target in mods:
                mods.remove(target); write_json("mods", mods); await update.message.reply_text("✅ تم حذف المشرف.")
            else: await update.message.reply_text("هذا المستخدم ليس مشرفًا.")
        except ValueError: await update.message.reply_text("أرسل User ID رقميًا صحيحًا.")
        return True
    if action == "lab_url":
        urls = extract_urls(text)
        if not urls: await update.message.reply_text("الرابط غير صحيح."); return True
        try:
            def inspect():
                with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "socket_timeout": 20}) as ydl:
                    return ydl.extract_info(urls[0], download=False)
            info = await asyncio.to_thread(inspect)
            await update.message.reply_text(
                "✅ الرابط قابل للتحليل.\n\n"
                f"🎬 العنوان: {info.get('title', 'غير معروف')}\n"
                f"📡 المنصة: {info.get('extractor', 'غير معروف')}\n"
                f"⏱ المدة: {info.get('duration', 0)} ثانية"
            )
        except Exception: await update.message.reply_text("❌ تعذر تحليل الرابط. قد يكون خاصًا أو غير مدعوم.")
        return True
    return False


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user; msg = update.effective_message; uid = user.id
    user_record(user)
    if not is_admin(uid):
        s = read_json("settings")
        if not s.get("allow_users", True): return await msg.reply_text("استقبال المستخدمين مغلق حاليًا.")
        if s.get("maintenance"): return await msg.reply_text(tr(uid, "maintenance"))
    text = (msg.text or "").strip()
    if context.user_data.get("waiting"):
        if not is_admin(uid): context.user_data.pop("waiting", None)
        elif await handle_waiting(update, context, text): return
    urls = extract_urls(text)
    if not urls: return await msg.reply_text(tr(uid, "no_link"))
    if uid in active_downloads: return await msg.reply_text(tr(uid, "busy"))
    mode = context.user_data.pop("mode", None)
    if mode == "account":
        url = urls[0]
        if not platform_allowed(url): return await msg.reply_text("⛔ هذه المنصة متوقفة حاليًا.")
        sessions = read_json("account_sessions"); old = sessions.get(str(uid))
        normalized = url.rstrip("/").split("?")[0]
        if old and old.get("normalized_url") == normalized and old.get("status") == "paused":
            token = old["token"]; old["status"] = "running"; sessions[str(uid)] = old; write_json("account_sessions", sessions)
            asyncio.create_task(run_account(context, uid, old["url"], token, resume=True))
        else:
            import secrets
            token = secrets.token_hex(5)
            sessions[str(uid)] = {
                "url": url, "normalized_url": normalized, "next_index": 0,
                "sent_count": 0, "status": "running", "token": token, "created": int(time.time())
            }
            write_json("account_sessions", sessions)
            asyncio.create_task(run_account(context, uid, url, token, resume=False))
        await msg.reply_text("🚀 بدأت جلسة جلب الحساب. ستظهر أزرار الاستمرار والإلغاء بعد كل 20 فيديو.")
        return
    if len(urls) > 200: return await msg.reply_text("❌ الحد الأقصى هو 200 رابط في الرسالة الواحدة.")
    if len(urls) > 1 and mode != "batch": return await msg.reply_text("لتحميل عدة روابط اضغط زر تحميل دفعة واحدة أولًا.")
    active_downloads.add(uid)
    try: await process_batch(update, context, urls)
    finally: active_downloads.discard(uid)


async def error_handler(update, context):
    logger.error("Application error", exc_info=context.error)


def cleanup_old_temp():
    cutoff = time.time() - 6 * 3600
    for p in DATA.glob("social_*"):
        try:
            if p.is_dir() and p.stat().st_mtime < cutoff: shutil.rmtree(p, ignore_errors=True)
        except OSError: pass


def main():
    if not TOKEN or not OWNER_ID:
        raise RuntimeError("تحقق من BOT_TOKEN و OWNER_ID في ملف .env")
    cleanup_old_temp()
    for name in FILES: read_json(name)
    sessions = read_json("account_sessions"); changed = False
    for session in sessions.values():
        if session.get("status") == "running": session["status"] = "paused"; changed = True
    if changed: write_json("account_sessions", sessions)
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(callbacks))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_error_handler(error_handler)
    print("=" * 45)
    print("Social Media Downloader")
    print("Bot is running...")
    print("=" * 45)
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
