"""Holder and creator risk checks using the public RugCheck token report.

A missing, malformed, or mismatched report is a hard no-entry condition.
This module is advisory evidence only; it never signs or sends transactions.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from math import isfinite
from typing import Any, Mapping

RUGCHECK_BASE_URL = "https://api.rugcheck.xyz/v1/tokens"
REQUEST_TIMEOUT_SECONDS = 12.0
MAX_REPORT_BYTES = 2_000_000


@dataclass(frozen=True)
class HolderRiskResult:
    available: bool
    approved: bool
    reasons: tuple[str, ...]
    evidence: Mapping[str, Any]

    @property
    def decision(self) -> str:
        if not self.available:
            return "UNAVAILABLE"
        return "PASS" if self.approved else "BLOCK"


def _finite_number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} is missing or not numeric")
    result = float(value)
    if not isfinite(result) or result < 0:
        raise ValueError(f"{field} is invalid")
    return result


def _known_special_addresses(value: Any) -> set[str]:
    """Collect known pool/locker/creator addresses to reduce false positives."""
    found: set[str] = set()
    if isinstance(value, Mapping):
        for key, item in value.items():
            if isinstance(key, str) and len(key) >= 32:
                found.add(key)
            if isinstance(item, str) and len(item) >= 32:
                found.add(item)
            elif isinstance(item, Mapping):
                for candidate in ("address", "owner", "pubkey"):
                    address = item.get(candidate)
                    if isinstance(address, str) and len(address) >= 32:
                        found.add(address)
    return found


def analyze_holder_report(mint: str, report: Mapping[str, Any]) -> HolderRiskResult:
    """Validate report and calculate creator, top-holder and insider concentration."""
    if not isinstance(report, Mapping) or report.get("mint") != mint:
        return HolderRiskResult(False, False, ("RugCheck report missing or mint mismatch",), {})

    try:
        token = report.get("token")
        if not isinstance(token, Mapping):
            raise ValueError("token metadata is missing")
        supply = _finite_number(token.get("supply"), "token.supply")
        if supply <= 0:
            raise ValueError("token supply must be positive")

        creator = report.get("creator")
        if not isinstance(creator, str) or not creator:
            raise ValueError("creator wallet is missing")
        creator_balance = _finite_number(report.get("creatorBalance"), "creatorBalance")
        creator_pct = creator_balance / supply * 100
        holders = report.get("topHolders")
        if not isinstance(holders, list) or not holders:
            raise ValueError("top holder list is missing")

        special = _known_special_addresses(report.get("knownAccounts"))
        owner_percent: dict[str, float] = {}
        insider_percent = 0.0
        parsed_holders = 0
        for holder in holders[:20]:
            if not isinstance(holder, Mapping):
                continue
            owner = holder.get("owner")
            if not isinstance(owner, str) or not owner:
                owner = holder.get("address")
            if not isinstance(owner, str) or not owner:
                continue
            pct = _finite_number(holder.get("pct"), "topHolders.pct")
            if pct > 100:
                raise ValueError("holder percentage exceeds 100")
            parsed_holders += 1
            if holder.get("insider") is True:
                insider_percent += pct
            if owner not in special and holder.get("address") not in special:
                owner_percent[owner] = max(owner_percent.get(owner, 0.0), pct)

        if parsed_holders == 0:
            raise ValueError("no valid holder owners were returned")

        top_wallets = sorted(owner_percent.values(), reverse=True)[:10]
        top10_pct = min(100.0, sum(top_wallets))
        insider_pct = min(100.0, insider_percent)

        mint_authority = token.get("mintAuthority")
        freeze_authority = token.get("freezeAuthority")
        graph_insiders = report.get("graphInsidersDetected", 0)
        if isinstance(graph_insiders, bool) or not isinstance(graph_insiders, (int, float)):
            graph_insiders = 0
        risks = report.get("risks") if isinstance(report.get("risks"), list) else []
        danger_risks = [
            str(risk.get("name") or "unnamed danger risk")
            for risk in risks
            if isinstance(risk, Mapping) and str(risk.get("level", "")).lower() == "danger"
        ]

        evidence = {
            "creator": creator,
            "creator_pct": round(creator_pct, 3),
            "top10_wallets_pct": round(top10_pct, 3),
            "insider_holders_pct": round(insider_pct, 3),
            "holders_analyzed": parsed_holders,
            "insider_accounts_detected": int(graph_insiders),
            "mint_authority_present": bool(mint_authority),
            "freeze_authority_present": bool(freeze_authority),
            "rugcheck_score": report.get("score"),
            "rugcheck_score_normalised": report.get("score_normalised"),
            "report_detected_at": report.get("detectedAt"),
        }

        reasons: list[str] = []
        if creator_pct >= 10:
            reasons.append(f"creator wallet holds {creator_pct:.1f}% of supply (limit 10%)")
        if top10_pct >= 50:
            reasons.append(f"top 10 non-pool holder wallets control {top10_pct:.1f}% (limit 50%)")
        if insider_pct >= 10:
            reasons.append(f"detected insider holders control {insider_pct:.1f}% (limit 10%)")
        if graph_insiders >= 5:
            reasons.append(f"RugCheck detected {int(graph_insiders)} insider wallets")
        if mint_authority:
            reasons.append("mint authority is still active")
        if freeze_authority:
            reasons.append("freeze authority is still active")
        if danger_risks:
            reasons.extend("RugCheck danger: " + name for name in danger_risks[:5])

        return HolderRiskResult(
            True, not reasons,
            tuple(reasons) if reasons else ("holder and creator checks passed",),
            evidence,
        )
    except (TypeError, ValueError, ZeroDivisionError) as exc:
        return HolderRiskResult(False, False, (f"invalid holder report: {exc}",), {})


def fetch_holder_report(mint: str) -> dict[str, Any] | None:
    """Fetch a public cached RugCheck report; no API key or wallet is required."""
    if not isinstance(mint, str) or not mint.strip():
        return None
    url = f"{RUGCHECK_BASE_URL}/{mint.strip()}/report"
    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "PUMP-AI-paper-monitor/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                return None
            raw = response.read(MAX_REPORT_BYTES + 1)
        if len(raw) > MAX_REPORT_BYTES:
            return None
        payload = json.loads(raw)
        return payload if isinstance(payload, dict) else None
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        return None


class HolderAnalysisAgent:
    """Fail-closed holder gate placed before the LLM and paper-entry logic."""

    name = "holder_analysis"

    def analyze(self, mint: str, report: Mapping[str, Any] | None) -> HolderRiskResult:
        if report is None:
            return HolderRiskResult(
                False, False,
                ("holder report unavailable; entry blocked until ownership can be checked",),
                {},
            )
        return analyze_holder_report(mint, report)

    def fetch_and_analyze(self, mint: str) -> HolderRiskResult:
        return self.analyze(mint, fetch_holder_report(mint))
