# Market intelligence — first implementation slice

This branch introduces a deterministic, side-effect-free market intelligence
component that compares two observations for the same token mint.

## Signals

- Liquidity change between observations.
- Price change between observations.
- Rolling five-minute volume change.
- Buyer/seller ratio deterioration.
- Seller dominance using the observed buy and sell counts.

## Decisions

- `WAIT`: no valid prior observation is available, or the prior observation
  is stale. A first observation is never treated as approval.
- `WATCH`: seller pressure is elevated or buyer ratio has deteriorated.
- `BLOCK`: liquidity has fallen by at least 10%, seller pressure coincides
  with a falling price, or price falls at least 5% while rolling volume does
  not decline.
- `PASS`: none of the configured deterioration signals was detected.

These are initial conservative heuristics, not a proven profitable strategy.
They must be calibrated against historical and paper-trading data.

## Integration boundary

This module is intentionally not wired into the live candidate queue yet.
The current bot receives one market snapshot per newly discovered mint and
deduplicates that mint; a reliable second observation requires a separate
scheduled recheck/watchlist flow. Connecting a one-shot snapshot to this
agent would incorrectly label candidates as `WAIT` or bypass the comparison.

The next integration change must add bounded candidate rechecks, expiry,
queue limits, and explicit handling for `WAIT`/ `WATCH`/ `BLOCK` before
the risk manager can approve a virtual entry.

No wallet, private key, real transaction, or paid data source is used.
