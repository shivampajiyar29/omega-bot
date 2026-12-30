"""Persisted paper bot lifecycle; stopped by default and on restart."""
from __future__ import annotations
from datetime import timezone
import math
import uuid
from typing import Optional, Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.models.models import AppSetting, Bot, BotStatus, Strategy, TradingMode, MarketType, Order, RiskEvent
from app.services.paper_trading import trade_lock, get_mock_connector, killed, now, KILL_KEY, PaperOrderError, paper_positions
from app.services.market_stream import DEFAULT_SYMBOLS, TIMEFRAMES
from app.services.paper_account import currency

router = APIRouter()


class BotCreate(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    strategy_id: str
    connector_id: Optional[str] = None
    symbol: str
    exchange: str = "NSE"
    market_type: str = "equity"
    trading_mode: Literal["paper"] = "paper"
    risk_config: Optional[dict] = None


def validate_strategy(dsl):
    sizing = dsl.get("sizing") or {}
    if sizing.get("method") not in ("fixed_value", "fixed_quantity", "fixed_qty"):
        raise HTTPException(422, "Use fixed_value or fixed_quantity sizing")
    try:
        if not math.isfinite(float(sizing["value"])) or float(sizing["value"]) <= 0:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, "Sizing must be positive")
    if dsl.get("timeframe", "15m") not in TIMEFRAMES:
        raise HTTPException(422, "Unsupported timeframe")
    if not (dsl.get("entry", {}).get("long") or {}).get("conditions"):
        raise HTTPException(422, "A long entry condition is required")
    if dsl.get("allow_short") or dsl.get("entry", {}).get("short"):
        raise HTTPException(422, "Paper bots are long-only")
    if any(i.get("type") not in ("ema", "sma", "rsi", "macd", "bbands", "atr", "price") for i in dsl.get("indicators", [])):
        raise HTTPException(422, "Unsupported indicator; sampled feed does not include volume")
    if not dsl.get("exits") or any(e.get("type") not in ("fixed_stop", "fixed_target", "indicator_signal")
                                  or e.get("unit", "pct") not in ("pct", None) for e in dsl["exits"]):
        raise HTTPException(422, "Use supported percentage stops/targets or indicator exits")


@router.get("", include_in_schema=False)
@router.get("/")
async def list_bots(db: AsyncSession = Depends(get_db)):
    return [_b(b) for b in (await db.execute(select(Bot).order_by(Bot.created_at.desc()))).scalars()]


@router.post("", status_code=201, include_in_schema=False)
@router.post("/", status_code=201)
async def create_bot(data: BotCreate, db: AsyncSession = Depends(get_db)):
    if data.symbol.upper() not in DEFAULT_SYMBOLS:
        raise HTTPException(422, "Unsupported symbol")
    async with trade_lock:
        if not await db.get(Strategy, data.strategy_id):
            raise HTTPException(404, "Strategy not found")
        try:
            conn = await get_mock_connector(db)
        except PaperOrderError as exc:
            raise HTTPException(409, str(exc))
        if data.connector_id and data.connector_id != conn.id:
            raise HTTPException(422, "Only the mock paper connector is supported")
        risk = data.risk_config or {}
        for k in ("max_order_value", "max_daily_loss", "max_open_positions", "max_margin_pct"):
            if k in risk:
                try:
                    if not math.isfinite(float(risk[k])) or float(risk[k]) <= 0:
                        raise ValueError()
                except (ValueError, TypeError):
                    raise HTTPException(422, f"Invalid {k}")
        bot = Bot(id=str(uuid.uuid4()), name=data.name, strategy_id=data.strategy_id,
                  connector_id=conn.id, symbol=data.symbol.upper(), exchange="PAPER",
                  market_type=MarketType.CRYPTO if currency(data.symbol) == "USDT" else MarketType.EQUITY,
                  trading_mode=TradingMode.PAPER, status=BotStatus.STOPPED, risk_config=risk, config={})
        db.add(bot)
        await db.commit()
        await db.refresh(bot)
        return _b(bot)


async def get_one(db, bot_id):
    bot = await db.get(Bot, bot_id)
    if not bot:
        raise HTTPException(404, "Bot not found")
    return bot


@router.get("/{bot_id}")
async def get_bot(bot_id: str, db: AsyncSession = Depends(get_db)):
    return _b(await get_one(db, bot_id))


