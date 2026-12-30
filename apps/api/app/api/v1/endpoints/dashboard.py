"""
Dashboard API — real aggregated data from DB + live prices.
"""
from __future__ import annotations
from datetime import datetime, date
from typing import Any, Dict

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.models import Bot, Order, Position, Alert, BotStatus, PortfolioSnapshot

router = APIRouter()


@router.get("/summary", response_model=Dict[str, Any])
async def get_dashboard_summary(db: AsyncSession = Depends(get_db)):
    from app.models.models import TradingMode
    from app.services.paper_trading import paper_positions, daily_realized, now
    from app.services.paper_account import accounts_for
    accounts = accounts_for(await paper_positions(db))
    a = accounts["INR"]
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    daily = await daily_realized(db, "INR")
    active = (await db.execute(select(func.count(Bot.id)).where(
        Bot.status == BotStatus.RUNNING, Bot.trading_mode == TradingMode.PAPER))).scalar() or 0
    orders = (await db.execute(select(func.count(Order.id)).where(
        Order.placed_at >= today, Order.trading_mode == TradingMode.PAPER))).scalar() or 0
    alerts = (await db.execute(select(func.count(Alert.id)).where(Alert.is_read.is_(False)))).scalar() or 0
    return {**a, "active_bots": active, "orders_today": orders, "unread_alerts": alerts,
            "portfolio_value": a["total_value"], "realized_pnl_today": daily,
            "total_pnl_today": daily + a["unrealized_pnl"], "trading_mode": "paper",
            "accounts": accounts, "timestamp": now().isoformat()}


@router.get("/market-overview")
async def get_market_overview(
    market_scope: str = Query("all", pattern="^(all|indian|crypto|american)$"),
    db: AsyncSession = Depends(get_db),
):
    """Real market data from Redis (populated by market_stream)."""
    from app.services.market_stream import get_fresh_price, DEFAULT_SYMBOLS, CRYPTO_SYMBOLS

    out = []
    scopes = set()
    if market_scope in ("all", "crypto"):
        scopes.add("crypto")
    if market_scope in ("all", "indian"):
        scopes.add("indian")

    for sym in DEFAULT_SYMBOLS:
        is_crypto = sym in CRYPTO_SYMBOLS
        if is_crypto and "crypto" not in scopes:
            continue
        if not is_crypto and "indian" not in scopes:
            continue

        tick = get_fresh_price(sym)
        if tick:
            out.append({
                "sym":      sym,
                "price":    tick["price"],
                "exchange": tick.get("exchange", "MOCK"),
                "market":   "crypto" if is_crypto else "indian",
                "source":   tick.get("source", "unknown"),
                "symbol": sym,
            })

    # Add Binance 24h change if possible
    try:
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as s:
            async with s.get("https://api.binance.com/api/v3/ticker/24hr") as r:
                if r.status < 400:
                    ticker_data = await r.json()
                    by_sym = {d["symbol"]: d for d in ticker_data}
                    for item in out:
                        d = by_sym.get(item["sym"])
                        if d and item["source"] == "live":
                            item["chg"]  = float(d.get("priceChange", 0))
                            item["pct"]  = float(d.get("priceChangePercent", 0))
    except Exception:
        pass

    return out
