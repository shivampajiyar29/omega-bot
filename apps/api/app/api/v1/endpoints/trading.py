"""Manual market-only paper execution and advisory signals."""
import json
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from app.services.paper_trading import place_paper_order, PaperOrderError

router = APIRouter()


class TradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["buy", "sell"]
    quantity: float = Field(gt=0, allow_inf_nan=False)
    order_type: Literal["market"] = "market"


@router.post("/execute")
async def execute_trade(req: TradeRequest):
    try:
        order = await place_paper_order(req.symbol, req.side, req.quantity)
    except PaperOrderError as exc:
        raise HTTPException(409, str(exc))
    return {"success": True, "order_id": order.id, "symbol": order.symbol,
            "side": order.side.value, "quantity": order.quantity,
            "fill_price": order.avg_fill_price, "status": order.status.value,
            "message": f"Paper {req.side.upper()} {req.quantity} {order.symbol} @ {order.avg_fill_price:.4f}",
            "quote_source": order.tags["quote_source"]}


@router.get("/positions/summary")
async def positions_summary():
    from app.core.database import AsyncSessionLocal
    from app.api.v1.endpoints.portfolio import get_portfolio_summary
    async with AsyncSessionLocal() as db:
        a = await get_portfolio_summary(db)
        return {"positions": a["positions"], "accounts": a["accounts"],
                "total_unrealized": a["unrealized_pnl"], "total_invested": a["positions_value"] - a["unrealized_pnl"],
                "open_count": len(a["positions"]), "currency": "INR"}


@router.get("/signals")
async def get_current_signals():
    from app.services.market_stream import DEFAULT_SYMBOLS, _get_redis, AI_SIGNAL_KEY_FMT
    try:
        r = _get_redis()
        return [json.loads(raw) for sym in DEFAULT_SYMBOLS
                if (raw := r.get(AI_SIGNAL_KEY_FMT.format(symbol=sym)))]
    except Exception:
        return []
