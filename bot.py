"""PUMP AI Telegram bot — new-token monitoring and paper mode only."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from decimal import Decimal, InvalidOperation
from html import escape

import websockets
from dotenv import load_dotenv
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes

load_dotenv()

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("pump-ai")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
SIMULATION_MODE = os.getenv("SIMULATION_MODE", "true").lower() == "true"
PUMPPORTAL_WS = "wss://pumpportal.fun/api/data"

try:
    START_BALANCE = Decimal(os.getenv("START_BALANCE_USD", "20"))
except InvalidOperation:
    raise ValueError("START_BALANCE_USD must be a valid number")

# Starter balances and monitor subscriptions are in memory and reset on restart.
balances: dict[int, Decimal] = {}


def user_balance(user_id: int) -> Decimal:
    return balances.setdefault(user_id, START_BALANCE)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "PUMP AI подключён. Работает только симуляция.\n"
            "Команды: /balance, /status, /monitor_on, /monitor_off, /help"
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "/start — запуск\n"
            "/balance — виртуальный баланс\n"
            "/status — режим и мониторинг\n"
            "/monitor_on — включить уведомления о новых токенах\n"
            "/monitor_off — выключить уведомления\n"
            "/help — список команд"
        )


async def balance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user and update.message:
        amount = user_balance(update.effective_user.id)
        await update.message.reply_text(f"Симуляционный баланс: ${amount:.2f}")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        subscribers = context.application.bot_data.get("monitor_subscribers", set())
        enabled = bool(update.effective_chat and update.effective_chat.id in subscribers)
        mode = "SIMULATION" if SIMULATION_MODE else "UNSUPPORTED LIVE MODE"
        await update.message.reply_text(
            f"PUMP AI status: запущен\n"
            f"Режим: {mode}\n"
            f"Стартовый виртуальный депозит: ${START_BALANCE:.2f}\n"
            f"Мониторинг новых токенов: {'включён' if enabled else 'выключен'}\n"
            "Реальные сделки: отключены"
        )


async def monitor_on(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat and update.message:
        subscribers = context.application.bot_data.setdefault("monitor_subscribers", set())
        subscribers.add(update.effective_chat.id)
        await update.message.reply_text(
            "Мониторинг включён. Буду присылать уведомления о новых токенах Pump.fun.\n"
            "Отключить: /monitor_off"
        )


async def monitor_off(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat and update.message:
        subscribers = context.application.bot_data.setdefault("monitor_subscribers", set())
        subscribers.discard(update.effective_chat.id)
        await update.message.reply_text("Уведомления о новых токенах выключены.")


def format_token_event(event: dict) -> str:
    name = str(event.get("name") or "Без названия")[:80]
    symbol = str(event.get("symbol") or "—")[:20]
    mint = str(event.get("mint") or "")
    market_cap = event.get("marketCapSol")
    initial_sol = event.get("solAmount")
    lines = [
        "🆕 Новый токен Pump.fun",
        f"Название: {name}",
        f"Тикер: {symbol}",
    ]
    if market_cap is not None:
        lines.append(f"Капитализация: {market_cap} SOL")
    if initial_sol is not None:
        lines.append(f"Начальная покупка: {initial_sol} SOL")
    if mint:
        lines.extend([f"Адрес: {mint}", f"Открыть: https://pump.fun/coin/{mint}"])
    lines.append("Режим PUMP AI: только наблюдение, без покупки.")
    return "\n".join(lines)


async def pumpportal_listener(application: Application) -> None:
    """One WebSocket connection for the free new-token stream; reconnect on failure."""
    while True:
        try:
            logger.info("Connecting to PumpPortal new-token stream")
            async with websockets.connect(
                PUMPPORTAL_WS, ping_interval=20, ping_timeout=20, close_timeout=10
            ) as websocket:
                await websocket.send(json.dumps({"method": "subscribeNewToken"}))
                logger.info("Subscribed to PumpPortal new-token stream")
                async for raw_message in websocket:
                    try:
                        event = json.loads(raw_message)
                    except (json.JSONDecodeError, TypeError):
                        logger.warning("Ignoring non-JSON PumpPortal message")
                        continue
                    if not isinstance(event, dict) or not event.get("mint"):
                        continue
                    subscribers = list(application.bot_data.get("monitor_subscribers", set()))
                    if not subscribers:
                        continue
                    message = format_token_event(event)
                    for chat_id in subscribers:
                        try:
                            await application.bot.send_message(chat_id=chat_id, text=message)
                        except TelegramError:
                            logger.exception("Could not send token alert to chat %s", chat_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("PumpPortal stream disconnected; retrying in 5 seconds")
            await asyncio.sleep(5)


async def post_init(application: Application) -> None:
    application.bot_data["monitor_subscribers"] = set()
    application.bot_data["pumpportal_task"] = asyncio.create_task(
        pumpportal_listener(application)
    )


async def post_shutdown(application: Application) -> None:
    task = application.bot_data.get("pumpportal_task")
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


def main() -> None:
    if not TOKEN:
        raise RuntimeError("Не задан TELEGRAM_BOT_TOKEN. Добавь переменную в Railway.")
    if not SIMULATION_MODE:
        raise RuntimeError(
            "Эта версия поддерживает только SIMULATION_MODE=true. "
            "Реальная торговля не реализована."
        )

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("balance", balance))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("monitor_on", monitor_on))
    app.add_handler(CommandHandler("monitor_off", monitor_off))

    logger.info("PUMP AI starting in simulation mode")
    app.run_polling()


if __name__ == "__main__":
    main()
