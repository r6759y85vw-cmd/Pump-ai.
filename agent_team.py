"""Typed contracts and deterministic first-stage agents for Pump-ai.

These agents are deliberately side-effect free. They do not call an LLM,
touch the database, send Telegram messages, or execute transactions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping


@dataclass(frozen=True)
class AgentDecision:
    agent: str
    decision: str
    reasons: tuple[str, ...] = ()
    evidence: Mapping[str, Any] = field(default_factory=dict)

    @property
    def approved(self) -> bool:
        return self.decision == "PASS"


@dataclass(frozen=True)
class MarketSnapshot:
    mint: str
    symbol: str
    score: int
    liquidity_usd: float
    volume_5m_usd: float
    buys_5m: int
    sells_5m: int
    buy_ratio: float
    change_5m: float
    price_usd: float
    warnings: tuple[str, ...] = ()
    observed_at: str = ""

    @classmethod
    def from_analysis(
        cls, token: Mapping[str, Any], analysis: Mapping[str, Any]
    ) -> "MarketSnapshot":
        """Build a validated snapshot from the existing analytics output."""
        mint = str(token.get("mint") or "").strip()
        if not mint:
            raise ValueError("token mint is missing")

        def number(name: str, *, integer: bool = False) -> float | int:
            value = analysis.get(name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be numeric")
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError(f"{name} must be finite")
            return int(value) if integer else float(value)

        score = number("score", integer=True)
        liquidity = number("liquidity_usd")
        volume = number("volume_5m_usd")
        buys = number("buys_5m", integer=True)
        sells = number("sells_5m", integer=True)
        buy_ratio = number("buy_ratio")
        change = number("change_5m")
        price = number("price_usd")

        if not 0 <= score <= 100:
            raise ValueError("score must be between 0 and 100")
        if min(liquidity, volume, buys, sells) < 0:
            raise ValueError("market values cannot be negative")
        if not 0 <= buy_ratio <= 1:
            raise ValueError("buy_ratio must be between 0 and 1")
        if price <= 0:
            raise ValueError("price_usd must be positive")

        warnings = analysis.get("warnings") or ()
        if not isinstance(warnings, (list, tuple)):
            raise ValueError("warnings must be a list")

        return cls(
            mint=mint,
            symbol=str(token.get("symbol") or "?")[:30],
            score=int(score),
            liquidity_usd=float(liquidity),
            volume_5m_usd=float(volume),
            buys_5m=int(buys),
            sells_5m=int(sells),
            buy_ratio=float(buy_ratio),
            change_5m=float(change),
            price_usd=float(price),
            warnings=tuple(str(item)[:180] for item in warnings[:10]),
            observed_at=datetime.now(timezone.utc).isoformat(),
        )


class MarketScannerAgent:
    """Validates and normalizes market evidence already collected by the bot."""

    name = "market_scanner"

    def inspect(
        self, token: Mapping[str, Any], analysis: Mapping[str, Any]
    ) -> tuple[MarketSnapshot | None, AgentDecision]:
        try:
            snapshot = MarketSnapshot.from_analysis(token, analysis)
        except (TypeError, ValueError) as exc:
            return None, AgentDecision(
                self.name, "BLOCK", (f"invalid market snapshot: {exc}",)
            )
        return snapshot, AgentDecision(
            self.name,
            "PASS",
            ("market snapshot validated",),
            {
                "mint": snapshot.mint,
                "score": snapshot.score,
                "liquidity_usd": snapshot.liquidity_usd,
                "observed_at": snapshot.observed_at,
            },
        )


class RiskManagerAgent:
    """Applies deterministic entry gates after the existing GigaChat review."""

    name = "risk_manager"

    def evaluate(
        self,
        snapshot: MarketSnapshot,
        ai_result: Mapping[str, Any],
        holder_result: Mapping[str, Any],
    ) -> AgentDecision:
        reasons: list[str] = []
        if holder_result.get("available") is not True:
            reasons.append("holder report is unavailable or invalid")
        if holder_result.get("approved") is not True:
            reasons.append("holder analysis did not approve the candidate")
        if snapshot.price_usd <= 0:
            reasons.append("price is not positive")
        if snapshot.score < 25:
            reasons.append("market score is below 25/100")
        if snapshot.liquidity_usd < 500:
            reasons.append("liquidity is below $500")
        if ai_result.get("status") != "ok":
            reasons.append("AI analysis is unavailable or invalid")
        if ai_result.get("approved") is not True:
            reasons.append("AI did not approve the candidate")

        confidence = ai_result.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, int):
            reasons.append("AI confidence is missing or invalid")
        elif confidence < 55 or confidence > 100:
            reasons.append("AI confidence is outside the permitted range")

        if ai_result.get("risk_level") not in ("low", "medium"):
            reasons.append("AI risk level is not low or medium")

        decision = "BLOCK" if reasons else "PASS"
        return AgentDecision(
            self.name,
            decision,
            tuple(reasons) if reasons else ("deterministic risk gates passed",),
            {
                "mint": snapshot.mint,
                "score": snapshot.score,
                "liquidity_usd": snapshot.liquidity_usd,
                "ai_confidence": confidence,
                "ai_risk_level": ai_result.get("risk_level"),
            },
        )


class PortfolioManagerAgent:
    """Validates and summarizes the deterministic SQLite portfolio snapshot."""

    name = "portfolio_manager"

    def summarize(self, portfolio: Mapping[str, Any]) -> AgentDecision:
        required = ("balance", "invested", "value", "realized", "unrealized", "open_count")
        missing = [key for key in required if key not in portfolio]
        if missing:
            return AgentDecision(
                self.name, "BLOCK", ("portfolio fields missing: " + ", ".join(missing),)
            )

        numeric: dict[str, float] = {}
        for key in required:
            value = portfolio[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return AgentDecision(
                    self.name, "BLOCK", (f"portfolio field {key} is not numeric",)
                )
            numeric[key] = float(value)
        if numeric["balance"] < 0 or numeric["invested"] < 0 or numeric["open_count"] < 0:
            return AgentDecision(
                self.name, "BLOCK", ("portfolio contains a negative balance or exposure",)
            )
        return AgentDecision(
            self.name,
            "PASS",
            ("portfolio snapshot validated",),
            numeric,
        )