@router.post("/{bot_id}/start")
async def start_bot(bot_id: str, db: AsyncSession = Depends(get_db)):
    async with trade_lock:
        bot = await get_one(db, bot_id)
        if await killed(db):
            raise HTTPException(409, "Emergency stop active; resume trading first")
        if bot.status == BotStatus.RUNNING:
            return {"status": "started", "bot_id": bot_id}
        try:
            conn = await get_mock_connector(db)
        except PaperOrderError as exc:
            raise HTTPException(409, str(exc))
        if bot.trading_mode != TradingMode.PAPER or bot.connector_id != conn.id or bot.symbol not in DEFAULT_SYMBOLS:
            raise HTTPException(422, "Only supported paper bots can start")
        if (await db.execute(select(Bot).where(Bot.symbol == bot.symbol, Bot.status == BotStatus.RUNNING))).scalars().first():
            raise HTTPException(409, "Another bot is running on this symbol")
        strat = await db.get(Strategy, bot.strategy_id)
        if not strat:
            raise HTTPException(404, "Strategy not found")
        validate_strategy(strat.dsl or {})
        # Each running bot uses an immutable strategy snapshot until explicitly restarted.
        bot.status, bot.started_at = BotStatus.RUNNING, now()
        bot.config = {"timeframe": (strat.dsl or {}).get("timeframe", "15m"), "strategy_snapshot": strat.dsl or {},
                      "run_id": uuid.uuid4().hex, "started_bucket": int(now().replace(tzinfo=timezone.utc).timestamp())}
        await db.commit()
        return {"status": "started", "bot_id": bot_id, "message": "Paper strategy enabled; waiting for completed bars."}


@router.post("/{bot_id}/stop")
async def stop_bot(bot_id: str, db: AsyncSession = Depends(get_db)):
    async with trade_lock:
        bot = await get_one(db, bot_id)
        bot.status, bot.stopped_at = BotStatus.STOPPED, now()
        await db.commit()
        return {"status": "stopped", "bot_id": bot_id}


@router.post("/{bot_id}/pause")
async def pause_bot(bot_id: str, db: AsyncSession = Depends(get_db)):
    async with trade_lock:
        bot = await get_one(db, bot_id)
        bot.status = BotStatus.PAUSED
        await db.commit()
        return {"status": "paused"}


@router.post("/kill-all")
async def kill_all_bots(db: AsyncSession = Depends(get_db)):
    async with trade_lock:
        flag = await db.get(AppSetting, KILL_KEY)
        if flag:
            flag.value = True
        else:
            db.add(AppSetting(key=KILL_KEY, value=True, description="Emergency paper trading stop"))
        rows = (await db.execute(select(Bot).where(Bot.status.in_([BotStatus.RUNNING, BotStatus.PAUSED])))).scalars().all()
        for b in rows:
            b.status, b.stopped_at = BotStatus.STOPPED, now()
        db.add(RiskEvent(event_type="kill_switch", severity="high", message=f"Emergency stop: {len(rows)} bots stopped; buys blocked"))
        await db.commit()
        return {"stopped": len(rows), "kill_switch_active": True}


@router.post("/resume-trading")
async def resume_trading(db: AsyncSession = Depends(get_db)):
    async with trade_lock:
        flag = await db.get(AppSetting, KILL_KEY)
        if flag:
            flag.value = False
        await db.commit()
        return {"kill_switch_active": False, "message": "Trading unlocked; bots remain stopped"}


@router.delete("/{bot_id}")
async def delete_bot(bot_id: str, db: AsyncSession = Depends(get_db)):
    async with trade_lock:
        bot = await get_one(db, bot_id)
        if bot.status == BotStatus.RUNNING:
            raise HTTPException(409, "Stop bot before deleting")
        if (await db.execute(select(Order).where(Order.bot_id == bot_id).limit(1))).scalars().first():
            raise HTTPException(409, "Bot has order history; retain it for audit")
        await db.delete(bot)
        await db.commit()
        return {"deleted": True}


def _b(bot):
    return {"id": bot.id, "name": bot.name, "strategy_id": bot.strategy_id,
            "connector_id": bot.connector_id, "symbol": bot.symbol, "exchange": bot.exchange,
            "market_type": bot.market_type.value, "trading_mode": bot.trading_mode.value,
            "status": bot.status.value, "config": bot.config, "risk_config": bot.risk_config,
            **{k: getattr(bot, k).isoformat() if getattr(bot, k) else None for k in
               ("started_at", "stopped_at", "created_at")}}
