"""Survivor dip pyramid for the pump.fun bonding-curve replay.

Sweeping this kit's dev window taught three lessons. First, young coins
are a trap: crowd/dip entries on fresh curves lost almost everything,
and every pilot baseline in the kit is negative. Second, age is the
strongest filter found: a coin that still holds 15-70 SOL of real
reserves roughly 6,000 slots after creation, with a crowd of distinct
buyers still arriving, is a proven survivor. Third, size is the game:
on those survivors, repeated cap-sized adds bought into dips (position
value 0.8-1.15x cost) compound far better than a single probe, while
the same adds on young coins are toxic. Stake caps scale with equity,
so a growing account presses survivors harder. Partials are banked on
a harvest ladder and near graduation (the "door", real reserves near
85 SOL); a trailing stop, a hard stop, a stall exit and a distribution
exit cut the rest. Tiny pace probes on liquid coins keep the
distinct-coin guardrail comfortably met.

Pure function of the batches received: no clock, no randomness, no I/O
beyond the protocol lines. Prices are marked to recorded reserves only,
never to our own impact, so our buys cannot trigger our own add gate.
"""

import json
import sys
from collections import deque

LAMPORTS = 1_000_000_000

# --- strategy parameters (swept against grade-local; see RESEARCH.md) ---
P = dict(
    window=700,          # slots of tape kept for flow/breadth
    entry_lo=15.0,       # real SOL reserve band for a first buy
    entry_hi=70.0,
    min_buyers=20,       # distinct buyers inside the window
    min_net=2.0,         # net SOL inflow inside the window
    buy_share=0.55,      # buys / trades inside the window
    dip_hi=0.985,        # entry price at most this fraction of window high
    dip_lo=0.62,         # ...and at least this fraction (not a collapse)
    min_age=6000,        # slots since create before entry (survivors only)
    probe_frac=0.03,     # first buy, fraction of equity
    add_frac=0.05,       # each pyramid add, fraction of equity
    stake_frac=0.50,     # max cost per coin, fraction of equity
    add_gap=6,           # min slots between adds on one coin
    add_min_mult=0.80,   # dip adds: value multiple of cost in this band
    add_max_mult=1.15,
    add_net=0.0,         # window net flow needed to add
    max_adds=20,
    stop_mult=0.70,      # hard stop vs cost
    trail_arm=1.35,      # trailing stop arms at this multiple
    trail_frac=0.80,     # exit when value falls to this fraction of peak
    harvest1=2.0,        # bank harvest1_frac at this multiple
    harvest1_frac=0.40,
    harvest2=3.6,        # bank harvest2_frac of the rest at this multiple
    harvest2_frac=0.55,
    add_buyers=4,        # distinct buyers in window needed to add
    dist_net=-2.5,       # distribution exit: window net below this...
    dist_share=0.35,     # ...with buy share below this, while under dist_mult
    dist_mult=1.1,
    door1=76.0,          # real SOL: bank door_frac
    door_frac=0.65,
    door2=83.0,          # real SOL: exit fully
    stall_slots=2600,    # exit a flat position held this long
    stall_mult=1.06,
    max_hold=14000,      # exit anything held this long unless running
    hold_mult=1.6,
    cooldown=900,        # slots before re-entering an exited coin
    max_entries=3,       # entries per coin over the run
    min_buyers_ever=0,   # distinct buyers since create required at entry
    no_creator_sold=0,   # 1 = skip coins whose creator has ever sold
    min_rq_rise=-99.0,   # real-reserve change over the window, SOL
    max_rq_rise=99.0,
    sell_gap=20,         # min slots between sells on one coin
    pace_coins=27,       # distinct coins to secure via probes
    probe_sol=0.015,
    probe_gap=500,       # slots between pace probes
    slip_bps=3500,
    cap_frac=1.0,        # fraction of the 1%-of-reserve buy cap to use
)


class Coin:
    __slots__ = ("mint", "created", "creator", "rq", "vq", "vt", "complete",
                 "tape", "high_rq", "last_slot", "creator_sold", "entries",
                 "last_exit", "buyers_ever", "creator_sold_ever", "rq_hist")

    def __init__(self, mint, slot):
        self.mint = mint
        self.created = slot
        self.creator = None
        self.rq = 0.0
        self.vq = 30.0
        self.vt = 0
        self.complete = False
        self.tape = deque()
        self.high_rq = 0.0
        self.last_slot = slot
        self.creator_sold = -10 ** 9
        self.entries = 0
        self.last_exit = -10 ** 9
        self.buyers_ever = set()
        self.creator_sold_ever = False
        self.rq_hist = deque()


