"""Currency-separated, zero-fee paper account arithmetic."""
import math

CAPITAL = {"INR": 1_000_000.0, "USDT": 10_000.0}


def currency(symbol: str) -> str:
    return "USDT" if symbol.upper().endswith("USDT") else "INR"


def accounts_for(positions):
    accounts = {c: {"currency": c, "initial_capital": v, "cash": v,
                    "positions_value": 0.0, "unrealized_pnl": 0.0,
                    "realized_pnl": 0.0, "open_positions": 0}
                for c, v in CAPITAL.items()}
    for p in positions:
        a = accounts[currency(p.symbol)]
        realized = float(p.realized_pnl or 0)
        a["realized_pnl"] += realized
        a["cash"] += realized
        if p.is_open:
            qty = float(p.quantity)
            cost = qty * float(p.avg_price)
            value = qty * float(p.current_price or p.avg_price)
            a["cash"] -= cost
            a["positions_value"] += value
            a["unrealized_pnl"] += value - cost
            a["open_positions"] += 1
    for a in accounts.values():
        a["total_value"] = a["cash"] + a["positions_value"]
        a["total_pnl"] = a["realized_pnl"] + a["unrealized_pnl"]
        a["total_return_pct"] = 100 * a["total_pnl"] / a["initial_capital"]
    return accounts


def validate_order(side, quantity, price):
    if side not in ("buy", "sell"):
        raise ValueError("Side must be buy or sell")
    if not all(math.isfinite(x) and x > 0 for x in (quantity, price, quantity * price)):
        raise ValueError("Quantity, price and order value must be positive and finite")
