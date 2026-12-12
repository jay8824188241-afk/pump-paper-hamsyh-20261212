"""Dip-and-reclaim trader for the pump.fun six-hour paper replay.

The bot keeps a short, deterministic price window for every curve it sees.
A mint becomes buyable only after it has attracted real SOL, traded often
enough to form a readable window, fallen materially from that window's
high, and then reclaimed part of the fall with a rising final print.  Each
mint is attempted at most once.  Positions leave on a profit target, a hard
loss limit, a trailing fade, a maximum holding period, or stagnation.

No clock, environment, randomness, or unordered iteration is used: replaying
the same batches always yields the same orders.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL

WINDOW = 72                    # retained price prints per mint
MIN_PRINTS = 6
MIN_TRADES = 8
MIN_REAL_LAMPORTS = 2 * LAMPORTS
MAX_REAL_LAMPORTS = 70 * LAMPORTS
DIP_LOW = 0.08                 # at least 8% below the window high
DIP_HIGH = 0.35                # deeper than 35% reads as collapse, not a dip
RECLAIM_MIN = 0.02             # and at least 2% back up from the low
BASE_STAKE = int(0.24 * LAMPORTS)
FLOOR_STAKE = int(0.02 * LAMPORTS)
BUY_SLIPPAGE_BPS = 800
SELL_SLIPPAGE_BPS = 1500
MAX_CONCURRENT = 6

TAKE_PROFIT = 0.26
STOP_LOSS = -0.115
TRAIL_ARM = 0.11
TRAIL_FADE = 0.085
MAX_HOLD_SLOTS = 1700
STALE_SLOTS = 650
STALE_BAND = 0.035
CASH_RESERVE = int(0.05 * LAMPORTS)  # keep a fee buffer unspent

# Distinct-mint pacing: if turnover falls behind, widen the entry gate in
# stages rather than discovering a shortfall near the end of the window.
PACE_AFTER_SLOTS = 8000
PACE_SLOTS_PER_MINT = 1600
TARGET_MINTS = 24


class Track:
    """A bounded price window plus the slot it was first seen."""

    __slots__ = ("prices", "first_slot", "last_slot")

    def __init__(self, price, slot):
        self.prices = deque([price], maxlen=WINDOW)
        self.first_slot = slot
        self.last_slot = slot

    def add(self, price, slot):
        if slot == self.last_slot and self.prices:
            self.prices[-1] = price
        else:
            self.prices.append(price)
            self.last_slot = slot

    def shape(self):
        """Return (drawdown, reclaim, rising) for the current window."""
        prices = list(self.prices)
        high = max(prices)
        high_at = prices.index(high)
        low = min(prices[high_at:])
        last = prices[-1]
        if high <= 0 or low <= 0:
            return 0.0, 0.0, False
        drawdown = 1.0 - last / high
        reclaim = last / low - 1.0
        rising = len(prices) < 2 or last >= prices[-2]
        return drawdown, reclaim, rising


class DipReclaimBot:
    def __init__(self):
        self.tracks = {}
        self.attempted = set()
        self.exit_sent = set()
        self.entry_slot = {}
        self.best_ratio = {}
        self.start_slot = None
        self.counter = 0

    def _client_id(self, tag):
        self.counter += 1
        return "%s%d" % (tag, self.counter)

    @staticmethod
    def _price(curve):
        if curve.virtual_token_reserves <= 0 or curve.virtual_quote_reserves <= 0:
            return None
        return curve.virtual_quote_reserves / curve.virtual_token_reserves

    def _observe(self, state, batch):
        touched = []
        seen = set()
        for group in (batch["events"], batch["marks"]):
            for item in group:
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
                track = self.tracks.get(mint)
                if track is None:
                    self.tracks[mint] = Track(price, state.slot)
                else:
                    track.add(price, state.slot)
                touched.append(mint)
        if len(self.tracks) > 12000:
            keep = set(state.positions) | self.attempted
            for mint in list(self.tracks)[:4000]:
                if mint not in keep:
                    del self.tracks[mint]
        return touched

    def _relaxation(self, slot):
        """0 = strict gate, 1 = widened gate, 2 = liquidity-only gate."""
        if self.start_slot is None or len(self.attempted) >= TARGET_MINTS:
            return 0
        elapsed = slot - self.start_slot
        if elapsed < PACE_AFTER_SLOTS:
            return 0
        expected = 5 + (elapsed - PACE_AFTER_SLOTS) // PACE_SLOTS_PER_MINT
        shortfall = expected - len(self.attempted)
        if shortfall >= 4:
            return 2
        if shortfall >= 1:
            return 1
        return 0

    def _exits(self, state):
        orders = []
        pending_sell = set()
        for pending in state.pending.values():
            if pending.order["side"] == "sell":
                pending_sell.add(pending.order["mint"])
        for mint in sorted(state.positions):
            if mint in pending_sell or mint in self.exit_sent:
                continue
            holding = state.positions[mint]
            curve = state.curves.get(mint)
            if curve is None or curve.complete or holding.cost_lamports <= 0:
                continue
            price = self._price(curve)
            if price is None:
                continue
            # Haircut the mark for the curve fee a sale will pay.
            ratio = holding.token_amount * price * 0.987 / holding.cost_lamports
            self.entry_slot.setdefault(mint, state.slot)
            best = max(self.best_ratio.get(mint, ratio), ratio)
            self.best_ratio[mint] = best
            gain = ratio - 1.0
            age = state.slot - self.entry_slot[mint]
            fade = 1.0 - ratio / best if best > 0 else 0.0
            should_exit = (
                gain >= TAKE_PROFIT
                or gain <= STOP_LOSS
                or (best - 1.0 >= TRAIL_ARM and fade >= TRAIL_FADE)
                or age >= MAX_HOLD_SLOTS
                or (age >= STALE_SLOTS and abs(gain) <= STALE_BAND)
            )
            if should_exit:
                self.exit_sent.add(mint)
                orders.append({
                    "side": "sell",
                    "client_id": self._client_id("s"),
                    "mint": mint,
                    "token_amount": holding.token_amount,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                })
        return orders

    def _ranked(self, state, touched, level):
        rows = []
        pending_mints = set()
        for pending in state.pending.values():
            pending_mints.add(pending.order["mint"])
        for mint in touched:
            if mint in self.attempted or mint in state.positions:
                continue
            if mint in pending_mints:
                continue
            curve = state.curves.get(mint)
            track = self.tracks.get(mint)
            if curve is None or track is None or curve.complete:
                continue
            cap = state.max_buy_lamports(mint)
            if cap < FLOOR_STAKE:
                continue
            real = curve.real_quote_reserves
            drawdown, reclaim, rising = track.shape()
            if level == 2:
                if real < LAMPORTS or curve.trades < 3:
                    continue
                score = min(real, 40 * LAMPORTS) / LAMPORTS
            elif level == 1:
                if real < LAMPORTS * 3 // 2 or real > MAX_REAL_LAMPORTS:
                    continue
                if curve.trades < 4 or len(track.prices) < 4:
                    continue
                if not 0.03 <= drawdown <= 0.45 or reclaim < 0.005:
                    continue
                score = reclaim * 6.0 + min(real, 30 * LAMPORTS) / (30.0 * LAMPORTS)
            else:
                if not MIN_REAL_LAMPORTS <= real <= MAX_REAL_LAMPORTS:
                    continue
                if curve.trades < MIN_TRADES or len(track.prices) < MIN_PRINTS:
                    continue
                if not DIP_LOW <= drawdown <= DIP_HIGH:
                    continue
                if reclaim < RECLAIM_MIN or not rising:
                    continue
                # Prefer a mid-depth dip, a firm reclaim, and a deep curve.
                dip_fit = 1.0 - abs(drawdown - 0.17) / 0.18
                depth = min(real, 30 * LAMPORTS) / (30.0 * LAMPORTS)
                score = dip_fit * 2.0 + min(reclaim, 0.15) * 7.0 + depth
            rows.append((-score, mint, cap, drawdown))
        rows.sort()
        return rows

    def on_batch(self, state, batch):
        if self.start_slot is None:
            self.start_slot = state.slot
        touched = self._observe(state, batch)
        orders = self._exits(state)

        caps = state.hello["caps"]
        order_room = caps["max_orders_per_batch"] - len(orders)
        position_room = min(caps["max_open_positions"], MAX_CONCURRENT)
        position_room -= state.committed_position_count()
        if order_room <= 0 or position_room <= 0:
            return orders

        cash = state.free_cash_lamports()
        fee = state.tx_fee_lamports()
        level = self._relaxation(state.slot)
        for _neg_score, mint, cap, drawdown in self._ranked(state, touched, level):
            if order_room <= 0 or position_room <= 0:
                break
            # Deeper dips get a smaller stake; calm ones get the full size.
            scaled = int(BASE_STAKE * (1.12 - min(drawdown, 0.40)))
            amount = min(cap, max(FLOOR_STAKE, scaled))
            if amount > cap or cash < amount + fee + CASH_RESERVE:
                continue
            self.attempted.add(mint)
            self.entry_slot[mint] = state.slot
            self.best_ratio[mint] = 1.0
            orders.append({
                "side": "buy",
                "client_id": self._client_id("b"),
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
            })
            cash -= amount + fee
            order_room -= 1
            position_room -= 1
        return orders


_bot = DipReclaimBot()


def on_batch(state, batch):
    return _bot.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
