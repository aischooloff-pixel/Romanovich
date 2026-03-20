import os
import threading
import httpx
from http.server import HTTPServer, BaseHTTPRequestHandler
from dotenv import load_dotenv, set_key
from telegram import Update
from telegram.ext import ApplicationBuilder, MessageHandler, CommandHandler, filters, ContextTypes

ENV_PATH = ".env"

def setup_env():
    """Ask user to fill missing .env values on first run."""
    load_dotenv(ENV_PATH)

    keys = {
        "TELEGRAM_TOKEN": "Telegram Bot Token (от @BotFather)",
        "OPENROUTER_API_KEY": "OpenRouter API Key (openrouter.ai)",
        "ADMIN_ID": "Твой Telegram User ID (можно узнать у @userinfobot)",
    }

    changed = False
    for key, label in keys.items():
        val = os.getenv(key, "").strip()
        if not val:
            val = input(f"  Введи {label}: ").strip()
            set_key(ENV_PATH, key, val)
            os.environ[key] = val
            changed = True

    if changed:
        print("\n  .env сохранён. Запускаю бота...\n")

setup_env()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
ADMIN_ID = int(os.getenv("ADMIN_ID"))

system_prompt = None
history: dict[int, list[dict]] = {}


# --- Keep-alive ---

class PingHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")
    def log_message(self, format, *args):
        pass

def run_keep_alive():
    HTTPServer(("0.0.0.0", 8080), PingHandler).serve_forever()


# --- OpenRouter ---

async def call_openrouter(user_id: int) -> str | None:
    messages = [{"role": "system", "content": system_prompt}] + history[user_id]
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://replit.com",
                },
                json={
                    "model": "mistralai/mistral-7b-instruct",
                    "messages": messages,
                    "max_tokens": 400,
                    "temperature": 0.9,
                },
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


# --- Handlers ---

async def handle_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global system_prompt

    if update.message.from_user.id != ADMIN_ID:
        return

    text = update.message.text or ""
    parts = text.split(None, 1)

    if len(parts) < 2 or not parts[1].strip():
        if system_prompt:
            await update.message.reply_text(f"текущий промпт:\n{system_prompt}")
        else:
            await update.message.reply_text("промпт не задан")
        return

    system_prompt = parts[1]
    await update.message.reply_text("промпт сохранён")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    text = update.message.text or ""

    if not system_prompt:
        await update.message.reply_text("скоро буду готов")
        return

    if user_id not in history:
        history[user_id] = []

    history[user_id].append({"role": "user", "content": text})
    if len(history[user_id]) > 10:
        history[user_id] = history[user_id][-10:]

    reply = await call_openrouter(user_id)

    if reply is None:
        await update.message.reply_text("что-то лагает, напиши позже")
        return

    history[user_id].append({"role": "assistant", "content": reply})
    await update.message.reply_text(reply)


# --- Main ---

def main():
    threading.Thread(target=run_keep_alive, daemon=True).start()
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("prompt", handle_prompt))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("Бот запущен")
    app.run_polling()

if __name__ == "__main__":
    main()
