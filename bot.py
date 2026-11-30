"""PUMP AI Telegram bot — monitoring and virtual paper trading only."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import time
from decimal import Decimal, InvalidOperation
from html import escape

import websockets
from dotenv import load_dotenv
from telegram import BotCommand, Update
from telegram.error import RetryAfter, TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes

from ai_analyst import analyze_token_with_ai, ai_is_configured, GIGACHAT_MODEL
from agent_team import MarketScannerAgent, PortfolioManagerAgent, RiskManagerAgent
from market_intelligence import MarketIntelligenceAgent
from holder_analysis import HolderAnalysisAgent
from queue_management import enqueue_latest

from analytics import (
    fetch_market_data, get_portfolio, get_trade_history, init_db, manual_paper_sell,
    open_paper_position, paper_entry_skip_reason, score_market_data,
    set_paper_enabled, update_position_price,
)

load_dotenv()
logging.basicConfig(format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
                    level=logging.INFO)
logger = logging.getLogger("pump-ai")
market_scanner = MarketScannerAgent()
risk_manager = RiskManagerAgent()
portfolio_manager = PortfolioManagerAgent()
market_intelligence_agent = MarketIntelligenceAgent(max_gap_seconds=90)
holder_analysis_agent = HolderAnalysisAgent()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
SIMULATION_MODE = os.getenv("SIMULATION_MODE", "true").lower() == "true"
PUMPPORTAL_WS = "wss://pumpportal.fun/api/data"
ANALYSIS_WORKERS = max(1, min(10, int(os.getenv("ANALYSIS_WORKERS", "5"))))
ANALYSIS_QUEUE_SIZE = max(100, min(1000, int(os.getenv("ANALYSIS_QUEUE_SIZE", "300"))))

try:
    START_BALANCE = Decimal(os.getenv("START_BALANCE_USD", "100"))
except InvalidOperation:
    raise ValueError("START_BALANCE_USD must be a valid number")

def _chat_id(update: Update):
    return update.effective_chat.id if update.effective_chat else None

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "PUMP AI подключён. Только наблюдение и виртуальная симуляция.\n"
            "Команды: /balance, /status, /monitor_on, /monitor_off, "
            "/paper_on, /paper_off, /portfolio, /info, /paper_sell MINT, /help")

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "/start — запуск\n/balance — свободный виртуальный баланс\n"
            "/status — режим и мониторинг\n/ai_status — состояние ИИ\n/monitor_on — включить новые токены\n"
            "/monitor_off — выключить уведомления\n"
            "/paper_on — включить автоматические виртуальные сделки\n"
            "/paper_off — выключить новые виртуальные входы\n"
            "/portfolio — виртуальный портфель и открытые позиции\n"
            "/info — история виртуальных сделок и общий результат\n"
            "/paper_sell MINT — закрыть виртуальную позицию по адресу токена\n"
            "/help — список команд")

async def balance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if _chat_id(update) is not None and update.message:
        p = get_portfolio(_chat_id(update), float(START_BALANCE))
        await update.message.reply_text(f"Свободный виртуальный баланс: ${p['balance']:.2f}")

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        chat_id = _chat_id(update)
        p = get_portfolio(chat_id, float(START_BALANCE)) if chat_id is not None else None
        subscribers = context.application.bot_data.get("monitor_subscribers", set())
        enabled = bool(chat_id in subscribers) if chat_id is not None else False
        await update.message.reply_text(
            "PUMP AI: работает\nРежим: SIMULATION ONLY\n"
            f"Стартовый виртуальный депозит: ${START_BALANCE:.2f}\n"
            f"Мониторинг новых токенов: {'включён' if enabled else 'выключен'}\n"
            f"Автосимуляция: {'включена' if p and p['paper_enabled'] else 'выключена'}\n"
            f"ИИ-анализ: {'подключён' if ai_is_configured() else 'не настроен — входы заблокированы'} ({GIGACHAT_MODEL})\n"
            "Реальные сделки, кошельки и транзакции: отсутствуют")

async def monitor_on(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = _chat_id(update)
    if chat_id is not None and update.message:
        context.application.bot_data.setdefault("monitor_subscribers", set()).add(chat_id)
        await update.message.reply_text("Мониторинг новых токенов включён. Только уведомления.")

async def monitor_off(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = _chat_id(update)
    if chat_id is not None and update.message:
        context.application.bot_data.setdefault("monitor_subscribers", set()).discard(chat_id)
        await update.message.reply_text("Уведомления о новых токенах выключены.")

async def paper_on(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = _chat_id(update)
    if chat_id is not None and update.message:
        set_paper_enabled(chat_id, float(START_BALANCE), True)
        context.application.bot_data.setdefault("monitor_subscribers", set()).add(chat_id)
        await update.message.reply_text(
            "Автоматическая СИМУЛЯЦИЯ включена. Размер виртуального входа зависит от уверенности ИИ: "
            "$1–$10 на токен в зависимости от уверенности ИИ и свободного баланса; максимум 10 открытых позиций. Реальные средства не используются.")

async def paper_off(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = _chat_id(update)
    if chat_id is not None and update.message:
        set_paper_enabled(chat_id, float(START_BALANCE), False)
        await update.message.reply_text(
            "Новые виртуальные входы остановлены. Открытые позиции продолжают отслеживаться.")

async def ai_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        configured = ai_is_configured()
        await update.message.reply_text(
            "🤖 GIGACHAT AI STATUS\n"
            f"GigaChat Authorization key: {'установлен' if configured else 'НЕ установлен'}\n"
            f"Модель: {GIGACHAT_MODEL}\n"
            f"Режим: {'анализ включён' if configured else 'входы заблокированы до настройки ключа'}\n"
            "GigaChat оценивает рыночные данные DexScreener и результаты проверки держателей RugCheck. "
            "Проверка держателей: RugCheck report; вход блокируется, если отчёт недоступен или выявлены критические риски. Связанные кошельки оцениваются только по сигналам RugCheck."
        )

async def portfolio(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = _chat_id(update)
    if chat_id is None or not update.message:
        return
    p = get_portfolio(chat_id, float(START_BALANCE))
    portfolio_check = portfolio_manager.summarize(p)
    lines = [
        "📊 ВИРТУАЛЬНЫЙ ПОРТФЕЛЬ",
        f"Свободно: ${p['balance']:.2f}",
        f"Вложено виртуально: ${p['invested']:.2f}",
        f"Текущая стоимость позиций: ${p['value']:.2f}",
        f"Нереализованный P/L (с учётом условной комиссии 1%): ${p['unrealized']:+.2f}",
        f"Реализованный P/L: ${p['realized']:+.2f}",
        f"Открытых позиций: {p['open_count']}",
        f"Автосимуляция: {'включена' if p['paper_enabled'] else 'выключена'}",
    ]
    if not portfolio_check.approved:
        lines.append("⚠️ Проверка данных портфеля: " + "; ".join(portfolio_check.reasons))
    for pos in p["positions"][:10]:
        price = float(pos["current_price"])
        entry = float(pos["entry_price"])
        pct = (price / entry - 1) * 100 if entry else 0
        lines.append(f"• {escape(pos['symbol'])}: {pct:+.1f}% | {pos['mint']}")
    await update.message.reply_text("\n".join(lines))

async def info(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show recent closed trades and currently open virtual positions."""
    chat_id = _chat_id(update)
    if chat_id is None or not update.message:
        return
    history = get_trade_history(chat_id, limit=10)
    closed = history["trades"]
    opened = history.get("open_positions", [])
    lines = [
        "ℹ️ INFO — ИСТОРИЯ СДЕЛОК",
        f"Закрытых сделок всего: {history['total']}",
        f"Общий реализованный P/L: ${history['realized']:+.2f}",
        "",
        "🟡 ОТКРЫТЫЕ ПОЗИЦИИ",
    ]
    if not opened:
        lines.append("Открытых позиций нет.")
    else:
        for trade in opened:
            entry = float(trade["entry_price"] or 0)
            current = float(trade["current_price"] or 0)
            invested = float(trade["invested"] or 0)
            pnl = ((current / entry - 1) * 100) if entry else 0
            lines.extend([
                f"🟡 {escape(str(trade['symbol']))} — {escape(str(trade['name'])[:50])}",
                f"Вложено: ${invested:.2f} | Изменение цены: {pnl:+.1f}%",
                f"Вход: ${entry:.10f} | Сейчас: ${current:.10f}",
                f"MINT: <code>{escape(str(trade['mint']))}</code>",
                "",
            ])
    lines.append("🔒 ПОСЛЕДНИЕ ЗАКРЫТЫЕ СДЕЛКИ")
    if not closed:
        lines.append("Завершённых сделок пока нет.")
    else:
        for trade in closed:
            pnl = float(trade["realized_pnl"] or 0)
            invested = float(trade["invested"] or 0)
            pnl_pct = (pnl / invested * 100) if invested else 0
            reason = trade["close_reason"] or "Причина не сохранена (старая сделка)"
            closed_at = (trade["closed_at"] or "").replace("T", " ")[:16]
            lines.extend([
                f"{'🟢' if pnl >= 0 else '🔴'} {escape(str(trade['symbol']))} — {escape(str(trade['name'])[:50])}",
                f"P/L: ${pnl:+.2f} ({pnl_pct:+.1f}%) | Вход: ${invested:.2f}",
                f"Цена входа: ${float(trade['entry_price'] or 0):.10f}",
                f"Цена выхода: ${float(trade['close_price'] or 0):.10f}",
                f"Причина: {escape(str(reason))}" + (f" | {escape(closed_at)} UTC" if closed_at else ""),
                f"MINT: <code>{escape(str(trade['mint']))}</code>",
                "",
            ])
    lines.append("Показаны последние 10 открытых и 10 закрытых позиций. Команда /portfolio — сводка баланса.")
    message = "\n".join(lines)
    if len(message) > 3900:
        message = message[:3870] + "\n…\nСписок сокращён. Полная история хранится в базе."
    await update.message.reply_text(message, parse_mode="HTML")

