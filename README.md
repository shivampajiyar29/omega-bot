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

## How OmegaBot works

Click a card to expand its details here. Click again to collapse it.

### Paper trading architecture

<table>
<tr><td align="center" valign="top" colspan="6">
<details>
<summary><picture><img src="docs/omega/0.svg" width="54%" alt="Next.js dashboard · Workspace"></picture></summary>
<p><strong>Next.js dashboard</strong> · Workspace</p>
<p>The dashboard sends manual requests to FastAPI and receives WebSocket updates. The server selects the fill price.</p>
<a href="apps/api/app/main.py">View main.py</a>
</details>
</td></tr>
<tr><td align="center" valign="top" colspan="3">
<details>
<summary><picture><img src="docs/omega/1.svg" width="87%" alt="Market stream · Quotes"></picture></summary>
<p><strong>Market stream</strong> · Quotes</p>
<p>Public Binance quotes feed crypto symbols. Indian equities and failed crypto requests use labelled simulated prices. Advisory signals cannot place orders.</p>
<a href="apps/api/app/services/market_stream.py">View market_stream.py</a>
</details>
</td><td align="center" valign="top" colspan="3">
<details>
<summary><picture><img src="docs/omega/2.svg" width="87%" alt="FastAPI · Server"></picture></summary>
<p><strong>FastAPI</strong> · Server</p>
<p>FastAPI starts the market stream and bot loop. Manual and automated orders share one paper trading service.</p>
<a href="apps/api/app/main.py">View main.py</a>
</details>
</td></tr>
<tr><td align="center" valign="top" colspan="2">
<details>
<summary><picture><img src="docs/omega/3.svg" width="87%" alt="Redis · Market data"></picture></summary>
<p><strong>Redis</strong> · Market data</p>
<p>Redis caches ticks and sampled bars. Stale samples or a change of price source reset bar continuity.</p>
<a href="apps/api/app/services/market_stream.py">View market_stream.py</a>
</details>
</td><td align="center" valign="top" colspan="2">
<details>
<summary><picture><img src="docs/omega/4.svg" width="87%" alt="Paper trading · Execution"></picture></summary>
<p><strong>Paper trading</strong> · Execution</p>
<p>The service checks fresh prices and order limits. Stop the running bot before trading its symbol manually.</p>
<a href="apps/api/app/services/paper_trading.py">View paper_trading.py</a>
</details>
</td><td align="center" valign="top" colspan="2">
<details>
<summary><picture><img src="docs/omega/5.svg" width="87%" alt="PostgreSQL · Ledger"></picture></summary>
<p><strong>PostgreSQL</strong> · Ledger</p>
<p>PostgreSQL stores orders, positions and fills in the local Docker stack. INR and USDT balances stay separate.</p>
<a href="apps/api/app/services/paper_trading.py">View paper_trading.py</a>
</details>
</td></tr>
</table>

## When does a bot trade?

<details>
<summary><picture><img src="docs/omega/6.svg" width="94%" alt="Start a paper bot · Strategy"></picture></summary>
<p><strong>Start a paper bot</strong> · Strategy</p>
<p>Starting a bot enables a saved strategy snapshot for one symbol. After an API restart, start the bot again explicitly.</p>
<a href="apps/api/app/services/paper_trading.py">View paper_trading.py</a>
</details>

<details>
<summary><picture><img src="docs/omega/7.svg" width="94%" alt="Wait for completed bars · Market data"></picture></summary>
<p><strong>Wait for completed bars</strong> · Market data</p>
<p>The bot needs at least 30 completed sampled bars and a new eligible bar. At 15 minutes per bar, 30 bars span 7.5 hours.</p>
<a href="apps/api/app/services/market_stream.py">View market_stream.py</a>
</details>

<details>
<summary><picture><img src="docs/omega/8.svg" width="94%" alt="Evaluate the strategy · Decision"></picture></summary>
<p><strong>Evaluate the strategy</strong> · Decision</p>
<p>The evaluator reads completed bars and the current position. Without an entry or exit decision, the bot waits.</p>
<a href="apps/api/app/services/paper_trading.py">View paper_trading.py</a>
</details>

<details>
<summary><picture><img src="docs/omega/9.svg" width="94%" alt="Size a buy or close a position · Order"></picture></summary>
<p><strong>Size a buy or close a position</strong> · Order</p>
<p>A buy requires no open position. Fixed notional sizing converts value to quantity using a fresh tick. An exit closes the existing long position.</p>
<a href="apps/api/app/services/paper_trading.py">View paper_trading.py</a>
</details>

<details>
<summary><picture><img src="docs/omega/10.svg" width="94%" alt="Check price and risk limits · Validation"></picture></summary>
<p><strong>Check price and risk limits</strong> · Validation</p>
<p>Missing or stale server quotes block orders. Buys also face wallet, exposure and loss limits. Failed checks produce no fill.</p>
<a href="apps/api/app/services/paper_trading.py">View paper_trading.py</a>
</details>

<details>
<summary><picture><img src="docs/omega/11.svg" width="94%" alt="Record the simulated fill · Portfolio"></picture></summary>
<p><strong>Record the simulated fill</strong> · Portfolio</p>
<p>A simulated fill updates the paper balance and position. The portfolio reflects the result. No order is sent to a live broker.</p>
<a href="apps/api/app/services/paper_trading.py">View paper_trading.py</a>
</details>

**KILL ALL** stops bots and blocks buys. Open positions stay in the wallet
and can still be sold manually. **UNLOCK PAPER** allows new entries again.
Restart each bot explicitly to resume automation.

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
  Loss metric is UTC day's realized P&amp;L plus current unrealized P&amp;L. Legacy
  fills may not have realized-P&amp;L tags. INR profile limits can tighten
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
fill prices, incomplete closes, or missing daily P&amp;L tags. No historical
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
