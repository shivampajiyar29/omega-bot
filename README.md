# OmegaBot — paper trading workstation

OmegaBot is a FastAPI + Next.js personal algorithmic trading project. This update
keeps the existing dashboard, strategy builder, charts, paper-trading screen,
portfolio, backtester and connector catalog, but makes the active execution path
explicitly **paper-only**. It is not an investment service or a validated live
broker integration.

## Quick start (Windows, macOS or Linux)

Install Docker Desktop or Docker Engine with Compose v2. From this directory:

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
docker compose up --build
```

**Linux / macOS**

```bash
cp .env.example .env
docker compose up --build
```

Then open:

- Dashboard: http://localhost:13000
- API docs: http://localhost:18000/docs
- Health: http://localhost:18000/health

Allow the API and Redis to start before trading. No exchange API keys are required.
All published ports in the root Compose file bind to loopback. The default
development configuration has no login, so **do not expose it to a network**.

To protect even your local instance, edit `.env` and set a unique
`ADMIN_PASSWORD` (at least 12 characters) and random `SECRET_KEY` (at least
32 characters). Generate a secret with `python -c "import secrets; print(secrets.token_hex(32))"`.
Restart the stack. The browser will ask for the operator password. Never commit
`.env`, credentials, local databases or Redis dumps. For external deployments,
production mode, HTTPS, exact CORS origin configuration, and secure passwords
are mandatory; production Compose has not been exercised in this environment.

## How to use

1. Select a supported symbol on Paper Trading. INR and USDT are separate
   virtual wallets (₹10,00,000 and 10,000 USDT).
2. Place a positive-quantity market buy or sell. A current server-side tick is
   required; a missing or stale tick rejects the trade. No fabricated
   caller-supplied fill prices or short sales are accepted.
3. Create a strategy in Strategy Builder and create a paper bot for that
   strategy. Starting a bot explicitly enables its selected strategy for that
   symbol. A bot uses an immutable DSL snapshot and waits for sufficient
   completed sampled bars (at least 30; a 15-minute strategy normally needs
   7.5 hours of uninterrupted samples). Advisory signals do not execute orders.
4. Use **KILL ALL** in the top bar to stop bots and block new buys. Existing
   positions are not automatically liquidated. You can manually sell open paper
   positions. Use **UNLOCK PAPER** to allow new entries; bots remain stopped.
5. The portfolio records fills and shows actual simulated accounting. A
   historical equity curve only appears when snapshots have been recorded.

## How the system fits together

The browser talks to the FastAPI service. The API reads and writes paper
accounting in the database and uses Redis for market data and streaming. Market
quotes can come from public Binance endpoints or the clearly labeled simulated
Indian-market feed. Broker connectors are catalog entries; they do not send
real orders.

```mermaid
flowchart LR
    Operator[Operator in browser]
    Web[Next.js web app]
    API[FastAPI API]
    Paper[Paper trading and risk checks]
    DB[(Database\nwallets, bots, orders, fills)]
    Redis[(Redis\nmarket cache and stream)]
    Binance[Public Binance quotes]
    Sim[Simulated Indian quotes]
    AI[Optional AI services]

    Operator --> Web
    Web -->|HTTP and WebSocket| API
    API --> Paper
    Paper <--> DB
    API <--> Redis
    Binance --> Redis
    Sim --> Redis
    API -. optional assistant requests .-> AI
```

## Paper bot execution flow

Starting a bot opts that bot into evaluating its saved strategy. It waits for
enough completed sampled bars before producing a decision. A decision is still
checked against the paper risk limits and a fresh server-side quote before a
simulated fill is recorded.

```mermaid
flowchart TD
    Start([Operator starts a paper bot]) --> Validate{Strategy supported?}
    Validate -->|No| Reject[Reject bot start]
    Validate -->|Yes| Sample[Collect market samples]
    Sample --> Warmup{Enough completed bars?}
    Warmup -->|No| Sample
    Warmup -->|Yes| Evaluate[Evaluate the bot strategy]
    Evaluate --> Decision{Entry or exit decision?}
    Decision -->|No| Sample
    Decision -->|Yes| Risk{Risk limits and fresh quote pass?}
    Risk -->|No| Skip[Skip order]
    Risk -->|Yes| Fill[Simulate paper fill]
    Fill --> Update[Update wallet, position, and portfolio]
    Skip --> Sample
    Update --> Sample
    Kill[KILL ALL] --> Halt[Stop bots and block new buys]
