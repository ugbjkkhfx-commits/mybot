import runpy

ns = runpy.run_path("main.py", run_name="__railway_start__")

# If the current main.py is missing text handlers, use the complete backup module.
if "handle_message" not in ns:
    ns = runpy.run_path("main-backup.py", run_name="__railway_fallback__")

TOKEN = ns["TOKEN"]
OWNER_ID = ns["OWNER_ID"]
FILES = ns["FILES"]
Application = ns["Application"]
CommandHandler = ns["CommandHandler"]
CallbackQueryHandler = ns["CallbackQueryHandler"]
MessageHandler = ns["MessageHandler"]
filters = ns["filters"]

if not TOKEN or not OWNER_ID:
    raise RuntimeError("تحقق من BOT_TOKEN و OWNER_ID في متغيرات Railway")

for name in FILES:
    ns["read_json"](name)

if "cleanup_old_temp" in ns:
    try:
        ns["cleanup_old_temp"]()
    except Exception:
        ns["logger"].exception("Temporary cleanup failed")

if "backup_data" in ns:
    try:
        ns["backup_data"]()
    except Exception:
        ns["logger"].exception("Automatic backup failed")

sessions = ns["read_json"]("account_sessions")
changed = False
for session in sessions.values():
    if session.get("status") == "running":
        session["status"] = "paused"
        changed = True
if changed:
    ns["write_json"]("account_sessions", sessions)

app = Application.builder().token(TOKEN).post_init(ns["post_init"]).build()
app.add_handler(CommandHandler("start", ns["start"]))
app.add_handler(CallbackQueryHandler(ns["callbacks"]))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, ns["handle_message"]))
app.add_error_handler(ns["error_handler"])

print("=" * 45)
print("Social Media Downloader")
print("Bot is running...")
print("=" * 45)
app.run_polling(drop_pending_updates=True)
