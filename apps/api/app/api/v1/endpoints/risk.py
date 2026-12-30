"""
Risk Management API — configure and monitor risk controls.
"""
from datetime import datetime, date
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from pydantic import BaseModel, Field
import uuid

from app.core.database import get_db
from app.models.models import RiskProfile, RiskEvent, Order, OrderStatus, Position

router = APIRouter()


class RiskProfileCreate(BaseModel):
    name: str
    max_daily_loss: float = Field(gt=0, allow_inf_nan=False)
    max_trade_loss: float = Field(gt=0, allow_inf_nan=False)
    max_open_positions: int = Field(gt=0, le=100)
    max_order_value: float = Field(gt=0, allow_inf_nan=False)
    max_margin_pct: float = Field(default=80.0, gt=0, le=100, allow_inf_nan=False)
    allowed_hours_start: Optional[str] = "09:15"
    allowed_hours_end: Optional[str] = "15:30"
    symbol_blacklist: List[str] = []
    symbol_whitelist: List[str] = []


@router.get("/profile", response_model=dict)
async def get_active_risk_profile(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(RiskProfile).where(RiskProfile.is_active).limit(1)
    )
    profile = result.scalar_one_or_none()
    if not profile:
        # Return defaults
        return {
            "name": "Default",
            "max_daily_loss": 5000.0,
            "max_trade_loss": 1000.0,
            "max_open_positions": 10,
            "max_order_value": 50000.0,
            "max_margin_pct": 80.0,
            "allowed_hours_start": "09:15",
            "allowed_hours_end": "15:30",
            "symbol_blacklist": [],
            "symbol_whitelist": [],
            "is_active": True,
        }
    return _rp(profile)


@router.get("/profiles", response_model=List[dict])
async def list_risk_profiles(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(RiskProfile).order_by(RiskProfile.created_at.desc()))
    return [_rp(p) for p in result.scalars().all()]


@router.post("/profiles", response_model=dict, status_code=201)
async def create_risk_profile(data: RiskProfileCreate, db: AsyncSession = Depends(get_db)):
    profile = RiskProfile(
        id=str(uuid.uuid4()),
        **data.model_dump(),
        is_active=False,
    )
    db.add(profile)
    await db.commit()
    await db.refresh(profile)
    return _rp(profile)


@router.post("/profiles/{profile_id}/activate")
async def activate_profile(profile_id: str, db: AsyncSession = Depends(get_db)):
    """Set a profile as the active risk profile."""
    from app.services.paper_trading import trade_lock
    async with trade_lock:
        if not await db.get(RiskProfile, profile_id):
            raise HTTPException(404, "Risk profile not found")
        result = await db.execute(select(RiskProfile))
        for p in result.scalars().all():
            p.is_active = p.id == profile_id
        await db.commit()
        return {"activated": True}


@router.get("/dashboard", response_model=dict)
async def get_risk_dashboard(db: AsyncSession = Depends(get_db)):
    from app.services.paper_trading import paper_positions, daily_realized, limits, killed, now
    from app.services.paper_account import accounts_for, currency
    from app.models.models import TradingMode
    accounts = accounts_for(await paper_positions(db))
    a = accounts["INR"]
    cap = await limits(db, "INR")
    pnl = await daily_realized(db, "INR") + a["unrealized_pnl"]
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    orders = (await db.execute(select(Order).where(Order.placed_at >= today,
              Order.trading_mode == TradingMode.PAPER, Order.status == OrderStatus.FILLED))).scalars().all()
    return {"daily_pnl": pnl, "daily_loss_limit": cap["max_daily_loss"],
            "daily_loss_used_pct": min(100, max(0, -pnl) / cap["max_daily_loss"] * 100),
            "open_positions": a["open_positions"], "max_positions": cap["max_open_positions"],
            "positions_used_pct": a["open_positions"] / cap["max_open_positions"] * 100,
            "margin_used_pct": a["positions_value"] / a["total_value"] * 100 if a["total_value"] > 0 else 100,
            "max_margin_pct": cap["max_margin_pct"], "orders_today": sum(currency(o.symbol) == "INR" for o in orders),
            "kill_switch_active": await killed(db), "within_trading_hours": True,
            "profile_name": (await get_active_risk_profile(db))["name"], "currency": "INR",
            "accounts": accounts}


@router.get("/events", response_model=List[dict])
async def get_risk_events(limit: int = 20, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(RiskEvent).order_by(RiskEvent.occurred_at.desc()).limit(limit)
    )
    return [
        {
            "id": e.id,
            "type": e.event_type,
            "severity": e.severity,
            "message": e.message,
            "occurred_at": e.occurred_at.isoformat(),
        }
        for e in result.scalars().all()
    ]


def _rp(p: RiskProfile) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "max_daily_loss": p.max_daily_loss,
        "max_trade_loss": p.max_trade_loss,
        "max_open_positions": p.max_open_positions,
        "max_order_value": p.max_order_value,
        "max_margin_pct": p.max_margin_pct,
        "allowed_hours_start": p.allowed_hours_start,
        "allowed_hours_end": p.allowed_hours_end,
        "symbol_blacklist": p.symbol_blacklist or [],
        "symbol_whitelist": p.symbol_whitelist or [],
        "is_active": p.is_active,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }
