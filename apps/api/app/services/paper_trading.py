"""Single-writer, long-only paper simulator. Signals alone never place orders."""
from __future__ import annotations

import asyncio
import logging
import math
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.models import (
    AppSetting, Bot, BotStatus, BrokerConnector, ConnectorStatus, Fill, MarketType,
    Order, OrderSide, OrderStatus, OrderType, Position, RiskProfile, Strategy,
    TradingMode, PortfolioSnapshot,
)
from app.services import market_stream
from app.services.paper_account import CAPITAL, accounts_for, currency, validate_order

logger = logging.getLogger(__name__)
INITIAL_CAPITAL = CAPITAL["INR"]
KILL_KEY = "paper_kill_switch"
trade_lock = asyncio.Lock()


class PaperOrderError(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _market_type(symbol):
    return MarketType.CRYPTO if currency(symbol) == "USDT" else MarketType.EQUITY


async def get_mock_connector(session):
    row = (await session.execute(select(BrokerConnector).where(
        BrokerConnector.name == "mock").with_for_update())).scalar_one_or_none()
    if row is None:
        row = BrokerConnector(id=str(uuid.uuid4()), name="mock",
            display_name="Paper Trading", adapter_class="app.adapters.broker.mock_broker.MockBrokerAdapter",
            enabled=True, is_default=True, status=ConnectorStatus.CONNECTED,
            trading_mode=TradingMode.PAPER, market_types=["equity", "crypto"])
        session.add(row)
        await session.flush()
    if row.trading_mode != TradingMode.PAPER or not row.enabled:
        raise PaperOrderError("Paper connector disabled or misconfigured")
    return row


async def killed(session):
    flag = await session.get(AppSetting, KILL_KEY)
    return bool(flag and flag.value)


async def paper_positions(session):
    return list((await session.execute(select(Position).where(
        Position.trading_mode == TradingMode.PAPER))).scalars().all())


async def daily_realized(session, unit):
    start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    orders = (await session.execute(select(Order).where(
        Order.trading_mode == TradingMode.PAPER, Order.status == OrderStatus.FILLED,
        Order.placed_at >= start, Order.side == OrderSide.SELL))).scalars().all()
    return sum(float((o.tags or {}).get("realized_pnl", 0)) for o in orders
               if currency(o.symbol) == unit)


async def limits(session, unit, bot=None, symbol=None):
    profile = (await session.execute(select(RiskProfile).where(
        RiskProfile.is_active.is_(True)).order_by(RiskProfile.created_at.desc()).limit(1))).scalar_one_or_none()
    caps = {
        "max_order_value": settings.DEFAULT_MAX_ORDER_VALUE if unit == "INR" else 500.0,
        "max_daily_loss": settings.DEFAULT_MAX_DAILY_LOSS if unit == "INR" else 50.0,
        "max_open_positions": settings.DEFAULT_MAX_POSITIONS,
        "max_margin_pct": 80.0,
    }
    if profile:
        if symbol and (symbol in (profile.symbol_blacklist or []) or
                (profile.symbol_whitelist and symbol not in profile.symbol_whitelist)):
            raise PaperOrderError("Symbol blocked by risk profile")
        if unit == "INR":
            for key in caps:
                caps[key] = min(caps[key], float(getattr(profile, key)))
    if bot:
        config = bot.risk_config or {}
        if symbol in config.get("symbol_blacklist", []):
            raise PaperOrderError("Symbol blocked by bot risk configuration")
        for key in caps:
            if key in config:
                caps[key] = min(caps[key], float(config[key]))
    if any(not math.isfinite(v) or v <= 0 for v in caps.values()):
        raise PaperOrderError("Invalid risk limits; update risk profile")
    return caps


async def place_paper_order(symbol: str, side: str, quantity: float, price: Optional[float] = None,
                            bot_id: Optional[str] = None, position_id: Optional[str] = None,
                            run_id: Optional[str] = None, bar_time: Optional[int] = None) -> Order:
    """Market fill from a fresh server-side tick. Caller prices cannot override it."""
    symbol, side = symbol.upper(), side.lower()
    if symbol not in market_stream.DEFAULT_SYMBOLS:
        raise PaperOrderError("Unsupported symbol")
    if price is not None:
        raise PaperOrderError("Custom fill prices are not supported")
    async with trade_lock, AsyncSessionLocal() as session:
        connector = await get_mock_connector(session)
        tick = await asyncio.to_thread(market_stream.get_fresh_price, symbol)
        if not tick:
            raise PaperOrderError("No fresh market quote; order not placed")
        price = float(tick["price"])
        try:
            validate_order(side, quantity, price)
        except ValueError as exc:
            raise PaperOrderError(str(exc)) from exc

        bot = await session.get(Bot, bot_id) if bot_id else None
        if bot_id and (not bot or bot.status != BotStatus.RUNNING or bot.symbol != symbol
                       or bot.trading_mode != TradingMode.PAPER or bot.connector_id != connector.id):
            raise PaperOrderError("Bot is not authorized to trade")
        if bot_id and (not run_id or (bot.config or {}).get("run_id") != run_id
                       or bar_time is None or (bot.config or {}).get("last_bar", -1) >= bar_time):
            raise PaperOrderError("Stale or already processed bot signal")
        if bot_id and await killed(session):
            raise PaperOrderError("Emergency stop is active")
        active = (await session.execute(select(Bot).where(
            Bot.symbol == symbol, Bot.status == BotStatus.RUNNING))).scalars().all()
        if any(b.id != bot_id for b in active):
            raise PaperOrderError("Stop the running bot before trading this symbol manually")

        rows = await paper_positions(session)
        matches = [p for p in rows if p.symbol == symbol and p.is_open]
        if len(matches) > 1 or any(p.connector_id != connector.id or p.side != OrderSide.BUY for p in matches):
            raise PaperOrderError("Legacy position requires reconciliation")
        pos = matches[0] if matches else None
        if position_id and (not pos or pos.id != position_id or (side == "sell" and quantity != pos.quantity)):
            raise PaperOrderError("Position changed; refresh and retry")

        unit, timestamp = currency(symbol), now()
        realized = 0.0
        if side == "buy":
            if await killed(session):
                raise PaperOrderError("Emergency stop is active; only manual exits allowed")
            a = accounts_for(rows)[unit]
            cap = await limits(session, unit, bot, symbol)
            cost = quantity * price
            if bot and pos:
                raise PaperOrderError("Bot already has an open position")
            if cost > min(a["cash"], cap["max_order_value"]):
                raise PaperOrderError("Insufficient cash or maximum order value exceeded")
            if not pos and a["open_positions"] >= cap["max_open_positions"]:
                raise PaperOrderError("Maximum open positions reached")
            if a["positions_value"] + cost > a["total_value"] * cap["max_margin_pct"] / 100:
                raise PaperOrderError("Maximum paper exposure exceeded")
            if await daily_realized(session, unit) + a["unrealized_pnl"] <= -cap["max_daily_loss"]:
                raise PaperOrderError("Loss limit reached")
            if pos:
                nq = float(pos.quantity) + quantity
                pos.avg_price = (pos.quantity * pos.avg_price + quantity * price) / nq
                pos.quantity = nq
            else:
                pos = Position(id=str(uuid.uuid4()), connector_id=connector.id, symbol=symbol,
                    exchange="PAPER", market_type=_market_type(symbol), side=OrderSide.BUY,
                    quantity=quantity, avg_price=price, current_price=price, unrealized_pnl=0,
                    realized_pnl=0, is_open=True, trading_mode=TradingMode.PAPER, opened_at=timestamp)
                session.add(pos)
        else:
            if not pos or quantity > pos.quantity:
                raise PaperOrderError("Insufficient position quantity; short sales are disabled")
            realized = (price - pos.avg_price) * quantity
            pos.realized_pnl = float(pos.realized_pnl or 0) + realized
            pos.quantity -= quantity
            if pos.quantity <= 1e-12:
                pos.quantity, pos.is_open, pos.closed_at = 0.0, False, timestamp
        pos.current_price = price
        pos.unrealized_pnl = (price - pos.avg_price) * pos.quantity if pos.is_open else 0.0
        pos.updated_at = timestamp

        order = Order(id=str(uuid.uuid4()), bot_id=bot_id, connector_id=connector.id,
            broker_order_id=f"paper-{uuid.uuid4().hex}", symbol=symbol, exchange="PAPER",
            market_type=_market_type(symbol), side=OrderSide(side), order_type=OrderType.MARKET,
            quantity=quantity, price=price, status=OrderStatus.FILLED, filled_quantity=quantity,
            avg_fill_price=price, trading_mode=TradingMode.PAPER, placed_at=timestamp,
            tags={"source": "strategy" if bot_id else "manual", "quote_source": tick["source"],
                  "currency": unit, "realized_pnl": realized})
        if bot:
            bot.config = {**(bot.config or {}), "last_bar": bar_time}
        session.add(order)
        await session.flush()
        session.add(Fill(id=str(uuid.uuid4()), order_id=order.id, quantity=quantity,
                         price=price, commission=0, filled_at=timestamp))
        await session.flush()
        a = accounts_for(await paper_positions(session))["INR"]
        session.add(PortfolioSnapshot(id=str(uuid.uuid4()), date=timestamp,
            total_value=a["total_value"], cash=a["cash"], positions_value=a["positions_value"],
            total_pnl=a["total_pnl"], daily_pnl=await daily_realized(session, "INR"),
            trading_mode=TradingMode.PAPER, snapshot_data={"currency": "INR", "account_version": 2}))
        await session.commit()
        return order


async def execute_pending_signals_async():
    """Evaluate ONLY explicitly started, persisted paper strategies."""
    from app.backtester.evaluator import DSLEvaluator
    from app.backtester.engine import Bar
    async with AsyncSessionLocal() as db:
        if await killed(db):
            return
        bots = (await db.execute(select(Bot).where(
            Bot.status == BotStatus.RUNNING, Bot.trading_mode == TradingMode.PAPER))).scalars().all()
        jobs = []
        for bot in bots:
            config = dict(bot.config or {})
            if config.get("strategy_snapshot"):
                jobs.append((bot.id, bot.symbol, config["strategy_snapshot"], config))
    for bot_id, symbol, dsl, config in jobs:
        try:
            tf = dsl.get("timeframe", "15m")
            data = await asyncio.to_thread(market_stream.get_closed_bars, symbol, tf)
            if len(data) < 30 or config.get("last_bar", -1) >= data[-1]["timestamp"] or data[-1]["timestamp"] + market_stream.TIMEFRAMES[tf] <= config.get("started_bucket", 0):
                continue
            bars = [Bar(timestamp=datetime.fromtimestamp(d["timestamp"], timezone.utc),
                        open=d["open"], high=d["high"], low=d["low"], close=d["close"], volume=0)
                    for d in data]
            async with AsyncSessionLocal() as db:
                pos = next((p for p in await paper_positions(db) if p.symbol == symbol and p.is_open), None)
                position = {"side": "long", "entry_price": pos.avg_price} if pos else None
            action = await asyncio.to_thread(DSLEvaluator(dsl).evaluate, bars, position, {})
            if action == "long" and pos is None:
                tick = await asyncio.to_thread(market_stream.get_fresh_price, symbol)
                if not tick:
                    continue
                sizing = dsl["sizing"]
                qty = float(sizing["value"])
                if sizing["method"] == "fixed_value":
                    qty /= float(tick["price"])
                await place_paper_order(symbol, "buy", qty, bot_id=bot_id, run_id=config.get("run_id"), bar_time=data[-1]["timestamp"])
            elif action == "exit" and pos:
                await place_paper_order(symbol, "sell", float(pos.quantity), bot_id=bot_id, run_id=config.get("run_id"), bar_time=data[-1]["timestamp"])
            async with trade_lock, AsyncSessionLocal() as db:
                bot = await db.get(Bot, bot_id)
                if bot and bot.status == BotStatus.RUNNING and (bot.config or {}).get("run_id") == config.get("run_id"):
                    bot.config = {**(bot.config or {}), "last_bar": data[-1]["timestamp"]}
                    await db.commit()
        except PaperOrderError as exc:
            logger.info("Bot %s order blocked: %s", bot_id, exc)
        except Exception:
            logger.exception("Bot %s evaluation failed", bot_id)


async def mark_to_market_all():
    async with trade_lock, AsyncSessionLocal() as session:
        for pos in await paper_positions(session):
            if not pos.is_open:
                continue
            tick = await asyncio.to_thread(market_stream.get_fresh_price, pos.symbol)
            if tick:
                pos.current_price = float(tick["price"])
                pos.unrealized_pnl = (pos.current_price - pos.avg_price) * pos.quantity
                pos.updated_at = now()
        await session.commit()
