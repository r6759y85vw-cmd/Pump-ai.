# PUMP AI

Telegram-controlled Pump AI starter project. The initial version runs in **simulation mode only** and does not connect to a wallet, sign transactions, or place real trades.

## Current features

- Telegram commands: `/start`, `/help`, `/status`, `/balance`
- Configurable simulated starting balance (default: **$20**)
- Simulation mode is enabled by default
- No private keys or wallet secrets are required

## Requirements

- Python 3.10+
- A Telegram bot token from BotFather

## Setup

1. Clone this repository.
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env`.
4. Put your Telegram bot token in `.env`.
5. Run:

   ```bash
   python bot.py
   ```

## Telegram commands

- `/start` — initialize the bot
- `/help` — show commands
- `/status` — show runtime mode and configuration
- `/balance` — show simulated balance

## Safety

This repository is a development scaffold, not a profitable-trading system. It does not fetch token prices or execute blockchain transactions. Keep `SIMULATION_MODE=true` while testing. Never commit `.env`, seed phrases, private keys, or API secrets.

## Planned modules

- Market-data adapter
- Token screening and risk checks
- Paper-trading engine with trade history
- Telegram controls for simulation
- Tests and structured logging
