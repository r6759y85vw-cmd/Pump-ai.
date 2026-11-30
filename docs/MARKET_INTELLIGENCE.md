# Market intelligence — repeated snapshot checks

The bot compares two DexScreener observations for the same mint before asking
GigaChat to review an otherwise eligible candidate.

## Signals

- Liquidity change between observations.
- Price change between observations.
- Rolling five-minute volume change.
- Buyer/seller ratio deterioration.
- Seller dominance using observed buy and sell counts.

## Decisions

- `WAIT`: no valid prior observation is available, or the prior observation
  is stale. A first observation is never treated as approval.
- `WATCH`: seller pressure is elevated or buyer ratio has deteriorated.
  The candidate may continue to GigaChat with the warnings attached.
- `BLOCK`: liquidity has fallen by at least 10%, seller pressure coincides
  with a falling price, or price falls at least 5% while rolling volume does
  not decline.
- `PASS`: none of the configured deterioration signals was detected.

These are initial heuristics, not a proven profitable strategy. They must be
calibrated against historical and paper-trading data.

## Candidate flow

1. The new-token listener queues a mint once.
2. The analysis worker fetches and scores the first market snapshot.
3. Candidates passing the existing deterministic pre-filter are sent to a
   bounded recheck queue (capacity 200).
4. Five concurrent workers wait 12 seconds, then fetch the second snapshot.
   If no pair is returned, the worker waits another 8 seconds and retries once.
5. The intelligence agent compares the snapshots. A severe `BLOCK` rejects
   the candidate; `WATCH` warnings are attached to the latest market data.
6. GigaChat and the existing deterministic Risk Manager process the latest
   snapshot. Virtual entries use the latest observed price and metrics.

If the recheck queue is full or the second snapshot cannot be obtained, the
candidate is skipped rather than approved. Candidates below the initial
pre-filter continue through the existing no-entry / notification path.

## Limits

- Snapshot history is held in memory and is lost on Railway restarts.
- This is a two-point comparison, not continuous wallet tracking or a
  full transaction-level tape.
- Five-minute volume and transaction counts are rolling DexScreener metrics,
  not cumulative counters; their changes are interpreted as approximate
  signals only.
- No wallet, private key, real transaction, or paid data source is used.
- This branch is not deployed to Railway and does not change `main`.
