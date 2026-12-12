"""Second-Dip Recovery Scalper for the pump.fun 6h paper replay.

Idea (deliberately not a breakout chaser and not an equal-weight holder):
a coin must first prove it can attract real SOL, then pull back from its
own local peak, then print a recovery uptick.  We buy that second dip --
once per mint, never twice -- size inversely to how violent the dip was,
and recycle the slot quickly with a take-profit / stop / trailing /
stagnation exit ladder.  A pacing governor watches how many distinct
coins have round-tripped and gradually relaxes the entry filter if the
20-coin guardrail is at risk, so selectivity early never becomes a
guardrail failure late.

Everything is a pure function of the batches seen so far: no clock, no
environment, no randomness, sorted iteration wherever order could leak.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- entry filter -------------------------------------------------------
MIN_REAL_SOL = 3.0          # curve must already hold this much real SOL
MAX_REAL_SOL = 55.0         # ...but not be so mature the move is over
MIN_TRADES = 10             # observed TradeEvents before we trust a curve
MIN_OBSERVATIONS = 4        # price prints needed to define a local peak
DIP_MIN = 0.07              # pullback from peak: at least 7% ...
DIP_MAX = 0.34              # ...but a >34% collapse is a rug, not a dip
RECOVERY_MIN = 0.012        # last print must bounce >=1.2% off the trough
BASE_STAKE = int(0.22 * SOL)
MIN_STAKE = int(0.015 * SOL)  # comfortably above the 0.01 SOL guardrail
BUY_SLIPPAGE_BPS = 900
SELL_SLIPPAGE_BPS = 1400

# --- exit ladder --------------------------------------------------------
TAKE_PROFIT = 0.24
STOP_LOSS = -0.13
TRAIL_ARM = 0.10            # trailing stop arms after +10% ...
TRAIL_DROP = 0.085          # ...and fires on an 8.5% fade from the peak
MAX_HOLD_SLOTS = 1600       # ~11 minutes at 400ms slots
STAGNATION_SLOTS = 650      # dead money gets recycled early
STAGNATION_BAND = 0.035

# --- guardrail pacing ---------------------------------------------------
TARGET_DISTINCT = 24        # aim past the 20-coin minimum, with margin
PACE_START_SLOT = 9000      # governor only wakes up after this long
PACE_SLOTS_PER_COIN = 1700  # expected distinct-coin cadence thereafter


class CurveMemory:
    """Rolling peak / trough / EWMA for one mint, updated per price print."""

    __slots__ = ("peak", "trough", "ewma", "last", "prints", "first_slot")

    def __init__(self, price, slot):
        self.peak = price
        self.trough = price
        self.ewma = price
        self.last = price
        self.prints = 1
        self.first_slot = slot

    def update(self, price):
        if price > self.peak:
            self.peak = price
            self.trough = price          # a new peak resets the dip clock
        elif price < self.trough:
            self.trough = price
        self.ewma += 0.18 * (price - self.ewma)
        self.last = price
        self.prints += 1

    @property
    def dip(self):
        return 1.0 - self.last / self.peak if self.peak > 0 else 0.0

    @property
    def bounce(self):
        return self.last / self.trough - 1.0 if self.trough > 0 else 0.0


class SecondDipBot:
    def __init__(self):
        self.memory = {}        # mint -> CurveMemory (insertion ordered)
        self.entries = {}       # mint -> dict(slot, peak_value_ratio)
        self.traded = set()     # every mint ever bought: one shot each
        self.sold = set()       # mints whose exit we have already sent
        self.first_slot = None
        self.order_seq = 0

    # -- helpers ---------------------------------------------------------
    def _next_id(self, prefix):
        self.order_seq += 1
        return f"{prefix}{self.order_seq}"

    @staticmethod
    def _price(curve):
        if curve.virtual_token_reserves <= 0 or curve.virtual_quote_reserves <= 0:
            return None
        return curve.virtual_quote_reserves / curve.virtual_token_reserves

    def _observe(self, state, batch):
        """Fold this batch's prints into per-mint memory; return touched mints."""
        touched = []
        seen = set()
        for source in (batch["events"], batch["marks"]):
            for item in source:
                mint = item["mint"]
                if mint in seen:
                    continue
                seen.add(mint)
                curve = state.curves.get(mint)
                if curve is None or curve.complete:
                    continue
                price = self._price(curve)
                if price is None:
                    continue
                mem = self.memory.get(mint)
                if mem is None:
                    self.memory[mint] = CurveMemory(price, state.slot)
                else:
                    mem.update(price)
                touched.append(mint)
        # Bound memory on a long window: forget stale, unheld curves.
        if len(self.memory) > 9000:
            held = set(state.positions) | self.traded
            for mint in list(self.memory)[:3000]:
                if mint not in held:
                    del self.memory[mint]
        return touched

    def _behind_pace(self, slot):
        """True when distinct-coin turnover lags the guardrail cadence."""
        if self.first_slot is None or len(self.traded) >= TARGET_DISTINCT:
            return False
        elapsed = slot - self.first_slot
        if elapsed < PACE_START_SLOT:
            return False
        expected = (elapsed - PACE_START_SLOT) // PACE_SLOTS_PER_COIN + 6
        return len(self.traded) < expected

    # -- exits -----------------------------------------------------------
    def _exit_orders(self, state):
        orders = []
        pending_sells = {
            p.order["mint"] for p in state.pending.values() if p.order["side"] == "sell"
        }
        for mint in sorted(state.positions):
            if mint in pending_sells or mint in self.sold:
                continue
            holding = state.positions[mint]
            curve = state.curves.get(mint)
            if curve is None or curve.complete or holding.cost_lamports <= 0:
                continue
            price = self._price(curve)
            if price is None:
                continue
            # Mark-to-curve value vs what we actually paid (fees included
            # in cost), haircut for the sell-side curve fee we will pay.
            value = holding.token_amount * price * 0.987
            ratio = value / holding.cost_lamports
            entry = self.entries.setdefault(
                mint, {"slot": state.slot, "peak_ratio": ratio}
            )
            entry["peak_ratio"] = max(entry["peak_ratio"], ratio)
            held_for = state.slot - entry["slot"]
            gain = ratio - 1.0
            fade = 1.0 - ratio / entry["peak_ratio"] if entry["peak_ratio"] > 0 else 0.0
            reason = (
                gain >= TAKE_PROFIT
                or gain <= STOP_LOSS
                or (entry["peak_ratio"] - 1.0 >= TRAIL_ARM and fade >= TRAIL_DROP)
                or held_for >= MAX_HOLD_SLOTS
                or (held_for >= STAGNATION_SLOTS and abs(gain) <= STAGNATION_BAND)
            )
            if reason:
                self.sold.add(mint)
                orders.append({
                    "side": "sell",
                    "client_id": self._next_id("x"),
                    "mint": mint,
                    "token_amount": holding.token_amount,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                })
        return orders

    # -- entries ---------------------------------------------------------
    def _candidates(self, state, touched, relaxed):
        scored = []
        for mint in touched:
            if mint in self.traded or mint in state.positions:
                continue
            if any(p.order["mint"] == mint for p in state.pending.values()):
                continue
            curve = state.curves.get(mint)
            mem = self.memory.get(mint)
            if curve is None or mem is None or curve.complete:
                continue
            real_sol = curve.real_quote_reserves / SOL
            cap = state.max_buy_lamports(mint)
            if cap < MIN_STAKE:
                continue
            if relaxed:
                # Guardrail rescue mode: any liquid, still-trading curve
                # we have not touched, preferring deeper real reserves.
                if real_sol < 1.2 or curve.trades < 3:
                    continue
                scored.append((real_sol, mint, cap, 0.15))
                continue
            if not (MIN_REAL_SOL <= real_sol <= MAX_REAL_SOL):
                continue
            if curve.trades < MIN_TRADES or mem.prints < MIN_OBSERVATIONS:
                continue
            if not (DIP_MIN <= mem.dip <= DIP_MAX):
                continue
            if mem.bounce < RECOVERY_MIN:
                continue
            if mem.last < mem.ewma * 0.94:
                continue  # still in freefall versus its own average
            # Sweet spot is a 12-20% dip with a firm bounce and deep curve.
            dip_quality = 1.0 - abs(mem.dip - 0.16) / 0.20
            score = dip_quality * 2.0 + min(mem.bounce, 0.12) * 8.0 + min(real_sol, 30.0) / 30.0
            scored.append((score, mint, cap, mem.dip))
        scored.sort(key=lambda row: (-row[0], row[1]))
        return scored

    def on_batch(self, state, batch):
        if self.first_slot is None:
            self.first_slot = state.slot
        touched = self._observe(state, batch)
        orders = self._exit_orders(state)

        caps = state.hello["caps"]
        room = caps["max_orders_per_batch"] - len(orders)
        slots_free = caps["max_open_positions"] - state.committed_position_count()
        # Exits sent this batch free their slot only once filled, so do
        # not spend that room yet; committed count already reflects it.
        free_cash = state.free_cash_lamports()
        tx = state.tx_fee_lamports()
        if room <= 0 or slots_free <= 0:
            return orders

        relaxed = self._behind_pace(state.slot)
        for _score, mint, cap, dip in self._candidates(state, touched, relaxed):
            if room <= 0 or slots_free <= 0:
                break
            # Calmer dips earn a bigger stake; violent ones get clipped.
            stake = int(BASE_STAKE * (1.15 - min(dip, 0.34)))
            amount = max(MIN_STAKE, min(stake, cap))
            if amount > cap or free_cash < amount + tx:
                continue
            self.traded.add(mint)
            self.entries[mint] = {"slot": state.slot, "peak_ratio": 1.0}
            orders.append({
                "side": "buy",
                "client_id": self._next_id("d"),
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
            })
            free_cash -= amount + tx
            room -= 1
            slots_free -= 1
        return orders


_bot = SecondDipBot()


def on_batch(state, batch):
    return _bot.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