```

These flows describe the local paper simulator. They do not connect to a live
broker or place real orders.

## Data and execution limitations

- Public Binance quotes are marked live when fetched successfully; Indian
  equities and failed Binance fetches use explicitly marked simulated data.
  Samples are not exchange OHLCV. Bots use completed sampled bars with no
  volume, and continuity is reset if the source changes or samples go stale.
- Historical charts may use synthetic candles; backtests currently use
  synthetic history. Neither is evidence of actual strategy profitability.
- Supported automated strategies: long-only, standard price/EMA/SMA/RSI/MACD/
  Bollinger/ATR indicators and fixed quantity or fixed notional sizing,
  supported percentage exits. Unsupported strategies are rejected at start.
  Stops are checked at completed bars and fills are simulated; they are not
  guaranteed stop-loss orders. No brokerage, tax, fees, slippage, order book,
  volume or real brokerage settlement is modeled in the DB paper simulator.
- Risk checks enforce hard per-order notional, wallet balance, open position
  count, paper exposure, symbol restrictions, and loss cap on entries.
  Default INR max order is ₹50,000, loss cap ₹5,000; USDT defaults 500 and 50.
  Loss metric is UTC day's realized P&L plus current unrealized P&L. Legacy
  fills may not have realized-P&L tags. INR profile limits can tighten
  defaults, bot-specific caps use that bot's currency. Trading hours and
  per-trade-loss profile fields are not guaranteed broker-level controls.
- One running bot per symbol; a running bot controls the shared wallet's open
  position for that symbol. Stop before manual trades. Use one API process;
  Celery's legacy trade-writing tasks are intentionally disabled. Bots stop
  after API restart and require explicit reactivation.
- No real broker orders, live cancellations, or external webhook execution.
  Connector catalog and optional AI experiments are retained; they have not
  been verified as live integrations. Webhook execution returns HTTP 501.
- Single-operator cookie authentication (optional for loopback dev, required
  for production); not a multi-tenant identity or security-audited service.

## Upgrade an existing checkout

Back up the database and Redis before updating. This release is safest with
a fresh paper database: old data may contain mixed-currency trades, forged
fill prices, incomplete closes, or missing daily P&L tags. No historical
balances are silently repaired. Reconcile legacy data before reuse. Do not
run the old and new API against the same database simultaneously.

The distribution includes the full updated source and a Git patch based on
upstream tree `58c3d2eb9fc63af96791d24c9fb4a17b3ea16ec9`. Apply the patch on
a separate branch of your existing repository; review the diff before pushing.
Tracked caches/logs and binary build artifacts are not included in the source
distribution.

## Development and checks

Backend (Python 3.11 recommended), from apps/api:

```bash
python -m venv .venv
# activate the environment for your OS
pip install -r requirements.txt
python -m pytest -m "not integration"
python -m compileall -q app
```

Integration tests require an actual Redis service and test database. Use a
dedicated database (the test suite creates/drops tables).

Frontend, from apps/web:

```bash
npm ci
npm run type-check
npm run build
```

For direct development, start Redis, configure API environment variables and
`uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1`. Run
`npm run dev` in the web folder with `NEXT_PUBLIC_API_URL=http://localhost:8000`
and `NEXT_PUBLIC_WS_URL=ws://localhost:8000` (defaults).

See [UPGRADE_NOTES.md](UPGRADE_NOTES.md) for the review findings and verification.
