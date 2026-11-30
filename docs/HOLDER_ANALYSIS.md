# Holder analysis

Before any AI review or paper entry, Pump-ai requests a public RugCheck token
report for the exact mint address.

## Required evidence

- Report mint must exactly match the candidate mint.
- Creator address and creator token balance.
- Token supply and mint/freeze authorities.
- Top-holder list with owner wallet addresses and percentages.
- RugCheck insider flags, insider-account count, and danger-level findings.

The gate fails closed: unavailable, oversized, malformed, incomplete, or
mint-mismatched reports block the candidate. A report failure is not treated
as a clean result.

## Initial hard-block rules

- Creator holds at least 10% of supply.
- Top 10 non-pool owner wallets hold at least 50% in aggregate.
- Insider-flagged holders control at least 10%.
- RugCheck detects at least five insider accounts.
- Mint authority or freeze authority remains active.
- RugCheck returns any risk with level `danger`.

These are conservative initial heuristics, not proven optimal thresholds.
A large concentration may be legitimate; known pool/locker addresses reported
by RugCheck are excluded from the top-wallet calculation. Unknown or
unclassified accounts are not automatically assumed to be safe.

## Data source and limitations

The module uses the public, cached RugCheck endpoint:

`GET https://api.rugcheck.xyz/v1/tokens/{mint}/report`

No API key, wallet connection, private key, paid service, or transaction
signing is required. Free reports may be cached and may be unavailable or
stale. The report's `detectedAt` value is retained in the evidence but is not
a guarantee of freshness.

RugCheck's top-holder list is bounded (up to 20 entries in this integration),
so top-10 concentration is an estimate based on returned entries, not a
complete census of every holder. Creator wallet holdings are reported
separately. Insider relationships are only those detected and exposed by
RugCheck; the bot does not independently prove common ownership.

A clean report is not a guarantee against a rug pull or future coordinated
selling. This feature only gates virtual paper entries; no live trading or
wallet execution is implemented.
