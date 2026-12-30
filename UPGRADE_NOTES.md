# OmegaBot 1.1.0 improvement release — review and verification

## Changes

| Original issue | Update |
|---|---|
| General Redis signals could execute paper orders without running bots | Only explicitly started DB-backed paper bots evaluate their selected DSL. Advisory signals never directly place trades. |
| Celery and API could both execute signals | Single API writer, legacy Celery trading tasks no-op. |
| Arbitrary fill price, side, negative qty | Strict market-only schema, server-side fresh quotes, positive finite inputs. |
| Unlimited buying, invalid sells | Separate currency wallets, enforce risk caps, reject overselling. |
| Kill switch only stopped tasks | Durable DB flag, stop bots, block buys until explicit unlock. |
| P&L/cash double counting and mixed INR/USDT | Marked positions, closed realized P&L, separate wallets and recorded snapshots. |
| Position close only flipped a DB boolean | Full paper exit order, fill and accounting update. |
| Fake "live" status | Paper-only UI, source-tagged quote/chart data, no browser random-price fallback. |
| Public unauthenticated API | Optional local operator password, mandatory production authentication and HTTPS origins. |
| Webhook claimed success without executing | Honest 501; no order. |
| DB startup ignored failed table creation | Atomic create_all and readiness checks. |
| Dependency installation conflict | Compatible Motor/PyMongo versions; updated Next.js and Axios within existing major versions. |

## Verification

The new tests exercise SQLite-backed order/fill/position records and auth through
the actual ASGI API. Quote and bot-bar inputs are controlled in tests; no broker
connectivity or real order execution is tested. Existing independent backtester,
schema, strategy and mock-broker tests are also run. The previously failing
crossover test now models a genuine post-warmup crossover, and the P&L test
compares the value before mutation rather than two references to the same
mutable object. The DSL rejects unrecognized entry keys.

Frontend type checking and production compilation are checked independently.
Full PostgreSQL/Redis/Docker integration, browser interaction, real exchange
availability, external AI services, ongoing security auditing and deployment
have not been verified in this environment.

## Review before merging

- Back up old paper records; reconcile legacy balance data. New fills have
  currency/source/realized-P&L tags, but old fills cannot reliably be retroactively
  interpreted.
- Historical backtests are demo-only; the separate experimental AI engine is
  retained, not certified or used to execute real orders.
- Run CI and test your chosen data sources and environment. Live trading remains
  deliberately disabled. Do not connect real account credentials expecting
  live fills.
