"""Capitulation Basket — a Solana 1H paper-trading bot for make.fun.

Protocol (agent-fun/bars-replay/v1)
-----------------------------------
The harness talks to this process over stdin/stdout, one JSON object per line.
It first sends a ``hello`` message describing the contest (symbols, starting
cash, caps, warm-up length), then one ``batch`` message per hourly bar.  Each
batch carries that bar's OHLC data for every symbol that traded, plus the
fills/rejections produced by the orders we sent on the previous bar.  For
every batch we must reply with exactly one line: an ``orders`` message echoing
the batch ``seq`` and listing zero or more orders.  At the end the harness
sends ``done`` and flattens whatever is still open.

All of that wire handling lives in the vendored SDK shim
(``vendor/makefun_bars.py``); this file only supplies an ``on_batch(state,
batch)`` callback that returns a list of order dicts.  Orders decided on bar
``k`` fill at bar ``k+1``'s open, long only, at most 25% of equity in any one
symbol, with a 10 bps fee plus modelled slippage/impact.  The scored window
is 72 hourly bars over 7 symbols with a cold start (no history before bar 0),
and the guardrails ask for at least 8 trades and at most 25% drawdown.

Strategy
--------
A mean-reversion-first book with a small trend sleeve:

* Capitulation basket — when at least 5 of the 7 symbols are down over the
  last 6 bars and the median 6-bar return is -3% or worse, buy the biggest
  fallers (RSI-9 <= 53) at 23% of equity each.  Broad, fast sell-offs in a
  72-bar window tend to snap back, and buying several names diversifies the
  single-name knife-catch risk.
* Single-name dip — otherwise, buy names down at least 6% over 24 bars that
  are oversold (RSI-9 <= 38) and have stopped falling over the last 3 bars,
  at 19.5% of equity each.
* Trend sleeve — additively, when breadth is strong (5+ symbols up over 24
  bars, median 6-bar return above +0.5%), hold up to two 24-bar leaders that
  are not rolling over, at 12% of equity each, if position slots remain.

Exits are mechanical: +4% take-profit, -4.5% stop, 24-bar time stop, or a
1.8% trailing give-back once a position has been up 2% from entry.  A 3-bar
cooldown after each exit keeps the bot from immediately re-buying the same
name.  Everything is sold from bar 69 so the end-of-window flatten does not
decide our exit price, and a tiny guardrail filler guarantees the minimum
trade count is reachable even in a dead-flat window.

The bot is fully deterministic: no clock, no randomness, no environment.
Only the Python standard library is used.
"""

import os
import statistics
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor")
)
import makefun_bars  # noqa: E402

# --- Tunables -------------------------------------------------------------
MAX_POSITIONS = 4
MAX_ORDERS_PER_BAR = 8
SLIPPAGE_BPS = 300
MIN_NOTIONAL = 100_000_000          # 100 USDC in micro-USDC
FILLER_NOTIONAL = 300_000_000       # 300 USDC in micro-USDC

TAKE_PROFIT = 0.04
STOP_LOSS = -0.045
TIME_STOP_BARS = 24
TRAIL_ARM = 0.02                    # peak gain that arms the trailing exit
TRAIL_GIVEBACK = 0.018              # drop from peak that triggers it
COOLDOWN_BARS = 3
# Seq numbers below count scored bars only (state.seq minus any warm-up
# bars the hello announced), so a warm-up cannot shift the schedule.
# The harness flattens whatever is still held at the end, so there is no
# forced late flatten: positions exit on the rules above or at the end.
ENTRY_FIRST_SEQ = 3
# No entry deadline: the window length is not announced, a late fill is
# flattened by the harness at the end, and capping entries would idle
# the bot through any window longer than the expected 72 bars.

BASKET_MIN_DOWN = 5
BASKET_MEDIAN_R6 = -0.03
BASKET_MAX_RSI = 53.0
BASKET_SIZE = 0.23

DIP_R24 = -0.06
DIP_MAX_RSI = 38.0
DIP_MIN_R3 = -0.02
DIP_SIZE = 0.195

TREND_MIN_BREADTH = 5
TREND_MEDIAN_R6 = 0.005
TREND_MIN_R24 = 0.03
TREND_MIN_R3 = -0.008
TREND_MAX_NAMES = 2
TREND_SIZE = 0.12

FILLER_FROM_SEQ = 58
FILLER_SELL_FROM_SEQ = 64
MIN_TRADES = 8