async def paper_sell(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = _chat_id(update)
    if chat_id is None or not update.message:
        return
    if not context.args:
        await update.message.reply_text("Формат: /paper_sell MINT")
        return
    sold = manual_paper_sell(chat_id, context.args[0].strip())
    if not sold:
        await update.message.reply_text("Открытая виртуальная позиция с таким адресом не найдена.")
    else:
        total = sum(x["pnl"] for x in sold)
        await update.message.reply_text(f"Виртуальная позиция закрыта. P/L: ${total:+.2f}")

def enqueue_notification(application: Application, chat_id: int, text: str) -> None:
    """Queue a notification without blocking analysis or paper trading."""
    queue = application.bot_data.get("notification_queue")
    if queue is None:
        logger.error("Notification queue is not initialized; dropping message")
        return
    try:
        queue.put_nowait((chat_id, text))
    except asyncio.QueueFull:
        logger.warning("Notification queue full; dropping message for chat %s", chat_id)


async def notification_worker(application: Application) -> None:
    """Send background notifications serially and respect Telegram flood limits."""
    queue = application.bot_data["notification_queue"]
    loop = asyncio.get_running_loop()
    last_sent = 0.0
    while True:
        chat_id, message = await queue.get()
        try:
            while True:
                delay = 1.1 - (loop.time() - last_sent)
                if delay > 0:
                    await asyncio.sleep(delay)
                try:
                    await application.bot.send_message(chat_id, message)
                    last_sent = loop.time()
                    break
                except RetryAfter as exc:
                    retry_seconds = exc.retry_after
                    if hasattr(retry_seconds, "total_seconds"):
                        retry_seconds = retry_seconds.total_seconds()
                    retry_seconds = max(1.0, float(retry_seconds))
                    logger.warning(
                        "Telegram rate limit for chat %s; retrying in %.1f seconds",
                        chat_id, retry_seconds,
                    )
                    await asyncio.sleep(retry_seconds + 1)
                except TelegramError:
                    logger.exception("Could not send queued notification to chat %s", chat_id)
                    break
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Notification worker failed for chat %s", chat_id)
        finally:
            queue.task_done()


def format_analysis(token: dict, analysis: dict) -> str:
    score = analysis["score"]
    label = "высокий" if score >= 75 else "средний" if score >= 50 else "низкий"
    lines = [
        "🔎 АНАЛИЗ НОВОГО ТОКЕНА",
        f"Название: {escape(token.get('name','Unknown')[:80])}",
        f"Тикер: {escape(token.get('symbol','?')[:20])}",
        f"Рейтинг данных: {score}/100 ({label})",
        f"Ликвидность: ${analysis['liquidity_usd']:,.0f}",
        f"Объём за 5 мин: ${analysis['volume_5m_usd']:,.0f}",
        f"Покупки/продажи за 5 мин: {analysis['buys_5m']}/{analysis['sells_5m']}",
        f"Изменение цены за 5 мин: {analysis['change_5m']:+.1f}%",
    ]
    if analysis.get("price_usd"):
        lines.append(f"Цена: ${analysis['price_usd']:.10f}")
    lines.append("Риски: " + "; ".join(analysis["warnings"]))
    if analysis.get("holder_analysis"):
        holder = analysis["holder_analysis"]
        evidence = holder.get("evidence", {})
        lines.append(
            "👥 Держатели: " + str(holder.get("decision", "UNKNOWN"))
            + " | Dev: " + str(evidence.get("creator_pct", "n/a")) + "%"
            + " | Top-10: " + str(evidence.get("top10_wallets_pct", "n/a")) + "%"
            + " | Insider: " + str(evidence.get("insider_holders_pct", "n/a")) + "%"
        )
    if analysis.get("market_intelligence"):
        intelligence = analysis["market_intelligence"]
        lines.append(
            "📈 Повторная проверка: " + str(intelligence["decision"])
            + " | " + "; ".join(intelligence.get("reasons", []))
        )
    if analysis.get("ai_status") == "ok":
        lines.append("🤖 ИИ: " + str(analysis["ai_decision"]).upper() + " | уверенность " + str(analysis["ai_confidence"]) + "% | риск " + str(analysis["ai_risk_level"]))
        lines.append("Мнение ИИ: " + "; ".join(analysis.get("ai_reasons", [])))
    else:
        lines.append("🤖 ИИ: вход заблокирован — " + str(analysis.get("ai_status", "не проверен")))
    lines.append(f"Адрес: {token['mint']}")
    if analysis.get("pair_url"):
        lines.append(f"DEX: {analysis['pair_url']}")
    lines.append("Оценка не является гарантией роста или проверкой безопасности контракта.")
    return "\n".join(lines)

async def evaluate_candidate(application: Application, token: dict, analysis: dict) -> None:
    """Require a valid holder report before AI review or any virtual entry."""
    subscribers = list(application.bot_data.get("monitor_subscribers", set()))
    holder_result = await asyncio.to_thread(
        holder_analysis_agent.fetch_and_analyze, token["mint"]
    )
    analysis["holder_analysis"] = {
        "decision": holder_result.decision,
        "reasons": list(holder_result.reasons),
        "evidence": dict(holder_result.evidence),
    }
    if not holder_result.approved:
        analysis["warnings"] = list(analysis.get("warnings", []))
        analysis["warnings"].extend(holder_result.reasons)
        logger.info("Holder Analysis blocked %s: %s", token["mint"], holder_result.reasons)
        for chat_id in subscribers:
            enqueue_notification(
                application, chat_id,
                "⏭️ Виртуальный вход пропущен: проверка держателей — "
                + "; ".join(holder_result.reasons[:3]),
            )
        return

    analysis["warnings"] = list(analysis.get("warnings", []))
    analysis["warnings"].append(
        "Holder check passed: creator "
        + str(holder_result.evidence.get("creator_pct", "n/a")) + "%; top-10 "
        + str(holder_result.evidence.get("top10_wallets_pct", "n/a")) + "%"
    )
    if analysis["score"] >= 25 and analysis.get("price_usd"):
        ai_result = await asyncio.to_thread(analyze_token_with_ai, token, analysis)
    else:
        ai_result = {
            "status": "prefilter_block", "approved": False, "decision": "skip",
            "confidence": 0, "risk_level": "unknown",
            "reasons": ["Рыночный фильтр не пройден; запрос к ИИ не отправлялся"],
            "missing_data": [],
        }
    snapshot, scan_decision = market_scanner.inspect(token, analysis)
    if snapshot is None:
        logger.info("Candidate blocked by Market Scanner: %s", scan_decision.reasons)
        return
    risk_decision = risk_manager.evaluate(
        snapshot,
        ai_result,
        {"available": holder_result.available, "approved": holder_result.approved},
    )
    analysis["ai_status"] = ai_result["status"]
    analysis["ai_approved"] = risk_decision.approved
    analysis["ai_decision"] = "buy" if risk_decision.approved else "skip"
    analysis["ai_confidence"] = ai_result["confidence"]
    analysis["ai_risk_level"] = ai_result["risk_level"]
    analysis["ai_reasons"] = list(ai_result.get("reasons", []))
    if not risk_decision.approved:
        analysis["ai_reasons"].extend(risk_decision.reasons[:3])
    for chat_id in subscribers:
        entry = open_paper_position(chat_id, float(START_BALANCE), token, analysis)
        reason = None
        if not entry:
            reason = paper_entry_skip_reason(
                chat_id, float(START_BALANCE), token, analysis)
        enqueue_notification(application, chat_id, format_analysis(token, analysis))
        if entry:
            enqueue_notification(
                application, chat_id,
                entry + "\nАвтоматическая виртуальная сделка; реальной транзакции нет.",
            )
        elif reason:
            enqueue_notification(
                application, chat_id, "⏭️ Виртуальный вход пропущен: " + reason
            )


async def analyze_queue_worker(application: Application) -> None:
    """Fetch the first snapshot and hand eligible candidates to delayed rechecks."""
    queue = application.bot_data["analysis_queue"]
    recheck_queue = application.bot_data["recheck_queue"]
    while True:
        token = await queue.get()
        try:
            await asyncio.sleep(5)
            pair = await asyncio.to_thread(fetch_market_data, token["mint"])
            if not pair:
                await asyncio.sleep(10)
                pair = await asyncio.to_thread(fetch_market_data, token["mint"])
            if not pair:
                continue
            analysis = score_market_data(pair)
            if analysis["score"] >= 25 and analysis.get("price_usd"):
                try:
                    recheck_queue.put_nowait((token, analysis, time.time()))
                    logger.info("Candidate queued for second market snapshot: %s", token["mint"])
                except asyncio.QueueFull:
                    logger.warning("Recheck queue full; candidate skipped: %s", token["mint"])
                    for chat_id in list(application.bot_data.get("monitor_subscribers", set())):
                        enqueue_notification(
                            application, chat_id,
                            "⏭️ Токен пропущен: очередь повторной проверки переполнена."
                        )
            else:
                await evaluate_candidate(application, token, analysis)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Token analysis failed")
        finally:
            queue.task_done()


async def market_recheck_worker(application: Application) -> None:
    """Take a second market snapshot without blocking the new-token scanner."""
    queue = application.bot_data["recheck_queue"]
    while True:
        token, first_analysis, first_observed_at = await queue.get()
        try:
            # Give the market time to evolve; multiple workers keep scanning flowing.
            await asyncio.sleep(12)
            pair = await asyncio.to_thread(fetch_market_data, token["mint"])
            if not pair:
                await asyncio.sleep(8)
                pair = await asyncio.to_thread(fetch_market_data, token["mint"])
            if not pair:
                logger.info("Second market snapshot unavailable; candidate skipped: %s", token["mint"])
                for chat_id in list(application.bot_data.get("monitor_subscribers", set())):
                    enqueue_notification(
                        application, chat_id,
                        "⏭️ Токен пропущен: не удалось получить повторные рыночные данные."
                    )
                continue

            latest_analysis = score_market_data(pair)
            first_result = market_intelligence_agent.observe(
                token["mint"], first_analysis, first_observed_at
            )
            second_result = market_intelligence_agent.observe(
                token["mint"], latest_analysis, time.time()
            )
            if second_result.should_block:
                logger.info(
                    "Market Intelligence blocked %s: %s",
                    token["mint"], second_result.reasons,
                )
                for chat_id in list(application.bot_data.get("monitor_subscribers", set())):
                    enqueue_notification(
                        application, chat_id,
                        "⛔ Повторная проверка отклонила токен "
                        + str(token.get("symbol", "?")) + ": "
                        + "; ".join(second_result.reasons)
                    )
                continue

            # Three observations are needed to estimate activity acceleration.
            await asyncio.sleep(12)
            third_pair = await asyncio.to_thread(fetch_market_data, token["mint"])
            if not third_pair:
                await asyncio.sleep(8)
                third_pair = await asyncio.to_thread(fetch_market_data, token["mint"])
            if not third_pair:
                logger.info("Third market snapshot unavailable; candidate skipped: %s", token["mint"])
                for chat_id in list(application.bot_data.get("monitor_subscribers", set())):
                    enqueue_notification(
                        application, chat_id,
                        "⏭️ Токен пропущен: не удалось получить третий снимок рынка."
                    )
                continue

            latest_analysis = score_market_data(third_pair)
            result = market_intelligence_agent.observe(
                token["mint"], latest_analysis, time.time()
            )
            if result.should_block:
                logger.info("Market Intelligence blocked %s: %s", token["mint"], result.reasons)
                for chat_id in list(application.bot_data.get("monitor_subscribers", set())):
                    enqueue_notification(
                        application, chat_id,
                        "⛔ Повторная проверка отклонила токен "
                        + str(token.get("symbol", "?")) + ": "
                        + "; ".join(result.reasons)
                    )
                continue

            latest_analysis["warnings"] = list(latest_analysis.get("warnings", []))
            combined_reasons = list(dict.fromkeys(
                list(second_result.reasons if second_result.decision == "WATCH" else ())
                + list(result.reasons if result.decision == "WATCH" else ())
            ))
            if combined_reasons:
                latest_analysis["warnings"].extend(combined_reasons)
            intelligence_decision = (
                "WATCH" if combined_reasons or second_result.decision == "WATCH"
                else result.decision
            )
            latest_analysis["market_intelligence"] = {
                "decision": intelligence_decision,
                "reasons": combined_reasons or list(result.reasons),
                "evidence": {
                    "second_snapshot": dict(second_result.evidence),
                    "third_snapshot": dict(result.evidence),
                },
            }
            if second_result.decision == "WAIT" or result.decision == "WAIT":
                logger.warning("Market Intelligence comparison unavailable or stale for %s", token["mint"])
                for chat_id in list(application.bot_data.get("monitor_subscribers", set())):
                    enqueue_notification(
                        application, chat_id,
                        "⏭️ Токен пропущен: интервалы между снимками рынка некорректны или устарели."
                    )
                continue
            await evaluate_candidate(application, token, latest_analysis)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Repeated market analysis failed for %s", token.get("mint"))
        finally:
            market_intelligence_agent.forget(token["mint"])
            queue.task_done()

async def price_monitor(application: Application) -> None:
    while True:
        try:
            # Query unique mints across all open paper positions.
            import sqlite3
            db_path = os.getenv("PUMP_AI_DB", "pump_ai.db")
            with sqlite3.connect(db_path) as db:
                mints = [r[0] for r in db.execute(
                    "SELECT DISTINCT mint FROM positions WHERE status='OPEN'").fetchall()]
            for mint in mints:
                pair = await asyncio.to_thread(fetch_market_data, mint)
                if not pair:
                    continue
                price = float(pair.get("priceUsd") or 0)
                for closed in update_position_price(mint, price):
                    enqueue_notification(
                        application,
                        closed["chat_id"],
                        f"{'💰 Частичная фиксация' if closed.get('action') == 'partial' else '📉 Виртуальная позиция закрыта'}: "
                        f"{closed['symbol']} — {closed['reason']}\n"
                        f"Результат операции: ${closed['pnl']:+.2f} | изменение цены: {closed['pnl_pct']:+.1f}%.",
                    )
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Paper price monitor failed")
        # Faster paper-exit checks; still rate-limited per distinct open mint above.
        await asyncio.sleep(15)

async def pumpportal_listener(application: Application) -> None:
    while True:
        try:
            logger.info("Connecting to PumpPortal new-token stream")
            async with websockets.connect(PUMPPORTAL_WS, ping_interval=20,
                                          ping_timeout=20, close_timeout=10) as websocket:
                await websocket.send(json.dumps({"method": "subscribeNewToken"}))
                logger.info("Subscribed to PumpPortal new-token stream")
                async for raw_message in websocket:
                    try:
                        event = json.loads(raw_message)
                    except (json.JSONDecodeError, TypeError):
                        continue
                    if not isinstance(event, dict) or not event.get("mint"):
                        continue
                    token = {"mint": str(event["mint"]),
                             "name": str(event.get("name") or "Без названия"),
                             "symbol": str(event.get("symbol") or "—")}
                    seen = application.bot_data["seen_mints"]
                    if token["mint"] in seen:
                        continue
                    seen.add(token["mint"])
                    if len(seen) > 5000:
                        seen.clear()
                    queue = application.bot_data["analysis_queue"]
                    dropped = enqueue_latest(queue, token)
                    if dropped:
                        application.bot_data["analysis_queue_dropped_total"] = (
                            application.bot_data.get("analysis_queue_dropped_total", 0) + 1
                        )
                        logger.warning(
                            "Analysis queue full; dropped oldest candidate to keep stream fresh; "
                            "dropped_total=%s depth=%s mint=%s",
                            application.bot_data["analysis_queue_dropped_total"],
                            queue.qsize(), token["mint"],
                        )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("PumpPortal stream disconnected; retrying in 5 seconds")
            await asyncio.sleep(5)

async def post_init(application: Application) -> None:
    init_db(float(START_BALANCE))
    # Restore chats that had automatic paper trading enabled before a Railway restart.
    db_path = os.getenv("PUMP_AI_DB", "pump_ai.db")
    with sqlite3.connect(db_path) as db:
        enabled_chats = db.execute(
            "SELECT chat_id FROM accounts WHERE paper_enabled=1"
        ).fetchall()
    application.bot_data["monitor_subscribers"] = {int(row[0]) for row in enabled_chats}
    logger.info("Restored %s paper-trading monitor subscribers",
                len(application.bot_data["monitor_subscribers"]))
    await application.bot.set_my_commands([
        BotCommand("start", "Запустить бота"),
        BotCommand("balance", "Свободный виртуальный баланс"),
        BotCommand("status", "Режим и мониторинг"),
        BotCommand("portfolio", "Баланс и открытые позиции"),
        BotCommand("ai_status", "Состояние ИИ-анализа"),
        BotCommand("info", "История виртуальных сделок"),
        BotCommand("monitor_on", "Включить мониторинг"),
        BotCommand("monitor_off", "Выключить уведомления"),
        BotCommand("paper_on", "Включить автосимуляцию"),
        BotCommand("paper_off", "Остановить новые входы"),
        BotCommand("paper_sell", "Закрыть виртуальную позицию"),
        BotCommand("help", "Список команд"),
    ])
    application.bot_data["analysis_queue"] = asyncio.Queue(maxsize=ANALYSIS_QUEUE_SIZE)
    application.bot_data["analysis_queue_dropped_total"] = 0
    application.bot_data["recheck_queue"] = asyncio.Queue(maxsize=200)
    application.bot_data["notification_queue"] = asyncio.Queue(maxsize=1000)
    application.bot_data["seen_mints"] = set()
    application.bot_data["background_tasks"] = [
        asyncio.create_task(pumpportal_listener(application)),
        *[asyncio.create_task(analyze_queue_worker(application)) for _ in range(ANALYSIS_WORKERS)],
        *[asyncio.create_task(market_recheck_worker(application)) for _ in range(5)],
        asyncio.create_task(price_monitor(application)),
        asyncio.create_task(notification_worker(application)),
    ]

async def post_shutdown(application: Application) -> None:
    for task in application.bot_data.get("background_tasks", []):
        task.cancel()
    for task in application.bot_data.get("background_tasks", []):
        try:
            await task
        except asyncio.CancelledError:
            pass

def main() -> None:
    if not TOKEN:
        raise RuntimeError("Не задан TELEGRAM_BOT_TOKEN. Добавь переменную в Railway.")
    if not SIMULATION_MODE:
        raise RuntimeError("Только SIMULATION_MODE=true. Реальная торговля не реализована.")
    app = (Application.builder().token(TOKEN).post_init(post_init)
           .post_shutdown(post_shutdown).build())
    for command, callback in [
        ("start", start), ("help", help_command), ("balance", balance),
        ("status", status), ("ai_status", ai_status), ("monitor_on", monitor_on), ("monitor_off", monitor_off),
        ("paper_on", paper_on), ("paper_off", paper_off), ("portfolio", portfolio),
        ("info", info), ("paper_sell", paper_sell),
    ]:
        app.add_handler(CommandHandler(command, callback))
    logger.info("PUMP AI starting in SIMULATION ONLY mode")
    app.run_polling()

if __name__ == "__main__":
    main()
