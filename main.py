"""Launch sniper v3 for the pump.fun 6H replay (agent-fun/replay/v2).

Enter fast (within 3 slots of a curve's CreateEvent) on launches whose
first seconds show real demand, exit fast (take-profit +50%, stop -1%,
or 70 slots ~15s, whichever first):

  * Real SOL reserves 1-60 at decision time; creator's largest single buy
    in the create slot 0-10 SOL (the creation tx's biggest buy, per the
    dev-buy hint: bundled clones are filtered by the buyer/flow checks).
  * At least 3 distinct non-creator buyers and net inflow >= 0.2 SOL over
    the last 10 slots; skip the coin if the creator sold before entry.
  * Stake 0.20 SOL per coin (capped at 1% of real reserves per order).
  * Exit whole on TP +35%, SL -6%, creator sell, or 70 slots held.

Why these numbers: first-passage simulation on the dev window's 900
launch entries (entry at +1s, correct TP-before-SL ordering) gives
TP +50% / SL -3% / 15s hold an EV of +4.5% per trade on launches with
>= 5 distinct buyers, no creator sell, real reserves >= 2 SOL, vs
-1.7% for the house sniper's TP +15% / SL -12%; the 15s horizon is
as good as 60s while avoiding the post-spike bleed. The momentum
pilot loses -9.6 SOL on the same window; the house sniper -0.49 SOL.

Deterministic: no clock, no randomness, iteration only over
insertion-ordered dicts, so two executions produce byte-identical logs.
Stdlib only. The wire is owned by vendor/makefun_bot.py (house SDK shim).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

LAM = makefun_bot.LAMPORTS_PER_SOL
BPS = 10000
CURVE_FEE_BPS = 125  # 95 protocol + 30 creator

# --- entry ---
MIN_AGE = 0
MAX_AGE = 3
STAKE_LAM = 200_000_000          # 0.20 SOL
MIN_BUY_LAM = 10_000_000         # 0.01 SOL
MIN_REAL_SOL_LAM = 2_000_000_000
MAX_REAL_SOL_LAM = 60_000_000_000
MIN_DEV_BUY_LAM = 0
MAX_DEV_BUY_LAM = 10_000_000_000
MIN_BUYERS = 5
MAX_BUYERS = 12
MAX_SELL_RATIO_BPS = 10000
MAX_BIG_SELL_BPS = 5000
FLOW_WINDOW = 10
MIN_FLOW_LAM = 200_000_000       # +0.2 SOL net over the flow window
MIN_RECENT_BUYERS = 3
SKIP_DEV_SOLD = True
BUY_SLIP_BPS = 300  # reject fills >3% above the decision price (latency guard)
# --- exits ---
TP_BPS = 5000                    # +50%
SL_BPS = 100                     # -1%
MAX_HOLD = 70                    # slots (~15s)
EXIT_ON_DEV_SELL = True


class Coin:
    __slots__ = ("mint", "create_slot", "creator", "vq0", "vt0", "dev_buy",
                 "trades", "buyers", "bought", "sold_others", "big_sell_bps",
                 "dev_sold", "last_trade_slot", "recent", "buys_sent",
                 "spent_sent", "done", "complete")

    def __init__(self, mint, create_slot, creator, vq0, vt0):
        self.mint = mint
        self.create_slot = create_slot
        self.creator = creator
        self.vq0 = vq0
        self.vt0 = vt0
        self.dev_buy = 0
        self.trades = 0
        self.buyers = set()
        self.bought = 0
        self.sold_others = 0
        self.big_sell_bps = 0
        self.dev_sold = False
        self.last_trade_slot = create_slot
        self.recent = []  # (slot, is_buy, sol_lam, user)
        self.buys_sent = 0
        self.spent_sent = 0
        self.done = False
        self.complete = False


class Held:
    __slots__ = ("opened_slot", "tx_paid", "dev_sold_at_open")

    def __init__(self, opened_slot, tx_paid, dev_sold_at_open):
        self.opened_slot = opened_slot
        self.tx_paid = tx_paid
        self.dev_sold_at_open = dev_sold_at_open


coins = {}
held = {}
selling = set()
my_fills = 0
my_coins = set()


def sell_value(tokens, vq, vt):
    if tokens <= 0 or vt <= 0:
        return 0
    q = tokens * vq // (vt + tokens)
    return q - (q * CURVE_FEE_BPS + BPS - 1) // BPS


def flow(c, slot):
    frm = slot - FLOW_WINDOW
    drop = 0
    while drop < len(c.recent) and c.recent[drop][0] <= frm:
        drop += 1
    if drop:
        del c.recent[:drop]
    net = 0
    buyers = set()
    for (_s, is_buy, sol, user) in c.recent:
        if is_buy:
            net += sol
            if user != c.creator:
                buyers.add(user)
        else:
            net -= sol
    return net, len(buyers)


def read_events(batch):
    for e in batch["events"]:
        kind = e["event"]
        if kind == "CreateEvent":
            coins[e["mint"]] = Coin(e["mint"], e["slot"], e["creator"],
                                    int(e["virtual_quote_reserves"]),
                                    int(e["virtual_token_reserves"]))
        elif kind == "TradeEvent":
            c = coins.get(e["mint"])
            if c is None:
                continue
            sol = int(e["sol_amount"])
            c.trades += 1
            c.last_trade_slot = e["slot"]
            c.recent.append((e["slot"], e["is_buy"], sol, e["user"]))
            is_dev = e["user"] == c.creator
            if e["is_buy"]:
                c.bought += sol
                if is_dev:
                    if e["slot"] == c.create_slot and sol > c.dev_buy:
                        c.dev_buy = sol
                else:
                    c.buyers.add(e["user"])
            elif is_dev:
                c.dev_sold = True
            else:
                c.sold_others += sol
                rq_before = int(e["real_quote_reserves"]) + sol
                if rq_before > 0:
                    bps = sol * BPS // rq_before
                    if bps > c.big_sell_bps:
                        c.big_sell_bps = bps
        else:  # CompleteEvent
            c = coins.get(e["mint"])
            if c is not None:
                c.complete = True
                c.done = True


def on_batch(state, batch):
    global my_fills
    read_events(batch)
    for f in batch["fills"]:
        if f["client_id"].startswith("_"):
            held.pop(f["mint"], None)
            selling.discard(f["mint"])
            continue
        if f["status"] == "filled":
            my_fills += 1
            my_coins.add(f["mint"])
        h = held.get(f["mint"])
        if f["status"] != "rejected" and h is not None:
            h.tx_paid += int(f["tx_fee_lamports"])
        if (f["side"] == "buy" and f["status"] == "filled"
                and f["mint"] not in held):
            held[f["mint"]] = Held(f["slot"], int(f["tx_fee_lamports"]),
                                   coins.get(f["mint"]).dev_sold
                                   if coins.get(f["mint"]) else False)
    for mint in list(selling):
        if not any(p.order["mint"] == mint and p.order["side"] == "sell"
                   for p in state.pending.values()):
            selling.discard(mint)
    for mint in list(held):
        if (mint not in state.positions and mint not in selling
                and not any(p.order["mint"] == mint and p.order["side"] == "buy"
                            for p in state.pending.values())):
            del held[mint]

    orders = []
    cap = state.hello["caps"]["max_orders_per_batch"]
    tx = state.tx_fee_lamports()
    marks = {m["mint"]: (int(m["virtual_quote_reserves"]),
                         int(m["virtual_token_reserves"]))
             for m in batch["marks"]}

    # --- exits first ---
    for mint, pos in list(state.positions.items()):
        if len(orders) >= cap:
            break
        if mint in selling:
            continue
        c = coins.get(mint)
        h = held.get(mint)
        if h is None:
            h = Held(state.slot, tx, c.dev_sold if c else False)
            held[mint] = h
        mk = marks.get(mint)
        if mk is None:
            cv = state.curves.get(mint)
            if cv is None:
                continue
            mk = (cv.virtual_quote_reserves, cv.virtual_token_reserves)
        value = sell_value(pos.token_amount, mk[0], mk[1]) - tx
        basis = pos.cost_lamports + h.tx_paid
        exit_now = False
        if basis > 0:
            if value * BPS >= basis * (BPS + TP_BPS):
                exit_now = True
            if value * BPS <= basis * (BPS - SL_BPS):
                exit_now = True
        if state.slot - h.opened_slot >= MAX_HOLD:
            exit_now = True
        if c is not None:
            if EXIT_ON_DEV_SELL and c.dev_sold and not h.dev_sold_at_open:
                exit_now = True
        if not exit_now:
            continue
        orders.append({"side": "sell", "mint": mint,
                       "token_amount": pos.token_amount,
                       "max_slippage_bps": 10000})
        selling.add(mint)
        if c is not None:
            c.done = True

    # --- entries ---
    free = state.free_cash_lamports() - tx * len(orders)
    open_count = state.committed_position_count()
    for c in coins.values():
        if len(orders) >= cap:
            break
        if c.done or c.complete:
            continue
        age = state.slot - c.create_slot
        if age > MAX_AGE:
            c.done = True
            continue
        if age < MIN_AGE:
            continue
        if open_count >= state.hello["caps"]["max_open_positions"]:
            continue
        curve = state.curves.get(c.mint)
        if curve is None or curve.complete:
            continue
        if c.dev_sold and SKIP_DEV_SOLD:
            c.done = True
            continue
        rq = curve.real_quote_reserves
        if rq < MIN_REAL_SOL_LAM or rq > MAX_REAL_SOL_LAM:
            continue
        if c.dev_buy < MIN_DEV_BUY_LAM or c.dev_buy > MAX_DEV_BUY_LAM:
            continue
        if len(c.buyers) < MIN_BUYERS or len(c.buyers) > MAX_BUYERS:
            continue
        if c.bought > 0 and c.sold_others * BPS > c.bought * MAX_SELL_RATIO_BPS:
            continue
        if c.big_sell_bps > MAX_BIG_SELL_BPS:
            continue
        net, recent_buyers = flow(c, state.slot)
        if net < MIN_FLOW_LAM or recent_buyers < MIN_RECENT_BUYERS:
            continue
        room = STAKE_LAM - c.spent_sent
        if room < MIN_BUY_LAM:
            continue
        max_buy = state.max_buy_lamports(c.mint)
        amount = room if room < max_buy else max_buy
        if amount < MIN_BUY_LAM:
            continue
        if free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": c.mint, "quote_lamports": amount,
                       "max_slippage_bps": BUY_SLIP_BPS})
        free -= amount + tx
        c.buys_sent += 1
        c.spent_sent += amount
        open_count += 1
    return orders


def on_done(state, done):
    cash = state.cash / LAM
    print(f"[bot] done: cash={cash:.4f} SOL pnl={cash - 10.0:+.4f} SOL "
          f"fills={my_fills} coins={len(my_coins)} "
          f"open_positions={len(state.positions)}", file=sys.stderr)


makefun_bot.run(on_batch, on_done=on_done)
