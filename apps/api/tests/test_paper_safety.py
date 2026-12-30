"""Exercise the DB-backed production paper service and HTTP boundary, not only the mock adapter."""
from datetime import datetime, timezone, timedelta
import asyncio
import pytest
from sqlalchemy import select, func
from pydantic import ValidationError

from app.models.models import Order, Fill, Position
from app.services import paper_trading as service, market_stream
from app.services.paper_account import accounts_for
from app.api.v1.endpoints.trading import TradeRequest
from app.core.config import settings


@pytest.fixture
async def ledger(tmp_path, monkeypatch):
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from app.models.models import Base
    from app.core import database
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/paper.db")
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    monkeypatch.setattr(service, "AsyncSessionLocal", factory)
    monkeypatch.setattr(database, "AsyncSessionLocal", factory)
    # Locks are loop-bound after contention; isolate per test.
    lock = asyncio.Lock()
    monkeypatch.setattr(service, "trade_lock", lock)
    from app.api.v1.endpoints import bots
    monkeypatch.setattr(bots, "trade_lock", lock)
    quotes = {"RELIANCE": 100.0, "BTCUSDT": 10000.0}
    monkeypatch.setattr(market_stream, "get_fresh_price",
        lambda symbol: {"price": quotes[symbol], "source": "simulated"} if symbol in quotes else None)
    yield factory, quotes
    await engine.dispose()


@pytest.mark.parametrize("bad", [
    {"side": "short", "quantity": 1}, {"side": "buy", "quantity": -1},
    {"side": "buy", "quantity": float("inf")}, {"side": "buy", "quantity": 1, "price": 1},
    {"side": "buy", "quantity": 1, "order_type": "limit"},
])
def test_http_trade_validation(bad):
    with pytest.raises(ValidationError):
        TradeRequest(symbol="RELIANCE", **bad)


@pytest.mark.asyncio
async def test_accounting_roundtrip_and_currencies(ledger):
    factory, quotes = ledger
    await service.place_paper_order("RELIANCE", "buy", 10)
    await service.place_paper_order("BTCUSDT", "buy", 0.01)
    quotes["RELIANCE"] = 120
    await service.mark_to_market_all()
    async with factory() as db:
        accounts = accounts_for(await service.paper_positions(db))
        assert accounts["INR"]["cash"] == 999000
        assert accounts["INR"]["total_value"] == 1000200
        assert accounts["USDT"]["cash"] == 9900
    await service.place_paper_order("RELIANCE", "sell", 4)
    await service.place_paper_order("RELIANCE", "sell", 6)
    async with factory() as db:
        a = accounts_for(await service.paper_positions(db))["INR"]
        assert a["cash"] == a["total_value"] == 1000200
        assert a["realized_pnl"] == 200
        assert a["unrealized_pnl"] == 0
        assert await service.daily_realized(db, "INR") == 200
        assert (await db.execute(select(func.count(Fill.id)))).scalar() == 4


@pytest.mark.asyncio
async def test_bad_orders_never_write(ledger):
    factory, quotes = ledger
    for symbol, side, qty in [
        ("UNKNOWN", "buy", 1), ("RELIANCE", "oops", 1), ("RELIANCE", "buy", -5),
        ("RELIANCE", "sell", 1), ("RELIANCE", "buy", 501), ("BTCUSDT", "buy", 1),
        ("TCS", "buy", 1),
    ]:
        with pytest.raises(service.PaperOrderError):
            await service.place_paper_order(symbol, side, qty)
    async with factory() as db:
        assert (await db.execute(select(func.count(Order.id)))).scalar() == 0


@pytest.mark.asyncio
async def test_kill_switch_blocks_buys_but_allows_manual_close(ledger):
    factory, quotes = ledger
    from app.api.v1.endpoints.bots import kill_all_bots, resume_trading
    await service.place_paper_order("RELIANCE", "buy", 10)
    async with factory() as db:
        await kill_all_bots(db)
    with pytest.raises(service.PaperOrderError):
        await service.place_paper_order("RELIANCE", "buy", 1)
    await service.place_paper_order("RELIANCE", "sell", 10)
    async with factory() as db:
        assert await service.killed(db)
        await resume_trading(db)
    await service.place_paper_order("RELIANCE", "buy", 1)


@pytest.mark.asyncio
async def test_advisory_signals_cannot_trade_without_enabled_bot(ledger):
    factory, _ = ledger
    await service.execute_pending_signals_async()
    async with factory() as db:
        assert (await db.execute(select(func.count(Order.id)))).scalar() == 0


@pytest.mark.asyncio
async def test_concurrent_sells_cannot_oversell(ledger):
    factory, _ = ledger
    await service.place_paper_order("RELIANCE", "buy", 10)
    results = await asyncio.gather(service.place_paper_order("RELIANCE", "sell", 10),
                                   service.place_paper_order("RELIANCE", "sell", 10),
                                   return_exceptions=True)
    assert sum(isinstance(r, service.PaperOrderError) for r in results) == 1
    async with factory() as db:
        a = accounts_for(await service.paper_positions(db))["INR"]
        assert a["cash"] == 1000000


