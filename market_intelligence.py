"""Stateful, deterministic market intelligence from repeated DexScreener snapshots.

This module compares observations for the same mint. It does not call an LLM,
send notifications, access a wallet, or execute trades.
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
    def from_analysis(
        cls, mint: str, analysis: Mapping[str, Any], observed_at: float
    ) -> "MarketObservation":
        def number(key: str) -> float:
            value = analysis.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} must be numeric")
            result = float(value)
            if not isfinite(result):
                raise ValueError(f"{key} must be finite")
            return result

        price = number("price_usd")
        liquidity = number("liquidity_usd")
        volume = number("volume_5m_usd")
        buys = number("buys_5m")
        sells = number("sells_5m")
        ratio = number("buy_ratio")
        change = number("change_5m")
        timestamp = float(observed_at)

        if not isfinite(timestamp):
            raise ValueError("observed_at must be finite")
        if price <= 0 or liquidity < 0 or volume < 0 or buys < 0 or sells < 0:
            raise ValueError("price must be positive and market values non-negative")
        if not buys.is_integer() or not sells.is_integer():
            raise ValueError("buy and sell counts must be integers")
        if not 0 <= ratio <= 1:
            raise ValueError("buy_ratio must be between 0 and 1")

        return cls(
            mint=str(mint),
            observed_at=timestamp,
            price_usd=price,
            liquidity_usd=liquidity,
            volume_5m_usd=volume,
            buys_5m=int(buys),
            sells_5m=int(sells),
            buy_ratio=ratio,
            change_5m=change,
        )


@dataclass(frozen=True)
class IntelligenceResult:
    decision: str
    reasons: tuple[str, ...]
    evidence: Mapping[str, float | int | str]

    @property
    def should_block(self) -> bool:
        return self.decision == "BLOCK"


class MarketIntelligenceAgent:
    """Compare successive observations; missing history never counts as a pass."""

    name = "market_intelligence"

    def __init__(self, *, max_gap_seconds: float = 120.0) -> None:
        if max_gap_seconds <= 0:
            raise ValueError("max_gap_seconds must be positive")
        self.max_gap_seconds = float(max_gap_seconds)
        self._previous: dict[str, MarketObservation] = {}

    def observe(
        self, mint: str, analysis: Mapping[str, Any], observed_at: float
    ) -> IntelligenceResult:
        current = MarketObservation.from_analysis(mint, analysis, observed_at)
        previous = self._previous.get(current.mint)
        self._previous[current.mint] = current

        if previous is None:
            return IntelligenceResult(
                "WAIT",
                ("first observation saved; a second snapshot is required",),
                {"mint": current.mint},
            )

        elapsed = current.observed_at - previous.observed_at
        if elapsed <= 0 or elapsed > self.max_gap_seconds:
            return IntelligenceResult(
                "WAIT",
                ("observation interval is invalid or stale; baseline reset",),
                {"mint": current.mint, "elapsed_seconds": elapsed},
            )

        liquidity_change_pct = (
            (current.liquidity_usd / previous.liquidity_usd - 1.0) * 100.0
            if previous.liquidity_usd > 0 else 0.0
        )
        price_change_pct = (current.price_usd / previous.price_usd - 1.0) * 100.0
        volume_change_pct = (
            (current.volume_5m_usd / previous.volume_5m_usd - 1.0) * 100.0
            if previous.volume_5m_usd > 0 else 0.0
        )
        buy_ratio_delta = current.buy_ratio - previous.buy_ratio
        seller_dominant = (
            current.buy_ratio < 0.45
            or current.sells_5m > current.buys_5m * 1.25
        )
        reasons: list[str] = []
        decision = "PASS"

        if liquidity_change_pct <= -10.0:
            decision = "BLOCK"
            reasons.append("liquidity dropped by at least 10% between observations")
        if seller_dominant and price_change_pct < 0:
            decision = "BLOCK"
            reasons.append("seller pressure is dominant while price is falling")
        elif seller_dominant:
            decision = "WATCH" if decision != "BLOCK" else decision
            reasons.append("seller pressure is elevated")
        if current.buy_ratio < previous.buy_ratio - 0.15:
            if decision == "PASS":
                decision = "WATCH"
            reasons.append("buy ratio deteriorated by more than 15 percentage points")
        if price_change_pct <= -5.0 and current.volume_5m_usd >= previous.volume_5m_usd:
            decision = "BLOCK"
            reasons.append("price fell at least 5% while rolling volume did not decline")
        if not reasons:
            reasons.append("no configured deterioration detected")

        return IntelligenceResult(
            decision,
            tuple(reasons),
            {
                "mint": current.mint,
                "elapsed_seconds": elapsed,
                "liquidity_change_pct": liquidity_change_pct,
                "price_change_pct": price_change_pct,
                "volume_change_pct": volume_change_pct,
                "buy_ratio_delta": buy_ratio_delta,
                "current_buy_ratio": current.buy_ratio,
                "current_buys_5m": current.buys_5m,
                "current_sells_5m": current.sells_5m,
            },
        )

    def forget(self, mint: str) -> None:
        self._previous.pop(str(mint), None)
