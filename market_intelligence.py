"""Stateful market intelligence from repeated DexScreener snapshots.

Five-minute counters are rolling aggregates, not transaction-level streams;
short-interval rates and acceleration are approximate signals only.
"""
from __future__ import annotations
from dataclasses import dataclass
from math import isfinite
from typing import Any, Mapping


@dataclass(frozen=True)
class MarketObservation:
    mint: str
    observed_at: float
    price_usd: float
    liquidity_usd: float
    volume_5m_usd: float
    buys_5m: int
    sells_5m: int
    buy_ratio: float
    change_5m: float

    @classmethod
    def from_analysis(cls, mint: str, analysis: Mapping[str, Any], observed_at: float) -> "MarketObservation":
        def number(key: str) -> float:
            value = analysis.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} must be numeric")
            result = float(value)
            if not isfinite(result):
                raise ValueError(f"{key} must be finite")
            return result
        price, liquidity, volume = number("price_usd"), number("liquidity_usd"), number("volume_5m_usd")
        buys, sells = number("buys_5m"), number("sells_5m")
        ratio, change, timestamp = number("buy_ratio"), number("change_5m"), float(observed_at)
        if not isfinite(timestamp):
            raise ValueError("observed_at must be finite")
        if price <= 0 or liquidity < 0 or volume < 0 or buys < 0 or sells < 0:
            raise ValueError("price must be positive and market values non-negative")
        if not buys.is_integer() or not sells.is_integer():
            raise ValueError("buy and sell counts must be integers")
        if not 0 <= ratio <= 1:
            raise ValueError("buy_ratio must be between 0 and 1")
        return cls(str(mint), timestamp, price, liquidity, volume, int(buys), int(sells), ratio, change)


@dataclass(frozen=True)
class IntelligenceResult:
    decision: str
    reasons: tuple[str, ...]
    evidence: Mapping[str, float | int | str]

    @property
    def should_block(self) -> bool:
        return self.decision == "BLOCK"


class MarketIntelligenceAgent:
    """Compare snapshots and estimate approximate buy/sell activity acceleration."""
    name = "market_intelligence"
    SELL_ACCEL_WATCH_THRESHOLD = 25.0  # rolling-count transactions per minute squared

    def __init__(self, *, max_gap_seconds: float = 120.0) -> None:
        if max_gap_seconds <= 0:
            raise ValueError("max_gap_seconds must be positive")
        self.max_gap_seconds = float(max_gap_seconds)
        self._history: dict[str, list[MarketObservation]] = {}

    def observe(self, mint: str, analysis: Mapping[str, Any], observed_at: float) -> IntelligenceResult:
        current = MarketObservation.from_analysis(mint, analysis, observed_at)
        history = self._history.setdefault(current.mint, [])
        previous = history[-1] if history else None
        if previous is None:
            history.append(current)
            return IntelligenceResult("WAIT", ("first observation saved; a second snapshot is required",),
                                      {"mint": current.mint, "snapshots": 1})
        elapsed = current.observed_at - previous.observed_at
        if elapsed <= 0 or elapsed > self.max_gap_seconds:
            self._history[current.mint] = [current]
            return IntelligenceResult("WAIT", ("observation interval is invalid or stale; baseline reset",),
                                      {"mint": current.mint, "elapsed_seconds": elapsed, "snapshots": 1})
        older = history[-2] if len(history) >= 2 else None
        history.append(current)
        self._history[current.mint] = history[-3:]

        liquidity_delta = ((current.liquidity_usd / previous.liquidity_usd - 1) * 100
                           if previous.liquidity_usd > 0 else 0.0)
        price_delta = (current.price_usd / previous.price_usd - 1) * 100
        volume_delta = ((current.volume_5m_usd / previous.volume_5m_usd - 1) * 100
                        if previous.volume_5m_usd > 0 else 0.0)
        reasons: list[str] = []
        decision = "PASS"
        if liquidity_delta <= -10:
            decision = "BLOCK"
            reasons.append("liquidity dropped by at least 10% between observations")
        seller_dominant = current.buy_ratio < 0.45 or current.sells_5m > current.buys_5m * 1.25
        if seller_dominant and price_delta < 0:
            decision = "BLOCK"
            reasons.append("seller pressure is dominant while price is falling")
        elif seller_dominant:
            if decision != "BLOCK":
                decision = "WATCH"
            reasons.append("seller pressure is elevated")
        if current.buy_ratio < previous.buy_ratio - 0.15:
            if decision == "PASS":
                decision = "WATCH"
            reasons.append("buy ratio deteriorated by more than 15 percentage points")
        if price_delta <= -5 and current.volume_5m_usd >= previous.volume_5m_usd:
            decision = "BLOCK"
            reasons.append("price fell at least 5% while rolling volume did not decline")

        evidence: dict[str, float | int | str] = {
            "mint": current.mint, "elapsed_seconds": elapsed,
            "liquidity_change_pct": liquidity_delta, "price_change_pct": price_delta,
            "volume_change_pct": volume_delta, "current_buy_ratio": current.buy_ratio,
            "current_buys_5m": current.buys_5m, "current_sells_5m": current.sells_5m,
            "snapshots": len(self._history[current.mint]),
        }
        if older is not None:
            previous_elapsed = previous.observed_at - older.observed_at
            if 0 < previous_elapsed <= self.max_gap_seconds:
                current_min, previous_min = elapsed / 60, previous_elapsed / 60
                buy_rate = (current.buys_5m - previous.buys_5m) / current_min
                old_buy_rate = (previous.buys_5m - older.buys_5m) / previous_min
                sell_rate = (current.sells_5m - previous.sells_5m) / current_min
                old_sell_rate = (previous.sells_5m - older.sells_5m) / previous_min
                avg_interval = (current_min + previous_min) / 2
                buy_accel = (buy_rate - old_buy_rate) / avg_interval
                sell_accel = (sell_rate - old_sell_rate) / avg_interval
                evidence.update({"buy_rate_per_min": buy_rate, "sell_rate_per_min": sell_rate,
                                 "buy_acceleration_per_min2": buy_accel,
                                 "sell_acceleration_per_min2": sell_accel})
                if sell_accel >= self.SELL_ACCEL_WATCH_THRESHOLD and buy_accel < 0:
                    if decision == "PASS":
                        decision = "WATCH"
                    reasons.append("sell activity is accelerating while buy activity is slowing")
        if not reasons:
            reasons.append("no configured deterioration detected" if older is not None
                           else "two snapshots compared; a third is required for acceleration")
        return IntelligenceResult(decision, tuple(reasons), evidence)

    def forget(self, mint: str) -> None:
        self._history.pop(str(mint), None)
