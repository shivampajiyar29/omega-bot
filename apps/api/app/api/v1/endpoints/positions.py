"""
Positions API — open and closed position tracking.
"""
from typing import List
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.models.models import Position

router = APIRouter()


@router.get("", response_model=List[dict], include_in_schema=False)
@router.get("/", response_model=List[dict])
async def list_positions(
    open_only: bool = True,
    db: AsyncSession = Depends(get_db),
):
    q = select(Position).order_by(Position.opened_at.desc())
    if open_only:
        q = q.where(Position.is_open)
    result = await db.execute(q)
    return [_p(p) for p in result.scalars().all()]


@router.get("/{position_id}", response_model=dict)
async def get_position(position_id: str, db: AsyncSession = Depends(get_db)):
    p = await db.get(Position, position_id)
    if not p:
        raise HTTPException(status_code=404, detail="Position not found")
    return _p(p)


@router.post("/{position_id}/close", response_model=dict)
async def close_position(position_id: str, db: AsyncSession = Depends(get_db)):
    from app.models.models import TradingMode
    from app.services.paper_trading import place_paper_order, PaperOrderError
    p = await db.get(Position, position_id)
    if not p:
        raise HTTPException(404, "Position not found")
    if not p.is_open or p.trading_mode != TradingMode.PAPER:
        raise HTTPException(409, "Only open paper positions can be closed")
    symbol, qty = p.symbol, p.quantity
    await db.rollback()
    try:
        order = await place_paper_order(symbol, "sell", qty, position_id=position_id)
    except PaperOrderError as exc:
        raise HTTPException(409, str(exc))
    return {"closed": True, "position_id": position_id, "order_id": order.id}


@router.get("/summary/pnl", response_model=dict)
async def get_pnl_summary(db: AsyncSession = Depends(get_db)):
    from app.services.paper_account import accounts_for
    from app.services.paper_trading import paper_positions
    accounts = accounts_for(await paper_positions(db))
    return {**accounts["INR"], "open_count": accounts["INR"]["open_positions"], "accounts": accounts}


def _p(p: Position) -> dict:
    return {
        "id":            p.id,
        "symbol":        p.symbol,
        "exchange":      p.exchange,
        "market_type":   p.market_type,
        "side":          p.side,
        "quantity":      p.quantity,
        "avg_price":     p.avg_price,
        "current_price": p.current_price,
        "unrealized_pnl":p.unrealized_pnl,
        "realized_pnl":  p.realized_pnl,
        "is_open":       p.is_open,
        "trading_mode":  p.trading_mode,
        "connector_id":  p.connector_id,
        "opened_at":     p.opened_at.isoformat() if p.opened_at else None,
        "closed_at":     p.closed_at.isoformat() if p.closed_at else None,
        "updated_at":    p.updated_at.isoformat() if p.updated_at else None,
    }