def test_stale_seed_and_fresh_quotes(monkeypatch):
    # Restore genuine function; this test doesn't use the ledger fixture.
    def tick(age, source):
        return {"price": 100, "source": source,
                "timestamp": (datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat()}
    for val, expected in [(tick(100, "live"), False), (tick(0, "seed"), False),
                          (tick(1, "simulated"), True)]:
        monkeypatch.setattr(market_stream, "get_latest_price", lambda _: val)
        assert bool(market_stream.get_fresh_price("TCS")) is expected


@pytest.mark.asyncio
async def test_auth_cookie_and_http_order_validation(ledger, monkeypatch):
    from httpx import AsyncClient, ASGITransport
    from app.main import create_app
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "local-test-password")
    monkeypatch.setattr(settings, "SECRET_KEY", "test-secret-key-with-at-least-32-characters")
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        assert (await client.get("/api/v1/portfolio/summary")).status_code == 401
        assert (await client.post("/api/auth/login", json={"password": "wrong"})).status_code == 401
        assert (await client.post("/api/auth/login", json={"password": "local-test-password"})).status_code == 200
        assert (await client.get("/api/v1/portfolio/summary")).status_code == 200
        result = await client.post("/api/v1/trading/execute", json={"symbol": "RELIANCE", "side": "buy", "quantity": 1})
        assert result.status_code == 200, result.text
        assert (await client.post("/api/v1/trading/execute", json={"symbol": "RELIANCE", "side": "buy", "quantity": 1, "price": 1})).status_code == 422
        assert (await client.post("/api/v1/bots/kill-all", headers={"Origin": "https://untrusted.example"})).status_code == 403
        assert (await client.post("/api/auth/logout")).status_code == 200
        assert (await client.get("/api/v1/portfolio/summary")).status_code == 401


@pytest.mark.asyncio
async def test_selected_bot_strategy_executes_once_and_stop_blocks(ledger, monkeypatch):
    import time
    import uuid
    from app.models.models import Strategy, Bot, BotStatus
    from app.api.v1.endpoints.bots import create_bot, start_bot, stop_bot, BotCreate
    factory, _ = ledger
    dsl = {"version": "1.0", "name": "Price threshold", "timeframe": "1m",
           "indicators": [{"id": "px", "type": "price"}],
           "entry": {"long": {"conditions": [{"left": {"indicator_id": "px"}, "operator": "greater_than",
                                              "right": {"value": 95}}]}},
           "exits": [{"type": "fixed_stop", "value": 2, "unit": "pct"}],
           "sizing": {"method": "fixed_quantity", "value": 2}}
    strategy_id = str(uuid.uuid4())
    async with factory() as db:
        db.add(Strategy(id=strategy_id, name="Test selected strategy", dsl=dsl))
        await db.commit()
        b = await create_bot(BotCreate(name="Test bot", strategy_id=strategy_id, symbol="RELIANCE"), db)
        await start_bot(b["id"], db)
        bot = await db.get(Bot, b["id"])
        # Simulate the next completed bar after start; no external feed in test.
        bot.config = {**bot.config, "started_bucket": 0}
        run_id = bot.config["run_id"]
        await db.commit()
    end = int(time.time()) // 60 * 60 - 60
    data = [{"timestamp": end - 60 * (30 - i), "open": 100, "high": 100, "low": 100,
             "close": 100, "source": "simulated"} for i in range(31)]
    monkeypatch.setattr(market_stream, "get_closed_bars", lambda sym, tf: data)
    await service.execute_pending_signals_async()
    await service.execute_pending_signals_async()
    async with factory() as db:
        orders = (await db.execute(select(Order))).scalars().all()
        assert len(orders) == 1 and orders[0].bot_id == b["id"] and orders[0].quantity == 2
        await stop_bot(b["id"], db)
    with pytest.raises(service.PaperOrderError):
        await service.place_paper_order("RELIANCE", "sell", 2, bot_id=b["id"],
                                        run_id=run_id, bar_time=end + 60)


@pytest.mark.asyncio
async def test_risk_profile_and_close_endpoint(ledger):
    from httpx import AsyncClient, ASGITransport
    from app.main import create_app
    factory, quotes = ledger
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        profile = await client.post("/api/v1/risk/profiles", json={
            "name": "Tight profile", "max_daily_loss": 50, "max_trade_loss": 100,
            "max_open_positions": 2, "max_order_value": 500, "max_margin_pct": 80,
        })
        assert profile.status_code == 201, profile.text
        pid = profile.json()["id"]
        assert (await client.post(f"/api/v1/risk/profiles/{pid}/activate")).status_code == 200
        assert (await client.post("/api/v1/trading/execute", json={"symbol": "RELIANCE", "side": "buy", "quantity": 6})).status_code == 409
        assert (await client.post("/api/v1/trading/execute", json={"symbol": "RELIANCE", "side": "buy", "quantity": 4})).status_code == 200
        pos = (await client.get("/api/v1/positions/")).json()[0]
        quotes["RELIANCE"] = 90
        result = await client.post(f"/api/v1/positions/{pos['id']}/close")
        assert result.status_code == 200, result.text
        a = (await client.get("/api/v1/portfolio/summary")).json()
        assert a["cash"] == 999960 and a["realized_pnl"] == -40
        risk = (await client.get("/api/v1/risk/dashboard")).json()
        assert risk["daily_loss_used_pct"] == 80
