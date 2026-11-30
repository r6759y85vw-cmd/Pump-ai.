# Pump-ai 2.0 — AI Team Architecture

## Goal

Evolve the existing Pump-ai Telegram bot into a modular, multi-agent paper-trading system without replacing its working market-data, SQLite, GigaChat, or Telegram components.

**Safety boundary:** simulation only. No wallet connection, private keys, transaction signing, real buys, or real sells. The existing `SIMULATION_MODE=true` startup guard remains mandatory.

## Current baseline

- PumpPortal new-token WebSocket discovery.
- DexScreener market-data lookup and deterministic market score.
- One GigaChat risk-analysis call for candidates passing the pre-filter.
- SQLite virtual accounts and positions.
- Virtual position sizing from $1 to $10, up to 10 open positions.
- Existing exits in `analytics.py`: profit protection trigger +3%, protection floor +2.5%, partial take-profit +5%, final take-profit +7%, stop-loss -10%.

The current AI does not receive verified developer-wallet history, holder concentration, bundle detection, mint/freeze authority, or contract audit data. Agents must never claim these checks were performed unless the evidence is actually integrated.

## Agent roles

### 1. Market Scanner
Normalizes PumpPortal events and DexScreener pairs. Outputs candidate identity, source timestamps, liquidity, volume, transaction counts, price changes, and data-quality flags. Deduplicates by mint and rejects malformed data.

### 2. Market Analyst
Evaluates momentum, buy/sell pressure, liquidity quality, volatility, and available historical observations. Separates measured facts from hypotheses and never promises returns.

### 3. Risk Manager
Returns PASS, REVIEW, or BLOCK with explicit reasons and missing evidence. Critical risks and contradictory evidence block entry. Missing security evidence is UNKNOWN, not a clean audit. Deterministic Python hard limits cannot be overridden by an LLM.

### 4. Trade Manager
Proposes paper-only BUY / HOLD / PARTIAL_SELL / SELL instructions. Keeps the existing $1–$10 confidence-based sizing, maximum 10 open positions, and current exit rules until separately tested. Has no wallet or transaction capability.

### 5. Portfolio Manager
Reads SQLite positions and price updates; calculates exposure, realized/unrealized P&L, and alerts. Accounting remains deterministic Python, never model-generated.

### 6. Code Auditor / Developer Agent
Reads GitHub issues, logs, test failures, and proposed changes. Produces diagnosis, minimal patch, tests, and a pull request. Starts read-only. No production secrets, Railway variable access, direct merge, deployment, or unapproved changes to trading thresholds.

### 7. AI Orchestrator
Routes tasks, enforces deadlines, validates structured outputs, records agent decisions, and assembles the final recommendation. Cannot waive deterministic risk limits.

## Decision pipeline

1. Scanner discovers and normalizes a candidate.
2. Deterministic market pre-filter checks data validity and hard thresholds.
3. Analyst produces a structured report.
4. Risk Manager returns PASS / REVIEW / BLOCK.
5. Auditor checks evidence consistency and missing data.
6. Trade Manager proposes a paper action.
7. Deterministic Python validates balance, duplicate position, exposure, and position limits.
8. Portfolio Manager records the result in SQLite.
9. Telegram receives an asynchronous notification; delivery must never control trading logic.

Any agent timeout, invalid schema, unavailable model, or contradictory critical evidence means no new paper entry. Price monitoring and management of already-open paper positions continue.

## Implementation phases

### Phase 0 — Stabilize
- Resolve and merge the Telegram flood-control PR before building on top of it.
- Test queue behavior, RetryAfter handling, and the invariant that notification failures cannot skip paper-trading bookkeeping.
- Confirm Railway persistent storage for SQLite.

### Phase 1 — Agent contracts
- Add typed input/output schemas and a shared agent interface.
- Implement deterministic Scanner, Portfolio Manager, and Risk Manager first.
- Keep the existing GigaChat integration behind one model adapter.
- Log every agent result, source timestamp, and decision reason.

### Phase 2 — Multi-agent analysis
- Add Analyst and Auditor with bounded prompts and strict JSON schemas.
- Reuse the same market snapshot across agents to avoid inconsistent data and unnecessary API calls.
- Add timeouts, retries, deduplication, and bounded queues.

### Phase 3 — Paper Trade Manager
- Integrate agent recommendations with existing deterministic entry/exit code.
- Replay historical snapshots and run paper simulations before changing thresholds.
- Compare results with the current single-agent baseline.

### Phase 4 — Development agent
- Start in read-only diagnostics mode.
- Allow proposed code changes only in a separate branch and pull request.
- Require tests and human approval before merge or deployment.

### Phase 5 — Optional model gateway
- Evaluate LiteLLM only if multiple model providers are actually available and affordable.
- Set per-agent budgets, rate limits, and cost logs before enabling additional models.
- Do not require paid Grok API access for the first implementation.

## Non-negotiable engineering rules

- Deterministic Python owns balances, position sizing, hard risk limits, and trade accounting.
- LLM agents advise; they do not execute transactions or modify their own safety limits.
- No secrets in prompts, logs, Git history, or model context.
- Every decision is traceable to market evidence and agent outputs.
- Telegram is an output channel, not a dependency of the trading engine.
- Add one agent at a time; measure latency, failure rate, API usage, and paper-trading outcomes before adding the next.
