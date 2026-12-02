"""Session trend rider for the make.fun tokenized-stock race (bars-replay/v1).

Strategy, in one paragraph: hold an equal-weight basket of the four xStocks
through the US trading day, sized in two tranches (smaller overnight, full
from the US open), and protect every position with a trailing stop and a
slow-momentum exit so a falling day ends in cash instead of riding the
drawdown. Positions are trimmed to a small residual after the US close
(21:00 UTC): the thin after-hours DEX tape that follows offers variance
without a market behind it, while a stopped residual still catches an
evening continuation. Rebalancing back to target weights every 20 bars
keeps the basket equal and the book active.

Everything is a deterministic function of the bars received: no clock, no
network, no files, no randomness. Time of day comes from each batch's own
bar timestamp.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- schedule (minutes of the UTC day, from each batch's bar time) ---
ENTRY_START = 480        # 08:00 UTC: first entries (pre-market)
MID_FROM = 660           # 11:00 UTC: step up as pre-market liquidity builds
FULL_FROM = 870          # 14:30 UTC: US open, full size from here
EXIT_AT = 1260           # 21:00 UTC: US close, trim to the residual
TRANCHE1_FRAC = 0.5      # size fraction in the early pre-market
TRANCHE2_FRAC = 0.8      # size fraction in the late pre-market
AH_KEEP = 0.35           # fraction of a full position kept after the close

# --- portfolio ---
MAX_TOTAL = 0.96         # target gross exposure across the basket
REBALANCE = 20           # bars between target-weight rebalances
BAND_FRAC = 0.0025       # no-trade band, as a fraction of equity

# --- signals and protection ---
MOM_H = 300              # momentum horizon in bars (5 hours)
MOM_FLOOR_BPS = -200     # below this trailing momentum an asset is not held
MOM_EXIT_BPS = 90        # exit when trailing momentum falls under -90 bps
REENTER_BPS = 20         # after an exit, re-enter only above +20 bps momentum
STOP_BPS = 300           # trailing stop from the position's peak close
COOLDOWN = 45            # bars an exited asset stays out

MIN_NOTIONAL = 1_000_000  # quote units (1 USDC); the harness floor

# Per-symbol state, built as batches arrive.
HIST = {}      # symbol -> list of closes (ints, price units)
PEAK = {}      # symbol -> peak close since the position opened
EXITED = {}    # symbol -> True once a protective exit has fired
COOL = {}      # symbol -> bars of cooldown remaining
FILLS = [0]    # filled orders so far (for the activity floor below)
SYMBOLS = []   # universe, fixed at hello


def on_hello(state):
    SYMBOLS.extend(sorted(state.symbols.keys()))
    for s in SYMBOLS:
        HIST[s] = []
        EXITED[s] = False
        COOL[s] = 0


def minute_utc(t_ms):
    return (t_ms // 60000) % 1440


def momentum_bps(sym):
    h = HIST[sym]
    if len(h) <= MOM_H or h[-MOM_H - 1] <= 0:
        return 0.0
    return math.log(h[-1] / h[-MOM_H - 1]) * 10000.0


def held_qty(state, sym):
    pos = state.positions.get(sym)
    return pos.qty if pos is not None else 0


def sell_all(state, sym, max_slip):
    return {"side": "sell", "symbol": sym, "qty": held_qty(state, sym),
            "max_slippage_bps": max_slip}


def sell_value(state, sym, sell_val, max_slip):
    """Sell roughly sell_val quote units of sym; returns an order or None."""
    qty = held_qty(state, sym)
    cur = state.value(sym, qty)
    if qty <= 0 or cur <= 0 or sell_val <= 0:
        return None
    if sell_val >= cur * 0.999:
        return sell_all(state, sym, max_slip)
    part = int(qty * sell_val / cur)
    if part <= 0 or state.value(sym, part) < MIN_NOTIONAL:
        return None
    return {"side": "sell", "symbol": sym, "qty": part, "max_slippage_bps": max_slip}


def on_batch(state, batch):
    mu = minute_utc(batch["t"])
    # Book-keeping: history, peaks, cooldowns, fill count.
    for fill in batch.get("fills", []):
        if fill.get("status") == "filled" and not str(fill.get("client_id", "")).startswith("_"):
            FILLS[0] += 1
    for s in SYMBOLS:
        close = state.close(s)
        if close is not None:
            HIST[s].append(close)
        if held_qty(state, s) > 0 and close is not None:
            PEAK[s] = max(PEAK.get(s, close), close)
        else:
            PEAK.pop(s, None)
        if COOL[s] > 0:
            COOL[s] -= 1
    if state.warming_up:
        return []

    orders = []
    # Protective exits, checked on every bar.
    for s in SYMBOLS:
        if held_qty(state, s) <= 0:
            continue
        close = state.close(s)
        slip = None
        if mu >= EXIT_AT and AH_KEEP <= 0:
            slip = 10000
        elif s in PEAK and close is not None and close * 10000 < PEAK[s] * (10000 - STOP_BPS):
            slip = 800
        elif momentum_bps(s) < -MOM_EXIT_BPS:
            slip = 800
        if slip is not None:
            orders.append(sell_all(state, s, slip))
            EXITED[s] = True
            COOL[s] = COOLDOWN
    if orders:
        return orders[:16]

    # After the US close: trim to the residual, then only stops act.
    if mu >= EXIT_AT:
        if state.seq % 30 == 0:
            eq = state.equity
            for s in SYMBOLS:
                cur = state.value(s, held_qty(state, s))
                tgt = int(AH_KEEP * (MAX_TOTAL / len(SYMBOLS)) * eq)
                if cur - tgt > 0.003 * eq:
                    order = sell_value(state, s, cur - tgt, 600)
                    if order is not None:
                        orders.append(order)
        return orders[:16]

    if mu < ENTRY_START or state.seq % REBALANCE != 0:
        return []

    eq = state.equity
    if eq <= 0:
        return []
    size = TRANCHE1_FRAC if mu < MID_FROM else (TRANCHE2_FRAC if mu < FULL_FROM else 1.0)
    moms = {s: momentum_bps(s) for s in SYMBOLS}
    on = []
    for s in SYMBOLS:
        if moms[s] < MOM_FLOOR_BPS:
            continue
        if COOL[s] > 0:
            continue
        if EXITED[s] and held_qty(state, s) == 0 and moms[s] < REENTER_BPS:
            continue
        on.append(s)
    targets = {s: 0 for s in SYMBOLS}
    if on:
        w = min(MAX_TOTAL * size / len(on), 0.5)
        for s in on:
            targets[s] = int(w * eq)

    # Activity floor: the race bar asks for at least 20 trades. Late in the
    # session, if fills are behind pace, tighten the band so genuine drift
    # corrections happen sooner; from 19:00 UTC, open a small starter in
    # the strongest held-or-target asset if still short.
    band = BAND_FRAC * eq
    if mu >= 1020 and FILLS[0] < 18:
        band = min(band, 0.0012 * eq)
    if mu >= 1140 and FILLS[0] < 22:
        band = min(band, 0.0008 * eq)

    for s in SYMBOLS:
        cur = state.value(s, held_qty(state, s))
        if cur - targets[s] > band and cur > 0:
            order = sell_value(state, s, cur - targets[s], 400)
            if order is not None:
                orders.append(order)
    cash_left = state.cash
    for s in SYMBOLS:
        cur = state.value(s, held_qty(state, s))
        gap = targets[s] - cur
        if gap > band:
            amt = min(gap, cash_left, state.weight_room(s))
            if amt >= MIN_NOTIONAL:
                orders.append({"side": "buy", "symbol": s,
                               "notional_quote_units": amt, "max_slippage_bps": 300})
                cash_left -= amt
    if mu >= 1140 and FILLS[0] + len(orders) < 22 and on:
        best = max(on, key=lambda s: moms[s])
        amt = min(10_000_000, cash_left, state.weight_room(best))
        if amt >= MIN_NOTIONAL:
            orders.append({"side": "buy", "symbol": best,
                           "notional_quote_units": amt, "max_slippage_bps": 300})
    return orders[:16]


makefun_bars.run(on_batch, on_hello=on_hello)