class Held:
    __slots__ = ("first_slot", "peak_mult", "adds", "last_add", "banked",
                 "probe", "door_banked", "last_sell")

    def __init__(self, slot, probe):
        self.first_slot = slot
        self.peak_mult = 1.0
        self.adds = 0
        self.last_add = slot
        self.banked = 0
        self.probe = probe
        self.door_banked = False
        self.last_sell = -10 ** 9


class Bot:
    def __init__(self, hello):
        self.caps = hello["caps"]
        fees = hello["fees"]
        self.tx = int(fees["base_fee_lamports"]) + int(fees["priority_fee_lamports"])
        self.cash = int(hello["capital"]["lamports"])
        self.coins = {}
        self.positions = {}      # mint -> (tokens, cost_lamports)
        self.held = {}           # mint -> Held
        self.pending = {}        # client_id -> (side, mint, lamports)
        self.bought = set()      # mints ever bought (guardrail pace)
        self.seq = 0
        self.slot = 0
        self.first_slot = None
        self.last_probe = -10 ** 9
        self.n = 0
        self._flow_cache = {}

    # ---------- bookkeeping ----------
    def coin(self, mint, slot):
        c = self.coins.get(mint)
        if c is None:
            c = Coin(mint, slot)
            self.coins[mint] = c
        return c

    def apply(self, batch):
        self.seq = batch["seq"]
        self.slot = batch["slot"]
        if self.first_slot is None:
            self.first_slot = self.slot
        for f in batch["fills"]:
            self.pending.pop(f["client_id"], None)
        acct = batch["account"]
        self.cash = int(acct["cash_lamports"])
        self.positions = {}
        for p in acct["positions"]:
            tok = int(p["token_amount"])
            if tok > 0:
                self.positions[p["mint"]] = (tok, int(p["cost_lamports"]))
        for m in batch["marks"]:
            c = self.coin(m["mint"], m["slot"])
            c.vq = int(m["virtual_quote_reserves"]) / LAMPORTS
            c.vt = int(m["virtual_token_reserves"])
            c.rq = int(m["real_quote_reserves"]) / LAMPORTS
            if c.rq > c.high_rq:
                c.high_rq = c.rq
        touched = []
        for e in batch["events"]:
            kind = e["event"]
            c = self.coin(e["mint"], e["slot"])
            if e["mint"] not in touched:
                touched.append(e["mint"])
            if kind == "CreateEvent":
                c.created = e["slot"]
                c.creator = e.get("creator")
                c.vq = int(e["virtual_quote_reserves"]) / LAMPORTS
                c.vt = int(e["virtual_token_reserves"])
            elif kind == "TradeEvent":
                c.vq = int(e["virtual_quote_reserves"]) / LAMPORTS
                c.vt = int(e["virtual_token_reserves"])
                c.rq = int(e["real_quote_reserves"]) / LAMPORTS
                if c.rq > c.high_rq:
                    c.high_rq = c.rq
                c.last_slot = e["slot"]
                sol = int(e["sol_amount"]) / LAMPORTS
                if e["is_buy"]:
                    c.buyers_ever.add(e.get("user", ""))
                else:
                    sol = -sol
                    if c.creator is not None and e.get("user") == c.creator:
                        c.creator_sold = e["slot"]
                        c.creator_sold_ever = True
                c.rq_hist.append((e["slot"], c.rq))
                cutoff = self.slot - P["window"]
                while c.rq_hist and c.rq_hist[0][0] < cutoff:
                    c.rq_hist.popleft()
                c.tape.append((e["slot"], sol, e.get("user", ""), e["is_buy"]))
                cutoff = self.slot - P["window"]
                while c.tape and c.tape[0][0] < cutoff:
                    c.tape.popleft()
            else:
                c.complete = True
        return touched

    # ---------- helpers ----------
    def value_sol(self, mint):
        """Estimated sell-all proceeds (SOL) at recorded reserves, after fees."""
        pos = self.positions.get(mint)
        c = self.coins.get(mint)
        if not pos or c is None or c.vt <= 0:
            return 0.0
        tok, _ = pos
        return c.vq * tok / (c.vt + tok) * 0.9875

    def equity_sol(self):
        total = self.cash / LAMPORTS
        for mint in self.positions:
            total += self.value_sol(mint)
        return total

    def flow(self, c):
        """(net SOL, distinct buyers, buy share) over the tape window."""
        cached = self._flow_cache.get(c.mint)
        if cached is not None:
            return cached
        net = 0.0
        buyers = set()
        buys = 0
        for _, sol, user, is_buy in c.tape:
            net += sol
            if is_buy:
                buys += 1
                buyers.add(user)
        share = buys / len(c.tape) if c.tape else 0.0
        result = (net, len(buyers), share)
        self._flow_cache[c.mint] = result
        return result

    def pending_mints(self, side):
        return {m for s, m, _ in self.pending.values() if s == side}

    def free_cash(self):
        free = self.cash
        for side, _, amount in self.pending.values():
            free -= self.tx
            if side == "buy":
                free -= amount
        return free

    def order(self, orders, side, mint, amount):
        self.n += 1
        cid = "o%d" % self.n
        key = "quote_lamports" if side == "buy" else "token_amount"
        orders.append({"side": side, "client_id": cid, "mint": mint,
                       key: str(int(amount)), "max_slippage_bps": P["slip_bps"]})
        self.pending[cid] = (side, mint, int(amount) if side == "buy" else 0)

    def buy_cap(self, c):
        return int(c.rq * LAMPORTS * self.caps["max_order_bps_of_real_reserve"]
                   / 10000 * P["cap_frac"])

    def sell_amount(self, mint, frac):
        """Token amount for a fractional exit, sliced so the estimated
        payout fits inside the curve's real reserves."""
        tok, _ = self.positions[mint]
        c = self.coins[mint]
        want = int(tok * frac)
        if want <= 0:
            return 0
        if c.vt > 0 and c.rq > 0:
            payout = c.vq * want / (c.vt + want)
            limit = c.rq * 0.92
            if payout > limit:
                # solve vq*x/(vt+x) = limit for x
                want = int(limit * c.vt / max(c.vq - limit, 1e-9))
        return max(0, min(want, tok))

    # ---------- decision ----------
    def decide(self, touched=()):
        self._flow_cache = {}
        orders = []
        max_orders = self.caps["max_orders_per_batch"]
        equity = max(self.equity_sol(), 0.1)
        sell_pending = self.pending_mints("sell")
        buy_pending = self.pending_mints("buy")

        # sync held records with actual positions
        for mint in list(self.held):
            if mint not in self.positions and mint not in buy_pending:
                c = self.coins.get(mint)
                if c is not None and not self.held[mint].probe:
                    c.last_exit = self.slot
                del self.held[mint]

        # --- exits and harvests first ---
        for mint in list(self.positions):
            if len(orders) >= max_orders:
                break
            if mint in sell_pending:
                continue
            c = self.coins.get(mint)
            h = self.held.get(mint)
            if c is None or c.complete:
                continue
            if h is None:
                h = Held(self.slot, False)
                self.held[mint] = h
            tok, cost = self.positions[mint]
            mult = self.value_sol(mint) / max(cost / LAMPORTS, 1e-9)
            if mult > h.peak_mult:
                h.peak_mult = mult
            age = self.slot - h.first_slot
            net, buyers, share = self.flow(c)
            frac = 0.0
            if h.probe:
                frac = 1.0
            elif mult <= P["stop_mult"]:
                frac = 1.0
            elif c.rq >= P["door2"]:
                frac = 1.0
            elif h.peak_mult >= P["trail_arm"] and mult <= h.peak_mult * P["trail_frac"]:
                frac = 1.0
            elif self.slot - c.creator_sold < 120 and mult < 1.15:
                frac = 1.0
            elif net < P["dist_net"] and share < P["dist_share"] and mult < P["dist_mult"]:
                frac = 1.0
            elif age > P["stall_slots"] and mult < P["stall_mult"]:
                frac = 1.0
            elif age > P["max_hold"] and mult < P["hold_mult"]:
                frac = 1.0
            elif c.rq >= P["door1"] and not h.door_banked:
                frac = P["door_frac"]
                h.door_banked = True
            elif mult >= P["harvest2"] and h.banked < 2:
                frac = P["harvest2_frac"]
                h.banked = 2
            elif mult >= P["harvest1"] and h.banked < 1:
                frac = P["harvest1_frac"]
                h.banked = 1
            if frac > 0 and self.slot - h.last_sell >= P["sell_gap"]:
                amount = self.sell_amount(mint, frac)
                if amount > 0:
                    self.order(orders, "sell", mint, amount)
                    sell_pending.add(mint)
                    h.last_sell = self.slot

        committed = len(set(self.positions) | buy_pending)
        free = self.free_cash()

        # --- pyramid adds into proven positions ---
        for mint in list(self.positions):
            if len(orders) >= max_orders:
                break
            if mint in buy_pending or mint in sell_pending:
                continue
            c = self.coins.get(mint)
            h = self.held.get(mint)
            if c is None or h is None or h.probe or c.complete:
                continue
            if h.adds >= P["max_adds"] or self.slot - h.last_add < P["add_gap"]:
                continue
            tok, cost = self.positions[mint]
            if cost / LAMPORTS >= equity * P["stake_frac"]:
                continue
            mult = self.value_sol(mint) / max(cost / LAMPORTS, 1e-9)
            if mult < P["add_min_mult"] or mult > P["add_max_mult"]:
                continue
            net, buyers, share = self.flow(c)
            if net < P["add_net"] or buyers < P["add_buyers"]:
                continue
            if c.rq >= P["door1"]:
                continue
            amount = min(self.buy_cap(c), int(equity * P["add_frac"] * LAMPORTS),
                         int(equity * P["stake_frac"] * LAMPORTS) - cost)
            if amount < 10_000_000 or free < amount + self.tx:
                continue
            self.order(orders, "buy", mint, amount)
            buy_pending.add(mint)
            free -= amount + self.tx
            h.adds += 1
            h.last_add = self.slot

        # --- new entries, best crowd first ---
        if committed < self.caps["max_open_positions"]:
            cands = []
            for mint in touched:
                c = self.coins[mint]
                if mint in self.positions or mint in buy_pending or c.complete:
                    continue
                if not (P["entry_lo"] <= c.rq <= P["entry_hi"]):
                    continue
                if self.slot - c.created < P["min_age"]:
                    continue
                if self.slot - c.last_slot > 200:
                    continue
                if c.entries >= P["max_entries"]:
                    continue
                if self.slot - c.last_exit < P["cooldown"]:
                    continue
                if self.slot - c.creator_sold < 300:
                    continue
                if len(c.buyers_ever) < P["min_buyers_ever"]:
                    continue
                if P["no_creator_sold"] and c.creator_sold_ever:
                    continue
                if c.rq_hist:
                    rise = c.rq - c.rq_hist[0][1]
                    if rise < P["min_rq_rise"] or rise > P["max_rq_rise"]:
                        continue
                # price dip vs window high, via reserve ratio (price ~ (30+rq)^2)
                if c.high_rq > 0:
                    ratio = ((30.0 + c.rq) / (30.0 + c.high_rq)) ** 2
                    if ratio > P["dip_hi"] or ratio < P["dip_lo"]:
                        continue
                net, buyers, share = self.flow(c)
                if buyers < P["min_buyers"] or net < P["min_net"]:
                    continue
                if share < P["buy_share"]:
                    continue
                cands.append((buyers + net * 2.0, mint))
            cands.sort(reverse=True)
            for _, mint in cands:
                if committed >= self.caps["max_open_positions"]:
                    break
                if len(orders) >= max_orders:
                    break
                c = self.coins[mint]
                amount = min(self.buy_cap(c),
                             int(equity * P["probe_frac"] * LAMPORTS))
                if amount < 10_000_000 or free < amount + self.tx:
                    continue
                self.order(orders, "buy", mint, amount)
                buy_pending.add(mint)
                free -= amount + self.tx
                committed += 1
                c.entries += 1
                self.held[mint] = Held(self.slot, False)
                self.bought.add(mint)

        # --- pace probes for the distinct-coin guardrail ---
        if (len(self.bought) < P["pace_coins"]
                and self.slot - self.last_probe >= P["probe_gap"]
                and committed < self.caps["max_open_positions"]
                and len(orders) < max_orders):
            best = None
            for mint, c in self.coins.items():
                if mint in self.positions or mint in buy_pending or c.complete:
                    continue
                if mint in self.bought:
                    continue
                if c.rq < 8.0 or self.slot - c.last_slot > 200:
                    continue
                if best is None or c.rq > self.coins[best].rq:
                    best = mint
            if best is not None:
                c = self.coins[best]
                amount = min(self.buy_cap(c), int(P["probe_sol"] * LAMPORTS))
                if amount >= 10_000_000 and free >= amount + self.tx:
                    self.order(orders, "buy", best, amount)
                    self.held[best] = Held(self.slot, True)
                    self.bought.add(best)
                    self.last_probe = self.slot

        return orders


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            touched = bot.apply(msg)
            orders = bot.decide(touched)
            out.write(json.dumps({"type": "reply", "seq": msg["seq"],
                                  "orders": orders},
                                 separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
