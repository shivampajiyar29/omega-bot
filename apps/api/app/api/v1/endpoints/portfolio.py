"""Actual paper account balances. INR and USDT never get added together."""
from datetime import timedelta
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from app.core.database import get_db
from app.models.models import PortfolioSnapshot, TradingMode
from app.services.paper_account import accounts_for, currency
from app.services.paper_trading import paper_positions, now

router = APIRouter()


@router.get("/summary")
async def get_portfolio_summary(db: AsyncSession = Depends(get_db)):
    rows = await paper_positions(db)
    accounts = accounts_for(rows)
    positions = []
    for p in rows:
        if not p.is_open:
            continue
        cost = p.quantity * p.avg_price
        mark = p.current_price or p.avg_price
        pnl = (mark - p.avg_price) * p.quantity
        positions.append({"symbol": p.symbol, "side": p.side.value, "quantity": p.quantity,
                          "avg_price": p.avg_price, "current_price": mark, "unrealized_pnl": pnl,
                          "realized_pnl": p.realized_pnl, "pnl_pct": pnl / cost * 100 if cost else 0,
                          "is_open": True, "currency": currency(p.symbol)})
    return {**accounts["INR"], "positions": positions, "accounts": accounts}


async def snapshots(db, since=None):
    q = select(PortfolioSnapshot).where(PortfolioSnapshot.trading_mode == TradingMode.PAPER)
    if since:
        q = q.where(PortfolioSnapshot.date >= since)
    rows = (await db.execute(q.order_by(PortfolioSnapshot.date))).scalars().all()
    return [s for s in rows if (s.snapshot_data or {}).get("account_version") == 2]


@router.get("/equity-curve")
async def get_equity_curve(period: str = "1m", db: AsyncSession = Depends(get_db)):
    days = {"1d": 1, "1w": 7, "1m": 30, "3m": 90, "1y": 365}.get(period, 30)
    rows = await snapshots(db, now() - timedelta(days=days))
    return [{"date": s.date.isoformat(), "value": s.total_value, "pnl": s.total_pnl} for s in rows]


@router.get("/allocation")
async def get_allocation(db: AsyncSession = Depends(get_db)):
    a = await get_portfolio_summary(db)
    items = []
    for p in a["positions"]:
        if p["currency"] != "INR":
            continue
        value = p["quantity"] * p["current_price"]
        items.append({"symbol": p["symbol"], "value": value, "quantity": p["quantity"],
                      "pct": value / a["positions_value"] * 100 if a["positions_value"] else 0})
    return {"currency": "INR", "positions_value": a["positions_value"], "allocation": items}


@router.get("/snapshots")
async def get_snapshots(limit: int = 30, db: AsyncSession = Depends(get_db)):
    rows = (await snapshots(db))[-max(1, min(limit, 365)):]
    return [{"id": s.id, "date": s.date.isoformat(), "total_value": s.total_value, "cash": s.cash,
             "positions_value": s.positions_value, "daily_pnl": s.daily_pnl, "total_pnl": s.total_pnl}
            for s in reversed(rows)]
