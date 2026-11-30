"""Market analytics and strictly virtual paper portfolio for PUMP AI."""
from __future__ import annotations

import os
import sqlite3
import urllib.request
from datetime import datetime, timezone
from typing import Any

DB_PATH = os.getenv("PUMP_AI_DB", "pump_ai.db")
MIN_POSITION_USD = 1.0
MAX_POSITION_USD = 10.0
MAX_OPEN_POSITIONS = 10
# Softer paper-entry thresholds for the overnight observation run.
# TEMPORARY TEST MODE: disable token-quality filters; restore after validation.
ENTRY_SCORE = 25
MIN_LIQUIDITY_USD = 500.0
MIN_VOLUME_5M_USD = 0.0
STOP_LOSS_PCT = -10.0
PROFIT_PROTECT_TRIGGER_PCT = 3.0
PROFIT_PROTECT_FLOOR_PCT = 2.5
PARTIAL_TAKE_PROFIT_PCT = 5.0
FINAL_TAKE_PROFIT_PCT = 7.0
SIMULATED_FEE_PCT = 0.01


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(start_balance: float) -> None:
    folder = os.path.dirname(DB_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with _connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS accounts (
            chat_id INTEGER PRIMARY KEY, balance REAL NOT NULL,
            realized_pnl REAL NOT NULL DEFAULT 0, paper_enabled INTEGER NOT NULL DEFAULT 0
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
            mint TEXT NOT NULL, symbol TEXT NOT NULL, name TEXT NOT NULL,
            qty REAL NOT NULL, invested REAL NOT NULL, entry_price REAL NOT NULL,
            current_price REAL NOT NULL, score INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'OPEN', opened_at TEXT NOT NULL,
            closed_at TEXT, close_price REAL, realized_pnl REAL,
            close_reason TEXT,
            peak_price REAL NOT NULL DEFAULT 0,
            tp5_done INTEGER NOT NULL DEFAULT 0,
            profit_protected INTEGER NOT NULL DEFAULT 0
        )""")
        # Migrate databases created by earlier bot versions.
        columns = {row["name"] for row in db.execute("PRAGMA table_info(positions)")}
        if "close_reason" not in columns:
            db.execute("ALTER TABLE positions ADD COLUMN close_reason TEXT")
        for column, definition in (("peak_price", "REAL NOT NULL DEFAULT 0"),
                                   ("tp5_done", "INTEGER NOT NULL DEFAULT 0"),
                                   ("profit_protected", "INTEGER NOT NULL DEFAULT 0")):
            if column not in columns:
                db.execute(f"ALTER TABLE positions ADD COLUMN {column} {definition}")
        db.execute("UPDATE positions SET peak_price=entry_price WHERE peak_price=0")


def ensure_account(chat_id: int, start_balance: float) -> sqlite3.Row:
    with _connect() as db:
        db.execute("INSERT OR IGNORE INTO accounts(chat_id,balance) VALUES(?,?)",
                   (chat_id, start_balance))
        return db.execute("SELECT * FROM accounts WHERE chat_id=?", (chat_id,)).fetchone()


def set_paper_enabled(chat_id: int, start_balance: float, enabled: bool) -> None:
    ensure_account(chat_id, start_balance)
    with _connect() as db:
        if enabled:
            # For a fresh test account, apply the configured starting balance once.
            # Do not overwrite an account that already has positions or realized P/L.
            db.execute("""UPDATE accounts SET balance=?
                          WHERE chat_id=? AND realized_pnl=0
                          AND NOT EXISTS (SELECT 1 FROM positions
                                         WHERE positions.chat_id=accounts.chat_id)""",
                       (start_balance, chat_id))
        db.execute("UPDATE accounts SET paper_enabled=? WHERE chat_id=?",
                   (1 if enabled else 0, chat_id))


def get_portfolio(chat_id: int, start_balance: float) -> dict[str, Any]:
    account = ensure_account(chat_id, start_balance)
    with _connect() as db:
        rows = db.execute("SELECT * FROM positions WHERE chat_id=? AND status='OPEN' ORDER BY id DESC",
                          (chat_id,)).fetchall()
    invested = sum(float(r["invested"]) for r in rows)
    value = sum(float(r["qty"]) * float(r["current_price"]) for r in rows)
    return {
        "balance": float(account["balance"]),
        "realized": float(account["realized_pnl"]),
        "open_count": len(rows),
        "invested": invested,
        "value": value,
        "unrealized": value * (1 - SIMULATED_FEE_PCT) - invested,
        "paper_enabled": bool(account["paper_enabled"]),
        "positions": [dict(r) for r in rows],
    }


def _position_size_usd(confidence: int, balance: float) -> float:
    """Scale virtual stake from $1 at 55% confidence to $10 at 100%."""
    confidence = max(55, min(100, int(confidence)))
    target = MIN_POSITION_USD + (confidence - 55) * (
        (MAX_POSITION_USD - MIN_POSITION_USD) / 45.0
    )
    return round(min(target, max(0.0, float(balance))), 2)


def paper_entry_skip_reason(chat_id: int, start_balance: float, token: dict,
                            analysis: dict) -> str | None:
    """Explain why a candidate did not become a virtual position."""
    if not analysis.get("ai_approved", False):
        reasons = analysis.get("ai_reasons") or ["ИИ не одобрил вход или проверка недоступна"]
        return "ИИ заблокировал вход: " + "; ".join(str(x) for x in reasons[:3])
    if analysis["score"] < ENTRY_SCORE:
        return "рейтинг " + str(analysis["score"]) + "/100 ниже порога " + str(ENTRY_SCORE)
    if analysis["liquidity_usd"] < MIN_LIQUIDITY_USD:
        return "ликвидность ниже защитного минимума $" + format(MIN_LIQUIDITY_USD, ",.0f")
    if analysis["volume_5m_usd"] < MIN_VOLUME_5M_USD:
        return "объём за 5 минут ниже минимума $" + format(MIN_VOLUME_5M_USD, ",.0f")
    price = analysis.get("price_usd")
    if not price or price <= 0:
        return "не удалось получить корректную цену"
    account = ensure_account(chat_id, start_balance)
    if not account["paper_enabled"]:
        return "автосимуляция выключена"
    with _connect() as db:
        existing = db.execute(
            "SELECT id FROM positions WHERE chat_id=? AND mint=? AND status='OPEN'",
            (chat_id, token["mint"])).fetchone()
        count = db.execute(
            "SELECT COUNT(*) AS n FROM positions WHERE chat_id=? AND status='OPEN'",
            (chat_id,)).fetchone()["n"]
        balance = db.execute("SELECT balance FROM accounts WHERE chat_id=?",
                              (chat_id,)).fetchone()["balance"]
    if existing:
        return "по этому токену уже есть открытая виртуальная позиция"
    if count >= MAX_OPEN_POSITIONS:
        return "достигнут лимит " + str(MAX_OPEN_POSITIONS) + " открытых позиций"
    stake = _position_size_usd(analysis.get("ai_confidence", 0), float(balance))
    if stake < MIN_POSITION_USD:
        return "недостаточно виртуального баланса для минимального входа $1.00"
    return None


def open_paper_position(chat_id: int, start_balance: float, token: dict,
                        analysis: dict) -> str | None:
    """Open a simulated position only; never sends a blockchain transaction."""
    if paper_entry_skip_reason(chat_id, start_balance, token, analysis) is not None:
        return None
    price = float(analysis.get("price_usd") or 0)
    if price <= 0:
        return None
    account = ensure_account(chat_id, start_balance)
    if not account["paper_enabled"]:
        return None
    with _connect() as db:
        existing = db.execute(
            "SELECT id FROM positions WHERE chat_id=? AND mint=? AND status='OPEN'",
            (chat_id, token["mint"])).fetchone()
        count = db.execute(
            "SELECT COUNT(*) AS n FROM positions WHERE chat_id=? AND status='OPEN'",
            (chat_id,)).fetchone()["n"]
        if existing or count >= MAX_OPEN_POSITIONS:
            return None
        balance = db.execute("SELECT balance FROM accounts WHERE chat_id=?",
                              (chat_id,)).fetchone()["balance"]
        stake = _position_size_usd(analysis.get("ai_confidence", 0), float(balance))
        if stake < MIN_POSITION_USD:
            return None
        qty = stake * (1 - SIMULATED_FEE_PCT) / price
        db.execute("UPDATE accounts SET balance=balance-? WHERE chat_id=?", (stake, chat_id))
        db.execute("""INSERT INTO positions
            (chat_id,mint,symbol,name,qty,invested,entry_price,current_price,score,opened_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (chat_id, token["mint"], token.get("symbol","?"), token.get("name","Unknown"),
             qty, stake, price, price, analysis["score"],
             datetime.now(timezone.utc).isoformat()))
    confidence = int(analysis.get("ai_confidence", 0))
    return (f"ВИРТУАЛЬНЫЙ ВХОД: ${stake:.2f} в {token.get('symbol','?')} "
            f"по ${price:.10f} | уверенность ИИ: {confidence}%")


def update_position_price(mint: str, price: float) -> list[dict]:
    """Apply virtual stop-loss, profit protection, staged take-profit and full exit."""
    if price <= 0:
        return []
    events = []
    with _connect() as db:
        rows = db.execute(
            "SELECT * FROM positions WHERE mint=? AND status='OPEN'", (mint,)
        ).fetchall()
        for row in rows:
            entry = float(row["entry_price"])
            if entry <= 0:
                continue
            peak = max(float(row["peak_price"] or entry), price)
            pnl_pct = (price / entry - 1) * 100
            protected = bool(row["profit_protected"]) or pnl_pct >= PROFIT_PROTECT_TRIGGER_PCT
            tp5_done = bool(row["tp5_done"])
            db.execute(
                "UPDATE positions SET current_price=?,peak_price=?,profit_protected=? WHERE id=?",
                (price, peak, int(protected), row["id"])
            )

            reason = None
            if pnl_pct >= FINAL_TAKE_PROFIT_PCT:
                reason = "TAKE-PROFIT +7%"
            elif pnl_pct <= STOP_LOSS_PCT:
                reason = "STOP-LOSS -10%"
            elif protected and pnl_pct <= PROFIT_PROTECT_FLOOR_PCT:
                reason = "PROFIT-PROTECT +1%"

            if reason:
                qty = float(row["qty"])
                invested = float(row["invested"])
                proceeds = qty * price * (1 - SIMULATED_FEE_PCT)
                pnl = proceeds - invested
                db.execute(
                    "UPDATE accounts SET balance=balance+?,realized_pnl=realized_pnl+? WHERE chat_id=?",
                    (proceeds, pnl, row["chat_id"])
                )
                db.execute(
                    """UPDATE positions SET status='CLOSED',closed_at=?,close_price=?,
                       realized_pnl=?,close_reason=? WHERE id=?""",
                    (datetime.now(timezone.utc).isoformat(), price, pnl, reason, row["id"])
                )
                events.append({"chat_id": row["chat_id"], "symbol": row["symbol"],
                               "pnl": pnl, "pnl_pct": pnl_pct, "reason": reason,
                               "action": "closed"})
                continue

            if pnl_pct >= PARTIAL_TAKE_PROFIT_PCT and not tp5_done:
                half_qty = float(row["qty"]) * 0.5
                half_invested = float(row["invested"]) * 0.5
                proceeds = half_qty * price * (1 - SIMULATED_FEE_PCT)
                pnl = proceeds - half_invested
                db.execute(
                    "UPDATE accounts SET balance=balance+?,realized_pnl=realized_pnl+? WHERE chat_id=?",
                    (proceeds, pnl, row["chat_id"])
                )
                db.execute(
                    """UPDATE positions SET qty=qty-?,invested=invested-?,tp5_done=1,
                       profit_protected=1 WHERE id=?""",
                    (half_qty, half_invested, row["id"])
                )
                events.append({"chat_id": row["chat_id"], "symbol": row["symbol"],
                               "pnl": pnl, "pnl_pct": pnl_pct,
                               "reason": "PARTIAL TAKE-PROFIT +5% (50%)",
                               "action": "partial"})
    return events

def manual_paper_sell(chat_id: int, mint: str) -> list[dict]:
    sold = []
    with _connect() as db:
        rows = db.execute("SELECT * FROM positions WHERE chat_id=? AND mint=? AND status='OPEN'",
                          (chat_id, mint)).fetchall()
        for row in rows:
            price = float(row["current_price"])
            proceeds = float(row["qty"]) * price * (1 - SIMULATED_FEE_PCT)
            pnl = proceeds - float(row["invested"])
            db.execute("UPDATE accounts SET balance=balance+?, realized_pnl=realized_pnl+? WHERE chat_id=?",
                       (proceeds, pnl, chat_id))
            db.execute("""UPDATE positions
                          SET status='CLOSED',closed_at=?,close_price=?,realized_pnl=?,close_reason='MANUAL'
                          WHERE id=?""",
                       (datetime.now(timezone.utc).isoformat(), price, pnl, row["id"]))
            sold.append({"symbol": row["symbol"], "pnl": pnl})
    return sold


def get_trade_history(chat_id: int, limit: int = 10) -> dict[str, Any]:
    """Return the most recent closed virtual trades and lifetime summary."""
    with _connect() as db:
        summary = db.execute(
            """SELECT COUNT(*) AS total,
                      COALESCE(SUM(realized_pnl), 0) AS realized
               FROM positions WHERE chat_id=? AND status='CLOSED'""",
            (chat_id,)).fetchone()
        rows = db.execute(
            """SELECT id, mint, symbol, name, invested, entry_price,
                      close_price, realized_pnl, close_reason, opened_at, closed_at
               FROM positions
               WHERE chat_id=? AND status='CLOSED'
               ORDER BY id DESC LIMIT ?""",
            (chat_id, max(1, min(int(limit), 50)))).fetchall()
        open_rows = db.execute(
            """SELECT id, mint, symbol, name, invested, entry_price,
                      current_price, opened_at
               FROM positions
               WHERE chat_id=? AND status='OPEN'
               ORDER BY id DESC LIMIT ?""",
            (chat_id, max(1, min(int(limit), 50)))).fetchall()
    return {
        "total": int(summary["total"]),
        "realized": float(summary["realized"]),
        "trades": [dict(row) for row in rows],
        "open_positions": [dict(row) for row in open_rows],
    }


def fetch_market_data(mint: str) -> dict | None:
    url = f"https://api.dexscreener.com/token-pairs/v1/solana/{mint}"
    request = urllib.request.Request(url, headers={"User-Agent": "PUMP-AI-paper-monitor/1.0"})
    with urllib.request.urlopen(request, timeout=10) as response:
        payload = response.read(1_000_000)
    pairs = __import__("json").loads(payload)
    if not isinstance(pairs, list) or not pairs:
        return None
    pairs = [p for p in pairs if isinstance(p, dict) and p.get("chainId") == "solana"]
    if not pairs:
        return None
    return max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0))


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def score_market_data(pair: dict) -> dict:
    liquidity = _number((pair.get("liquidity") or {}).get("usd"))
    volume = _number((pair.get("volume") or {}).get("m5"))
    txns = pair.get("txns") or {}
    m5 = txns.get("m5") or {}
    buys, sells = _number(m5.get("buys")), _number(m5.get("sells"))
    total = buys + sells
    buy_ratio = buys / total if total else 0.0
    change = _number((pair.get("priceChange") or {}).get("m5"))

    liq_score = 30 if liquidity >= 30000 else 20 if liquidity >= 15000 else 10 if liquidity >= 5000 else 0
    vol_score = 25 if volume >= 50000 else 18 if volume >= 10000 else 10 if volume >= 2000 else 0
    txn_score = 20 if total >= 300 else 15 if total >= 100 else 8 if total >= 25 else 0
    buy_score = 15 if total and buy_ratio >= .65 else 10 if total and buy_ratio >= .55 else 5 if total and buy_ratio >= .5 else 0
    if change < -10:
        momentum_score = 0
    elif change <= 0:
        momentum_score = 3
    elif change <= 15:
        momentum_score = 7
    elif change <= 35:
        momentum_score = 10
    else:
        momentum_score = 4  # extreme short-term pump is treated as a risk
    score = liq_score + vol_score + txn_score + buy_score + momentum_score
    warnings = []
    if liquidity < MIN_LIQUIDITY_USD:
        warnings.append("низкая ликвидность")
    if total < 25:
        warnings.append("мало сделок за 5 минут")
    if total and buy_ratio < .5:
        warnings.append("продаж больше, чем покупок")
    if change > 35:
        warnings.append("резкий краткосрочный рост — риск входа на пике")
    warnings.append("распределение держателей и блокировки токенов не проверены")
    return {
        "score": int(score), "liquidity_usd": liquidity, "volume_5m_usd": volume,
        "buys_5m": int(buys), "sells_5m": int(sells), "buy_ratio": buy_ratio,
        "change_5m": change, "price_usd": _number(pair.get("priceUsd")) or None,
        "warnings": warnings, "pair_url": pair.get("url"),
        "fdv": _number(pair.get("fdv")) or None,
    }