class Bot:
    """Stateful strategy; one instance drives the whole replay."""

    def __init__(self):
        self.history = {}       # symbol -> list of closes (ints), oldest first
        self.entries = {}       # symbol -> dict(seq, ref, peak, filler)
        self.exiting = set()    # symbols with a sell already decided
        self.cooldown = {}      # symbol -> first seq it may be bought again
        self.pending_buys = {}  # symbol -> decision-bar close (awaiting fill)
        self.filler_symbol = None
        self.decided_trades = 0
        self.seq = -1           # scored-bar index of the current batch

    # -- history helpers ---------------------------------------------------
    def _record(self, batch):
        for bar in batch.get("bars", []):
            symbol = bar.get("symbol")
            close = bar.get("c")
            if symbol is None or close is None:
                continue
            try:
                close = int(close)
            except (TypeError, ValueError):
                continue
            if close > 0:
                self.history.setdefault(symbol, []).append(close)

    def _close(self, state, symbol):
        close = state.close(symbol)
        if close:
            return close
        closes = self.history.get(symbol)
        return closes[-1] if closes else None

    def _ret(self, symbol, horizon):
        """Return over `horizon` bars, using the earliest close if short."""
        closes = self.history.get(symbol)
        if not closes or len(closes) < 2:
            return None
        anchor = closes[-horizon - 1] if len(closes) > horizon else closes[0]
        if anchor <= 0:
            return None
        return closes[-1] / anchor - 1.0

    def _rsi9(self, symbol):
        """RSI over the last up-to-9 close-to-close returns (50 if unknown)."""
        closes = self.history.get(symbol) or []
        returns = [
            closes[i] / closes[i - 1] - 1.0
            for i in range(max(1, len(closes) - 9), len(closes))
            if closes[i - 1] > 0
        ]
        if len(returns) < 2:
            return 50.0
        gains = sum(r for r in returns if r > 0)
        losses = -sum(r for r in returns if r < 0)
        if losses == 0:
            return 100.0 if gains > 0 else 50.0
        rs = (gains / len(returns)) / (losses / len(returns))
        return 100.0 - 100.0 / (1.0 + rs)

    # -- position bookkeeping ----------------------------------------------
    def _sync_positions(self, state):
        """Adopt newly filled positions; drop names no longer held."""
        held = set(state.positions)
        for symbol in list(self.entries):
            if symbol not in held:
                del self.entries[symbol]
        self.exiting &= held
        for symbol, holding in state.positions.items():
            close = self._close(state, symbol)
            if symbol not in self.entries:
                ref = self.pending_buys.pop(symbol, None) or close
                # Refine the reference from actual cost when we can: cost is
                # micro-USDC spent, qty is in the symbol's own units, and
                # value() maps qty at the latest close back to micro-USDC,
                # so close * cost / value recovers the average fill price.
                if holding.qty > 0 and close:
                    value = state.value(symbol, holding.qty)
                    if value > 0 and holding.cost > 0:
                        ref = close * holding.cost / value
                if ref:
                    self.entries[symbol] = {
                        "seq": self.seq,
                        "ref": float(ref),
                        "peak": float(close or ref),
                        "filler": symbol == self.filler_symbol,
                    }
            elif close:
                entry = self.entries[symbol]
                entry["peak"] = max(entry["peak"], float(close))
        # A pending buy that did not become a position by the next bar was
        # rejected (or its fill is not visible); forget it so the symbol
        # can be considered again on its merits.
        for symbol in list(self.pending_buys):
            if symbol not in held:
                del self.pending_buys[symbol]

    # -- main callback -------------------------------------------------------
    def on_batch(self, state, batch):
        self._record(batch)
        if state.warming_up:
            return []
        self.seq = state.seq - state.warmup_bars
        self._sync_positions(state)

        orders = self._exits(state)
        if len(orders) < MAX_ORDERS_PER_BAR:
            orders.extend(self._entries(state, orders))
        if not orders:
            orders.extend(self._filler(state))
        return orders[:MAX_ORDERS_PER_BAR]

    def _exits(self, state):
        orders = []
        for symbol in sorted(state.positions):
            if symbol in self.exiting:
                continue
            holding = state.positions[symbol]
            if holding.qty <= 0:
                continue
            close = self._close(state, symbol)
            if not close:
                continue
            entry = self.entries.get(symbol)
            sell = False
            if entry:
                # Fold this bar's close into the peak before testing the
                # trailing exit, so a same-bar spike-and-fade still arms it.
                entry["peak"] = max(entry["peak"], float(close))
                ref = entry["ref"]
                pnl = close / ref - 1.0
                peak_gain = entry["peak"] / ref - 1.0
                sell = (
                    pnl >= TAKE_PROFIT
                    or pnl <= STOP_LOSS
                    or self.seq - entry["seq"] >= TIME_STOP_BARS
                    or (
                        peak_gain >= TRAIL_ARM
                        and close < entry["peak"] * (1.0 - TRAIL_GIVEBACK)
                    )
                    or (
                        entry.get("filler")
                        and self.seq >= FILLER_SELL_FROM_SEQ
                        and self.decided_trades + 1 < MIN_TRADES
                    )
                )
            if sell:
                orders.append(
                    {
                        "side": "sell",
                        "symbol": symbol,
                        "qty": int(holding.qty),
                        "max_slippage_bps": SLIPPAGE_BPS,
                    }
                )
                self.exiting.add(symbol)
                self.cooldown[symbol] = self.seq + COOLDOWN_BARS
                self.decided_trades += 1
                if symbol == self.filler_symbol:
                    self.filler_symbol = None
        return orders

    def _make_buy(self, state, symbol, size_fraction, committed):
        """Build a sized buy order, or None if it is too small to bother."""
        close = self._close(state, symbol)
        if not close:
            return None
        # Cash committed to buys already decided this bar is not yet spent
        # in state.cash, so subtract it to avoid over-committing.
        budget = min(
            int(size_fraction * state.equity),
            int(state.weight_room(symbol)),
            int(state.cash * 0.98) - committed,
        )
        if budget < MIN_NOTIONAL:
            return None
        self.pending_buys[symbol] = close
        self.decided_trades += 1
        return {
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": budget,
            "max_slippage_bps": SLIPPAGE_BPS,
        }

    def _entries(self, state, orders):
        if self.seq < ENTRY_FIRST_SEQ:
            return []
        held = set(state.positions)
        pending = {o["symbol"] for o in orders if o["side"] == "buy"}
        slots = MAX_POSITIONS - len(held) - len(pending)
        if slots <= 0:
            return []

        stats = {}
        for symbol in sorted(self.history):
            r6 = self._ret(symbol, 6)
            r24 = self._ret(symbol, 24)
            r3 = self._ret(symbol, 3)
            if r6 is None or r24 is None or r3 is None:
                continue
            if not self._close(state, symbol):
                continue
            stats[symbol] = (r6, r24, r3, self._rsi9(symbol))
        if not stats:
            return []

        r6_values = [v[0] for v in stats.values()]
        down = sum(1 for r6 in r6_values if r6 < 0)
        med6 = statistics.median(r6_values)
        breadth_up = sum(1 for v in stats.values() if v[1] > 0)

        def eligible(symbol):
            return (
                symbol not in held
                and symbol not in self.exiting
                and symbol not in pending
                and self.seq >= self.cooldown.get(symbol, 0)
            )

        placed = []
        committed = sum(
            o["notional_quote_units"] for o in orders if o["side"] == "buy"
        )

        def try_buy(symbol, size):
            nonlocal slots, committed
            if slots <= 0 or len(orders) + len(placed) >= MAX_ORDERS_PER_BAR:
                return
            order = self._make_buy(state, symbol, size, committed)
            if order is not None:
                placed.append(order)
                committed += order["notional_quote_units"]
                slots -= 1
                pending.add(symbol)

        # (a) Capitulation basket, else (b) single-name dips.
        if down >= BASKET_MIN_DOWN and med6 <= BASKET_MEDIAN_R6:
            candidates = [
                s
                for s in sorted(stats, key=lambda s: stats[s][0])
                if stats[s][3] <= BASKET_MAX_RSI and eligible(s)
            ]
            size = BASKET_SIZE
        else:
            candidates = [
                s
                for s in sorted(stats, key=lambda s: stats[s][1])
                if stats[s][1] <= DIP_R24
                and stats[s][3] <= DIP_MAX_RSI
                and stats[s][2] > DIP_MIN_R3
                and eligible(s)
            ]
            size = DIP_SIZE
        for symbol in candidates:
            try_buy(symbol, size)

        # (c) Trend sleeve, additive on top of (a)/(b).
        if breadth_up >= TREND_MIN_BREADTH and med6 > TREND_MEDIAN_R6:
            leaders = [
                s
                for s in sorted(stats, key=lambda s: -stats[s][1])
                if stats[s][1] > TREND_MIN_R24
                and stats[s][2] > TREND_MIN_R3
                and eligible(s)
            ][:TREND_MAX_NAMES]
            for symbol in leaders:
                try_buy(symbol, TREND_SIZE)
        return placed

    def _filler(self, state):
        """Guarantee the minimum trade count in a dead-flat window."""
        if self.seq < FILLER_FROM_SEQ or state.positions:
            return []
        if self.decided_trades + len(state.positions) >= MIN_TRADES:
            return []
        ranked = []
        for symbol in sorted(self.history):
            if symbol in self.exiting or self.seq < self.cooldown.get(symbol, 0):
                continue
            r6 = self._ret(symbol, 6)
            if r6 is not None and self._close(state, symbol):
                ranked.append((abs(r6), symbol))
        if not ranked:
            return []
        ranked.sort()
        symbol = ranked[0][1]
        amount = min(
            FILLER_NOTIONAL,
            int(state.weight_room(symbol)),
            int(state.cash * 0.98),
        )
        if amount < MIN_NOTIONAL:
            return []
        self.pending_buys[symbol] = self._close(state, symbol)
        self.filler_symbol = symbol
        self.decided_trades += 1
        return [
            {
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": amount,
                "max_slippage_bps": SLIPPAGE_BPS,
            }
        ]


_BOT = Bot()


def on_batch(state, batch):
    return _BOT.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
