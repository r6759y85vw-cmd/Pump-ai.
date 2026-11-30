# Market intelligence — repeated snapshot checks

The bot compares three DexScreener observations for each eligible mint before
asking GigaChat to review it.

## Signals and decisions

- Liquidity and price changes; rolling five-minute volume changes.
- Buyer/seller ratio deterioration and seller dominance.
- Approximate buy/sell activity rates and acceleration, calculated from
  three observations using their actual elapsed times.
- `WAIT`: no valid prior observation or stale data; never an approval.
- `WATCH`: elevated seller pressure, deteriorating buyer ratio, or sell
  activity accelerating while buy activity slows. Warnings go to GigaChat
  and the deterministic risk gate.
- `BLOCK`: liquidity falls by at least 10%, seller pressure coincides with
  falling price, or price falls at least 5% while rolling volume does not fall.
- `PASS`: none of the configured deterioration signals was detected.

Acceleration is a warning only and does not independently block a candidate.
Thresholds are initial heuristics, not a proven profitable strategy.

## Candidate flow

1. The listener queues each new mint once; the analysis worker fetches snapshot 1.
2. Eligible candidates enter the bounded recheck queue (capacity 200).
3. Five workers wait 12 seconds and fetch snapshot 2, then wait 12 seconds
   and fetch snapshot 3. Each missing pair is retried once after 8 seconds.
4. The intelligence agent compares snapshots and calculates approximate
   activity-rate changes. GigaChat and Risk Manager receive the latest data.
5. Virtual entries use the third snapshot. If either follow-up snapshot is
   unavailable, the candidate is skipped rather than approved.

## Limits

- History is in memory and is lost on Railway restarts.
- This is not wallet tracking or a transaction-level event tape.
- DexScreener buy/sell counts and volume are rolling five-minute aggregates,
  not cumulative counters. Differences can be noisy or negative as old trades
  leave the window; derived rates and acceleration are approximate signals.
- No wallet, private key, real transaction, or paid data source is used.
- This branch is not deployed to Railway and does not change `main`.
