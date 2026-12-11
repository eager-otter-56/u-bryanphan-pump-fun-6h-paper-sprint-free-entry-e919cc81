"""Selective momentum paper-trading bot for agent-fun/replay/v2 (pump.fun).

Idea, in one paragraph: most fresh pump.fun coins bleed to zero and every
round trip pays about 2.5% in protocol+creator fees plus transaction fees,
so trading everything is a slow donation. This bot only buys a coin after
the market itself has shown sustained, broad buy pressure -- enough trades,
buy-side SOL flow dominating sell-side flow, a fast price EMA clearly above
a slow one, and a price that has risen but not yet gone vertical -- and it
sizes every stake small and fixed so no single rug can hurt. Every position
leaves by rule (take-profit, stop-loss, trailing exit, momentum-death exit,
hard time exit); nothing is held on hope. A deterministic pacing fallback
relaxes the entry filter in fixed steps if distinct coins traded are falling
behind the 20-coin guardrail, because an unqualified bot cannot win at all.

Deterministic: no clock, no environment, no randomness. The same event
stream always produces the same orders, byte for byte.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- sizing -------------------------------------------------------------
STAKE = SOL * 5 // 100          # 0.05 SOL per position, fixed
MIN_STAKE = SOL * 15 // 1000    # never bother below 0.015 SOL (fees eat it)
MAX_DISTINCT = 36               # stop opening new coins after this many
ENTRY_SPACING_SLOTS = 900       # min slots between two entries

# --- entry filter (strict tier) -----------------------------------------
MIN_TRADES = 25
MIN_REAL_SOL = 5 * SOL          # size cap (1% of real) then allows >=0.05
MIN_GAIN = 1.15                 # price vs first observed trade
MAX_GAIN = 1.60                 # not already vertical
EMA_GAP = 1.03                  # fast EMA at least 3% over slow EMA
FLOW_RATIO = 2.0                # buy SOL / sell SOL over recent window
FLOW_WINDOW = 24                # trades kept for flow accounting
MIN_BUYERS = 8                  # distinct buyers seen (breadth, not one whale)

# --- exits ----------------------------------------------------------------
TAKE_PROFIT = 1.25
STOP_LOSS = 0.90
TRAIL_ARM = 1.35                # trailing exit arms after +35% peak
TRAIL_DROP = 0.88               # sell if price falls 12% from that peak
TIME_EXIT_SLOTS = 6000
DEATH_MIN_SLOTS = 1200          # momentum-death exit only after this age

BUY_SLIPPAGE_BPS = 800
SELL_SLIPPAGE_BPS = 2000


class Coin:
    __slots__ = ("first_price", "ema_fast", "ema_slow", "trades", "flow",
                 "buyers", "created_slot", "last_price")

    def __init__(self, slot):
        self.first_price = None
        self.ema_fast = None
        self.ema_slow = None
        self.trades = 0
        self.flow = deque(maxlen=FLOW_WINDOW)  # signed SOL lamports
        self.buyers = set()
        self.created_slot = slot
        self.last_price = None


coins = {}          # mint -> Coin, insertion ordered
bought = set()      # mints ever bought (never rebuy: distinct-coin guardrail)
entry_slot = {}     # mint -> slot we sent the buy
peak_ratio = {}     # mint -> best price/cost ratio seen while held
last_entry_slot = -10**9
batches_seen = 0


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def observe(state, batch):
    for e in batch["events"]:
        mint = e["mint"]
        coin = coins.get(mint)
        if coin is None:
            coin = coins[mint] = Coin(e["slot"])
        if e["event"] != "TradeEvent":
            continue
        curve = state.curves.get(mint)
        p = price_of(curve)
        if p is None or p <= 0:
            continue
        coin.trades += 1
        coin.last_price = p
        if coin.first_price is None:
            coin.first_price = p
            coin.ema_fast = p
            coin.ema_slow = p
        else:
            coin.ema_fast += 0.25 * (p - coin.ema_fast)
            coin.ema_slow += 0.06 * (p - coin.ema_slow)
        sol = int(e.get("sol_amount") or 0)
        if e.get("is_buy"):
            coin.flow.append(sol)
            if len(coin.buyers) < 64:
                coin.buyers.add(e.get("user"))
        else:
            coin.flow.append(-sol)


def relaxation():
    """0 = strict. Steps up deterministically if distinct coins lag the
    20-coin guardrail relative to how much of the stream we have seen."""
    distinct = len(bought)
    if batches_seen > 60000 and distinct < 20:
        return 2
    if batches_seen > 25000 and distinct < 12:
        return 1
    return 0


def entry_ok(state, mint, coin, tier):
    curve = state.curves.get(mint)
    if curve is None or curve.complete or coin.last_price is None:
        return False
    min_trades = (MIN_TRADES, 10, 6)[tier]
    min_real = (MIN_REAL_SOL, SOL, SOL // 2)[tier]
    min_gain = (MIN_GAIN, 1.05, 1.0)[tier]
    max_gain = (MAX_GAIN, 2.2, 2.6)[tier]
    ema_gap = (EMA_GAP, 1.01, 1.0)[tier]
    flow_ratio = (FLOW_RATIO, 1.3, 1.1)[tier]
    min_buyers = (MIN_BUYERS, 4, 3)[tier]
    if coin.trades < min_trades or curve.real_quote_reserves < min_real:
        return False
    gain = coin.last_price / coin.first_price
    if gain < min_gain or gain > max_gain:
        return False
    if coin.ema_fast < coin.ema_slow * ema_gap:
        return False
    if len(coin.buyers) < min_buyers:
        return False
    buy_sol = sum(x for x in coin.flow if x > 0)
    sell_sol = -sum(x for x in coin.flow if x < 0)
    if buy_sol <= 0 or buy_sol < flow_ratio * max(sell_sol, 1):
        return False
    # Recent tape must not be rolling over: last 5 trades net-buying.
    if sum(list(coin.flow)[-5:]) <= 0:
        return False
    return True


def exit_orders(state, batch, budget):
    orders = []
    slot = batch["slot"]
    pending_sells = {p.order["mint"] for p in state.pending.values()
                     if p.order["side"] == "sell"}
    for mint in sorted(state.positions):
        if len(orders) >= budget:
            break
        if mint in pending_sells:
            continue
        holding = state.positions[mint]
        curve = state.curves.get(mint)
        p = price_of(curve)
        if p is None or holding.token_amount <= 0 or holding.cost_lamports <= 0:
            continue
        cost_per_token = holding.cost_lamports / holding.token_amount
        ratio = p / cost_per_token
        peak = max(peak_ratio.get(mint, ratio), ratio)
        peak_ratio[mint] = peak
        age = slot - entry_slot.get(mint, slot)
        coin = coins.get(mint)
        dead = (coin is not None and coin.ema_fast is not None
                and coin.ema_fast < coin.ema_slow and ratio < 1.0
                and age >= DEATH_MIN_SLOTS)
        if (ratio >= TAKE_PROFIT or ratio <= STOP_LOSS or dead
                or age >= TIME_EXIT_SLOTS
                or (peak >= TRAIL_ARM and ratio <= peak * TRAIL_DROP)):
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
    return orders


def on_batch(state, batch):
    global batches_seen, last_entry_slot
    batches_seen += 1
    observe(state, batch)
    caps = state.hello["caps"]
    budget = caps["max_orders_per_batch"]
    orders = exit_orders(state, batch, budget)

    slot = batch["slot"]
    if (len(orders) >= budget or len(bought) >= MAX_DISTINCT
            or slot - last_entry_slot < ENTRY_SPACING_SLOTS
            or state.committed_position_count() >= caps["max_open_positions"]):
        return orders

    tier = relaxation()
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    # Rank this batch's traded mints by buy-flow dominance, best first;
    # mint string breaks ties so the choice is deterministic.
    seen = []
    for e in batch["events"]:
        if e["event"] == "TradeEvent" and e["mint"] not in bought \
                and e["mint"] not in seen:
            seen.append(e["mint"])
    scored = []
    for mint in seen:
        coin = coins[mint]
        if entry_ok(state, mint, coin, tier):
            buy_sol = sum(x for x in coin.flow if x > 0)
            sell_sol = -sum(x for x in coin.flow if x < 0)
            scored.append((-(buy_sol / max(sell_sol, 1)), mint))
    scored.sort()
    for _, mint in scored:
        if len(orders) >= budget:
            break
        if state.committed_position_count() + len(
                [o for o in orders if o["side"] == "buy"]) \
                >= caps["max_open_positions"]:
            break
        amount = min(STAKE, state.max_buy_lamports(mint))
        if amount < MIN_STAKE or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint,
                       "quote_lamports": amount,
                       "max_slippage_bps": BUY_SLIPPAGE_BPS})
        bought.add(mint)
        entry_slot[mint] = slot
        peak_ratio[mint] = 1.0
        last_entry_slot = slot
        free -= amount + tx
        break  # one entry per batch at most; spacing does the pacing
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
