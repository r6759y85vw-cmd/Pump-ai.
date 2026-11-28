"""PUMP AI Telegram starter — simulation only; no blockchain transactions."""
from __future__ import annotations

import logging
import os
from decimal import Decimal, InvalidOperation

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

load_dotenv()

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("pump-ai")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
SIMULATION_MODE = os.getenv("SIMULATION_MODE", "true").lower() == "true"

try:
    START_BALANCE = Decimal(os.getenv("START_BALANCE_USD", "20"))
except InvalidOperation:
    raise ValueError("START_BALANCE_USD must be a valid number")

# In-memory paper balance for the starter version. It resets on restart.
balances: dict[int, Decimal] = {}


def user_balance(user_id: int) -> Decimal:
    return balances.setdefault(user_id, START_BALANCE)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "PUMP AI подключён. Сейчас работает только симуляция.\n"
            "Команды: /balance, /status, /help"
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "/start — запуск\n"
            "/balance — виртуальный баланс\n"
            "/status — режим работы\n"
            "/help — список команд"
        )


async def balance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user and update.message:
        amount = user_balance(update.effective_user.id)
        await update.message.reply_text(f"Симуляционный баланс: ${amount:.2f}")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        mode = "SIMULATION" if SIMULATION_MODE else "UNSUPPORTED LIVE MODE"
        await update.message.reply_text(
            f"PUMP AI status: запущен\n"
            f"Режим: {mode}\n"
            f"Стартовый виртуальный депозит: ${START_BALANCE:.2f}\n"
            "Реальные сделки: отключены"
        )


def main() -> None:
    if not TOKEN:
        raise RuntimeError(
            "Не задан TELEGRAM_BOT_TOKEN. Создай .env на основе .env.example."
        )
    if not SIMULATION_MODE:
        raise RuntimeError(
            "Эта версия поддерживает только SIMULATION_MODE=true. "
            "Реальная торговля не реализована."
        )

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("balance", balance))
    app.add_handler(CommandHandler("status", status))

    logger.info("PUMP AI starting in simulation mode")
    app.run_polling()


if __name__ == "__main__":
    main()
