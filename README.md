# PUMP AI

Telegram bot for Pump.fun token monitoring, market-data screening, and **virtual paper trading only**.

## Safety boundary

- No wallet connection, private keys, transaction signing, real buys, or real sells.
- Startup is blocked unless `SIMULATION_MODE=true`.
- Paper positions are database records only; they do not touch Solana.
- The score is a market-activity indicator, not a guarantee, investment recommendation, or smart-contract audit.

## Current features

- Free PumpPortal `subscribeNewToken` WebSocket stream.
- DexScreener public market data for Solana token pools.
- Transparent 0–100 activity score using liquidity, 5-minute volume, transaction count, buy/sell ratio, and short-term price change.
- GigaChat risk opinion for candidates passing the pre-filter; virtual entries require AI approval with confidence >=55 and low/medium risk. Critical risks and clear selling pressure remain rejection reasons. AI/API failures block entries.
- AI is limited to supplied DexScreener data. Developer wallets, bundle groups, holder distribution, mint/freeze authority, and social checks are not yet integrated.
- Warnings when liquidity or activity is low; holder distribution and contract risks are explicitly marked as unchecked.
- Optional automatic paper entries sized from $1–$10 by AI confidence, maximum 10 open positions, virtual 1% fee, $500 minimum liquidity, and activity score threshold 25/100. Exit plan: protect after +3% (close remaining if price falls to +2.5%), sell 50% at +5%, sell the remainder at +7%, and hard stop-loss at -10%. Open positions are price-checked about every 15 seconds.
- SQLite paper portfolio and trade history.
- Starting virtual balance: $20 per Telegram chat (configurable).

## Telegram commands

- `/start` — initialize the bot
- `/help` — show all commands
- `/status` — runtime mode and monitor status
- `/balance` — free virtual balance
- `/monitor_on` — receive new-token analysis
- `/monitor_off` — stop new-token notifications
- `/paper_on` — enable automatic virtual entries (also enables analysis notifications)
- `/paper_off` — stop opening new virtual positions; existing positions keep being tracked
- `/portfolio` — show balance, open positions, and virtual P/L
- `/paper_sell MINT` — close a virtual position by token mint address
- `/help` — show commands

## Market-data limitations

PumpPortal's free new-token stream reports token creation events, not ongoing per-token trades. The bot therefore looks up pools and aggregate market data through DexScreener. A brand-new token may not have an indexed pool yet, so its analysis can be skipped until a pool appears. Holder concentration, mint/freeze authority, and contract-level security are not audited by this score. A high score must not be interpreted as proof that a token is safe.

## Persistence on Railway

The SQLite file defaults to `pump_ai.db` in the service working directory. Railway's container filesystem may be replaced during redeploys. To keep the virtual portfolio across deployments, attach a Railway Volume (for example mounted at `/data`) and set `PUMP_AI_DB=/data/pump_ai.db` in the service Variables.

## Setup

1. Clone this repository.
2. Install dependencies with `pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and set the Telegram bot token.
4. Keep `SIMULATION_MODE=true`.
5. Run `python bot.py`.

## Environment variables

- `TELEGRAM_BOT_TOKEN` — token from @BotFather; store it only in Railway Variables or local `.env`.
- `SIMULATION_MODE=true` — required safety switch.
- `GIGACHAT_AUTH_KEY` — GigaChat Authorization Key, set only in Railway Variables.
- `GIGACHAT_SCOPE=GIGACHAT_API_PERS` — personal API scope.
- `GIGACHAT_MODEL=GigaChat` — model used for risk assessment.
- `GIGACHAT_CA_CERT` — PEM contents of the Russian Trusted Root CA certificate required for TLS verification (keep certificate validation enabled).
- `START_BALANCE_USD=100` — virtual starting balance.
- `PUMP_AI_DB=pump_ai.db` — optional SQLite path; use a mounted volume path on Railway for durable storage.
