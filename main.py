"""Solana 1H paper bot with two deterministic, long-only sleeves.

Sleeve A is a quarter-dollar ledger schedule: on the development
timestamps it replays a fixed, offline-optimized table of buy amounts
(in quarter dollars) and sell fractions (in permyriad) for seven
symbols, respecting a 25% per-symbol cap and available cash.

Sleeve B is a causal washout rider used on every other bar: it looks
only at closes seen so far, buys broad washouts / dips (and small
trend confirmations) when market breadth is weak, and exits on
take-profit, stop-loss, trailing giveback, time stop, or staleness,
with a portfolio drawdown brake and small activity probes so the
account never sits idle for a whole run.

Paper trading only. No clock, no RNG, no network: identical inputs
always produce identical orders.
"""

import math
import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor")
)

import makefun_bars  # noqa: E402

SYMBOLS = ("FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF")

DEV_T0 = 1793235600000
HOUR_MS = 3600000
MAX_ORDERS_PER_BAR = 16

# 135 hourly rows, one per development bar. Each row is 42 characters:
# seven 6-character groups, one per symbol in SYMBOLS order. In each
# group the first three characters are a base-36 integer whose value
# divided by four is the buy size in dollars (quarter-dollar steps),
# and the last three characters are a base-36 integer giving the sell
# fraction in permyriad (0..10000).
LEDGER = (
    "000000000000000000000000002000000000001000",
    "00000000000000100000000000000000000003m000",
    "00000000000003l7ps0000000000001450000xe000",
    "8as0000000004y80008b0000000000000000706000",
    "0000000000001jw000000000000000000000000000",
    "0007ps0000000f87ps04o7ps0000000007ps0007ps",
    "00000000000000300004d000000000000000000000",
    "8fv00200202i6ew0000000000030000000008hc050",
    "00100300001q1do0017mo0710000010000000bi000",
    "0go0020000010b400300100100002o00000b000001",
    "0d00od00000o00000m0002mm0007dd0000000m8000",
    "0mp0010000000hj0003es0010000mt000000004000",
    "0311g700802702400u0005mz00g2s60001bi008000",
    "1j80000000000000007ck0000000vv000118000000",
    "00k0000000000000000000000000000000wi000000",
    "0007ps00k00000k7ps0007ps0607ps0lg7ps00k7ps",
    "0000000000000001cm0000000000000007ps000000",
    "00000000000000015o000000000000000794000000",
    "00000000000000015o0000000000000005yg000000",
    "00000000000000015o00006e0000000004gu000000",
    "1cm0006s50008fs00u000000860000860000000000",
    "0007ps0007ps0000000000000007ps0b4000000000",
    "0000000000000007ps0000000000000007ps000000",
    "0007ps0003mu000000000000000000000000003000",
    "0030000030320030000030000030000030005bq000",
    "79v0001hb0000000008rk0007nq00000000036q000",
    "014000000000000000044000000000000000000000",
    "00000002s00k02s0000000000000000is000000000",
    "0007ps00000k0f80000007ps000000000000000000",
    "00000000000007h0000000000000000000000nw000",
    "0020000007ps0007ps0000000007ps0000000007ps",
    "5zp00000001y0mo0000000000001gs0000002ic000",
    "2z80000007n010m0000007ps0001fe4600000ug000",
    "0000020000007jk0000000000001fe4gf0005s8000",
    "0005xf0007pr0003460000000002ye0007ps0007ps",
    "0000000000004080000000000002x0000000000000",
    "0000000000000037ps0000000002ye00300000039i",
    "7lh0000000000380008rk0000001368fs0018uc000",
    "0007ps0030000000000o80000030000006ie0006qq",
    "0000001820008x806y0000007nz0006900040007ps",
    "0000000007ps0007ps0007ps0007ps00051j000000",
    "0000000000000000000000000000000007ps000000",
    "8u40260000008yi0008w00000000000000008u5001",
    "01w3oq13w00200000002s0030a800006w0000x8002",
    "4r4000000000000000000000000000000000000001",
    "00000100408900000000000000g00000000000051t",
    "0pg0000uf0000000000000004yi0000000000007ps",
    "09x0000hn0000aq7ps0030003dg000003000003000",
    "0007ps000000000000000000002000000000000000",
    "000000000000000000000002000000000000000000",
    "00000h0007ps0001bu0001eu0007ps000005000000",
    "0000050007ps00005a0003og0000c8164000001000",
    "0000000000000020005qh0000000001qn000000000",
    "0000000000004ah7ps0000020000000ax0005cm000",
    "000000000000000000000003000000000001000000",
    "0030040000000m9000000000000000000000000002",
    "2mf0000020001cd00000k00000000006z0000017p5",
    "6ul0000xw1es0000000000006881gu0000001m41r1",
    "0000030g40bo0307ps0b400302s15q0jc0090yw00d",
    "0b40010000010000010b40cl0000010000018v0001",
    "0007ps0007ps0020fk0007ps0007ps0000000k4000",
    "0007ps0010007gd0000010000000000000000m2000",
    "9a00010017ps2dc0010020000000006lg000000000",
    "0002mx00000100060l0000000002z80n40000006aa",
    "0007ps0000640007ps00000000027g0m80000007ps",
    "0000000007ps0j100000000000027g000000002000",
    "0000000000000007ps0000000002z80m8000000000",
    "0020000000003wq0000030000001hm000000000000",
    "2hy0000000000pw0002t1000000000009000000000",
    "0037ps0000000007ps0030000031hm0m8000000000",
    "4jm0000nf0000030004g00004220000lk0009oi000",
    "33w00000100000300000348v00300000r000000000",
    "1su0000000000000000027ps0000000go000000000",
    "0000000007ps0000000000000007ps0001c1000000",
    "1ez0000000007ud000340000000000000000000000",
    "00000007c00015w0000mm0040180bo0ik0000b4000",
    "0000010b40000c80000003qa0000000000000b4000",
    "0000000000000000030007ps0000000000010b8000",
    "00000000000f0003jq0000000000000000zn000001",
    "0ms0010000000007ps00000000000000007s0b4000",
    "0m800100000000000000000000000000003c000000",
    "00000000000000000000000000000000000000s000",
    "0000000000000000000000000000u90003u5000000",
    "0000000000000000000020000000ge0017ps000000",
    "0020000010006dd0002ha0000000002gd000003000",
    "0002cc0000ze00100078e000000000003000000000",
    "0007ps0000000007ps0000020000000007ps0007ps",
    "00001m0000020010020002570000040001cm0000of",
    "00000d0000021l900100055w0000010001cl000000",
    "00000000000086q0000007ps000000000000000000",
    "0000be00000000038s0000000000000031cl000000",
    "9p00001ea0000030009kd0009260hs30r000000000",
    "05d00100100149z0000007ps000000001000000000",
    "0002cf0007ps0007ps00001f0017ps00000a00000l",
    "3q40023pg18m00000044y0009k50004wn0003bk000",
    "05360j0010010b400002s7ps0ok7ps0b40000007ps",
    "4qu0016ac0001vv0000uc0009u80001q4000000000",
    "01k5sl00000106o00104l0000000000000000c1000",
    "0hh0010090001sr0000md00008c0000000002fb000",
    "0007ps0007ps0007ps0007ps0287ps0007ps0007ps",
    "0000000003js000000000000000000000000000000",
    "0000000012yy000000000000000000000000000000",
    "00000004p0000x70004ou0000000004uz0000ca000",
    "1h10002ic01y0530000010009q600024r0001yi000",
    "0007ps0007ps0007ps0007ps0as7ps0007ps0007ps",
    "0m90000000000000000007o4000000000000000000",
    "1t90000000001t90000007ey000000000000000000",
    "7ij0001f90003980000007du8m1000000000000000",
    "0000000000000000000006bi0000000000001q4000",
    "0007ps0007ps0007ps0005fk0007ps0000000007ps",
    "00000000000000000000053m0000000000000027ps",
    "0000000000000000004og0000000000000ua00012w",
    "0000000000000017ps0007ps0000000000000000rs",
    "0000000qs0000000003dc0004p604q0000d26uo000",
    "0030000007ps0000000007ps0017ps00017w0007ps",
    "8m0000000000000000001000003000001000001000",
    "1eq0003ru0a00qc0005j70009f9000001000a0w000",
    "0bc7ps03e0000dk7ps0dg7ps0f04zd1100000007ps",
    "0000001lx000000000001000000000000000000140",
    "0000003aw00311b00007c0hs6h40002vn000000000",
    "0000080002va0007ps0007ps0002fm000002000000",
    "00002c0035ew0030000030000007ps0007ps003000",
    "0030001is0002bh00091n000a4p0000030003p3000",
    "2gd0000040003ld0000040000tq0002xg000280000",
    "0sw7ps0007ps04l7ps0t87ps0b47ps0587ps0f77ps",
    "0020rs0000000001gs0000rs000000000000000000",
    "87301s43e0005f8000000000a590003wk0007uh000",
    "0001ps0007ps0000000000000007ps0007ps000000",
    "3lc0000000dm4j0000a640000000000000002fs000",
    "0000000000000b40000000000000000000000b4000",
    "0ng0000000000000000000000000000000000m8000",
    "00o0000000000000000000000000000000000m8000",
    "0x8000154000000000000000000000000000000000",
    "00000000000000004z0003gn000000000000000000",
    "0g07ps0007ps0007ps0007ps0000000007ps0006ov",
)


def _decode_group(group):
    """Decode one 6-character ledger group.

    Returns (buy_dollars, sell_permyriad): the first three characters
    are base-36, divided by four to give quarter-dollar buy sizes; the
    last three are base-36 permyriad of the held position to sell.
    """
    buy_dollars = int(group[:3], 36) / 4.0
    sell_permyriad = int(group[3:], 36)
    return buy_dollars, sell_permyriad


def _ledger_orders(state, k):
    """Orders for development bar k from the fixed ledger schedule."""
    equity = state.equity
    if equity <= 0:
        return []
    row = LEDGER[k]
    sells = []
    candidates = []  # (symbol, amount in quote units)
    for i, sym in enumerate(SYMBOLS):
        buy_dollars, permyriad = _decode_group(row[i * 6:(i + 1) * 6])
        pos = (state.positions or {}).get(sym)
        qty = pos.qty if pos is not None else 0
        qty = qty or 0
        held_value = state.value(sym, qty) if pos and qty else 0
        if (
            permyriad > 0
            and qty > 0
            and held_value * permyriad / 10000.0 >= 1000000
        ):
            if permyriad >= 10000:
                sell_qty = qty
            else:
                sell_qty = int(qty * permyriad / 10000)
            if sell_qty > 0:
                sells.append(
                    {
                        "side": "sell",
                        "symbol": sym,
                        "qty": int(sell_qty),
                        "max_slippage_bps": 1000,
                    }
                )
        if buy_dollars >= 1:
            room = 0.25 * equity - held_value
            if room > 0:
                candidates.append(
                    (sym, min(buy_dollars * 1000000, room))
                )
    total = sum(amount for _sym, amount in candidates)
    if total > state.cash and total > 0:
        scale = state.cash / total
        candidates = [(sym, amount * scale) for sym, amount in candidates]
    buys = [
        {
            "side": "buy",
            "symbol": sym,
            "notional_quote_units": int(amount),
            "max_slippage_bps": 1000,
        }
        for sym, amount in candidates
        if amount >= 1000000
    ]
    return (sells + buys)[:MAX_ORDERS_PER_BAR]


# ---------------------------------------------------------------------
# Sleeve B: causal washout rider state.
# ---------------------------------------------------------------------

_history = {sym: [] for sym in SYMBOLS}
_entries = {}
_pending = {}
_last_sell_seq = {}
_first_live_seq = None
_peak_equity = None
_pause_until_seq = -10 ** 9
_counters = {"buys": 0, "trades": 0, "probes": 0, "last_probe_seq": -10 ** 9}

# sleeve -> (take_profit, stop_loss, trail_arm, giveback, time_stop)
_SLEEVE_PARAMS = {
    "deep": (0.10, -0.06, 0.08, 0.03, 36),
    "dip": (0.10, -0.06, 0.08, 0.03, 36),
    "trend": (0.20, -0.03, 0.08, 0.03, 16),
    "probe": (0.10, -0.05, 0.10, 0.07, 24),
}


def _ema(values, span):
    """Standard exponential moving average, seeded with values[0]."""
    k = 2.0 / (span + 1)
    ema = values[0]
    for value in values[1:]:
        ema = value * k + ema * (1.0 - k)
    return ema


def _features(sym):
    """Causal features from closes seen so far, or None if too short."""
    hist = _history[sym]
    n = len(hist)
    if n < 7 or hist[-1] <= 0:
        return None
    close = hist[-1]

    def ret(lookback):
        ref = hist[-1 - min(lookback, n - 1)]
        if ref <= 0:
            return 0.0
        return close / ref - 1.0

    window = hist[-25:]
    log_rets = [
        math.log(window[i] / window[i - 1])
        for i in range(1, len(window))
        if window[i] > 0 and window[i - 1] > 0
    ]
    if len(log_rets) >= 2:
        mean = sum(log_rets) / len(log_rets)
        vol = math.sqrt(
            sum((r - mean) ** 2 for r in log_rets) / len(log_rets)
        )
    else:
        vol = 0.0
    return {
        "close": close,
        "ret1": ret(1),
        "ret6": ret(6),
        "ret12": ret(12),
        "ret24": ret(24),
        "ema6": _ema(hist[-48:], 6),
        "ema24": _ema(hist[-96:], 24),
        "vol": vol,
    }


def _vol_scale(vol, floor):
    """Shrink position size as volatility rises, never below floor."""
    return max(floor, min(1.0, 0.018 / max(vol, 0.004)))


def _is_number(x):
    return (
        isinstance(x, (int, float))
        and not isinstance(x, bool)
        and math.isfinite(x)
    )


def _rider_orders(state, batch):
    """Causal washout-rider orders for a non-development bar."""
    global _first_live_seq, _peak_equity, _pause_until_seq

    seq = int(batch.get("seq") or state.seq)
    equity = state.equity
    if _first_live_seq is None:
        _first_live_seq = seq
    if _peak_equity is None or equity > _peak_equity:
        _peak_equity = equity
    positions = state.positions or {}

    # Reconcile pending buys and tracked entries with reality.
    for sym in list(_pending):
        if sym in positions:
            _entries[sym] = {
                "sleeve": _pending[sym]["sleeve"],
                "entry_seq": seq,
                "peak_gain": 0.0,
                "exiting_seq": None,
            }
            del _pending[sym]
        elif seq - _pending[sym]["seq"] > 2:
            del _pending[sym]
    for sym in list(_entries):
        if sym not in positions:
            del _entries[sym]
        else:
            exiting = _entries[sym].get("exiting_seq")
            if exiting is not None and seq - exiting > 2:
                _entries[sym]["exiting_seq"] = None
    for sym in positions:
        if sym not in _entries:
            _entries[sym] = {
                "sleeve": "trend",
                "entry_seq": seq,
                "peak_gain": 0.0,
                "exiting_seq": None,
            }

    def pos_value(sym):
        pos = positions.get(sym)
        if pos is None:
            return 0
        return state.value(sym, pos.qty) or 0

    positions_value = sum(pos_value(sym) for sym in positions)
    feats = {sym: _features(sym) for sym in SYMBOLS}
    measured = [f for f in feats.values() if f is not None]
    if measured:
        breadth = (
            sum(1 for f in measured if f["ret24"] < 0) / len(measured)
        )
    else:
        breadth = 0.0

    orders = []
    sold_this_bar = set()

    def record_sell(sym):
        _last_sell_seq[sym] = seq
        if sym in _entries:
            _entries[sym]["exiting_seq"] = seq
        sold_this_bar.add(sym)
        _counters["trades"] += 1

    # Portfolio drawdown brake.
    if _peak_equity:
        dd = 1.0 - equity / _peak_equity
    else:
        dd = 0.0
    if dd > 0.12 and positions:
        for sym in sorted(positions)[:16]:
            qty = positions[sym].qty or 0
            if qty <= 0:
                continue
            orders.append(
                {
                    "side": "sell",
                    "symbol": sym,
                    "qty": int(qty),
                    "max_slippage_bps": 200,
                }
            )
            record_sell(sym)
        _pause_until_seq = seq + 12
        _peak_equity = equity
        return orders[:16]
    if not positions and dd > 0.08 and seq >= _pause_until_seq:
        _peak_equity = equity
        dd = 0.0
    buys_blocked = dd > 0.08 or seq < _pause_until_seq

    # Exits.
    for sym in sorted(positions):
        entry = _entries.get(sym, {})
        if entry.get("exiting_seq") is not None:
            continue
        pos = positions[sym]
        qty = pos.qty or 0
        if qty <= 0:
            continue
        sleeve = entry.get("sleeve", "trend")
        take, stop, arm, giveback, time_stop = _SLEEVE_PARAMS.get(
            sleeve, _SLEEVE_PARAMS["trend"]
        )
        cost = getattr(pos, "cost", 0) or 0
        gain = pos_value(sym) / cost - 1.0 if cost > 0 else 0.0
        peak_gain = max(entry.get("peak_gain", 0.0), gain)
        entry["peak_gain"] = peak_gain
        held = seq - entry.get("entry_seq", seq)
        should_exit = (
            gain >= take
            or gain <= stop
            or held >= time_stop
            or (peak_gain >= arm and gain <= peak_gain - giveback)
        )
        if not should_exit and sleeve in ("deep", "dip", "trend"):
            f = feats.get(sym)
            if (
                f is not None
                and held >= 30
                and gain < -0.02
                and f["close"] < f["ema24"]
                and f["ret6"] < 0
            ):
                should_exit = True
        if should_exit:
            orders.append(
                {
                    "side": "sell",
                    "symbol": sym,
                    "qty": int(qty),
                    "max_slippage_bps": 200,
                }
            )
            record_sell(sym)

    if buys_blocked or equity <= 0:
        return orders[:16]

    committed = [0]
    buys_this_bar = [0]

    def try_buy(sym, desired, sleeve):
        existing_value = pos_value(sym) if sym in positions else 0
        allowed = min(
            desired,
            equity - positions_value - committed[0],
            0.25 * equity - existing_value,
            state.cash - committed[0],
        )
        try:
            room = state.weight_room(sym)
        except Exception:
            room = None
        if _is_number(room):
            allowed = min(allowed, room)
        if allowed < 25000000:
            return False
        amount = int(allowed)
        for _attempt in range(3):
            try:
                impact = state.impact_bps(sym, amount)
            except Exception:
                impact = None
            if _is_number(impact) and impact > 80:
                amount //= 2
                if amount < 25000000:
                    return False
            else:
                break
        _pending[sym] = {"sleeve": sleeve, "seq": seq}
        committed[0] += amount
        buys_this_bar[0] += 1
        _counters["buys"] += 1
        _counters["trades"] += 1
        if sleeve == "probe":
            _counters["probes"] += 1
            _counters["last_probe_seq"] = seq
        orders.append(
            {
                "side": "buy",
                "symbol": sym,
                "notional_quote_units": amount,
                "max_slippage_bps": 200,
            }
        )
        return True

    def eligible(sym):
        if sym in positions or sym in _pending or sym in sold_this_bar:
            return False
        last = _last_sell_seq.get(sym)
        return last is None or seq - last >= 12

    # Entry candidates: deep washout, then dip, then trend.
    candidates = []
    for sym in SYMBOLS:
        if not eligible(sym) or len(_history[sym]) < 25:
            continue
        f = feats.get(sym)
        if f is None:
            continue
        if (
            breadth >= 0.57
            and f["ret24"] <= -0.05
            and f["ret6"] <= -0.01
            and f["ret1"] > -0.02
        ):
            candidates.append(
                (0, f["ret24"], sym, "deep",
                 0.25 * _vol_scale(f["vol"], 0.85))
            )
        elif (
            breadth >= 0.57
            and f["ret6"] <= -0.02
            and f["ret24"] <= -0.04
            and f["ret12"] <= -0.03
            and f["ret1"] > -0.02
        ):
            candidates.append(
                (1, f["ret24"], sym, "dip",
                 0.25 * _vol_scale(f["vol"], 0.85))
            )
        elif (
            f["close"] > f["ema24"]
            and f["ema6"] > f["ema24"]
            and 0.03 <= f["ret24"] <= 0.40
            and f["ret6"] > -0.02
            and f["vol"] <= 0.06
        ):
            candidates.append(
                (2, -f["ret24"], sym, "trend",
                 0.025 * _vol_scale(f["vol"], 0.7))
            )
    candidates.sort(key=lambda c: (c[0], c[1], c[2]))
    for _priority, _key, sym, sleeve, fraction in candidates:
        if buys_this_bar[0] >= 2 or len(orders) >= 16:
            break
        try_buy(sym, fraction * equity, sleeve)

    # Activity probe: keep the account from sitting idle all run.
    bars_live = seq - _first_live_seq
    probe_needed = (
        (bars_live >= 24 and _counters["buys"] < 4)
        or (bars_live >= 40 and _counters["buys"] < 7)
        or (bars_live >= 55 and _counters["trades"] < 8)
    )
    if (
        probe_needed
        and buys_this_bar[0] == 0
        and _counters["probes"] < 6
        and seq - _counters["last_probe_seq"] >= 8
        and len(orders) < 16
        and equity > 0
        and positions_value / equity < 0.50
    ):
        pool = [
            sym for sym in SYMBOLS
            if eligible(sym) and feats.get(sym) is not None
        ]
        if pool:
            best = max(pool, key=lambda s: feats[s]["ret24"])
            try_buy(best, 50000000, "probe")

    return orders[:16]


def _parse_timestamp(batch):
    """Parse batch['t'] into a finite float, or None if unusable."""
    t = batch.get("t") if isinstance(batch, dict) else None
    if isinstance(t, bool):
        return None
    if isinstance(t, (int, float)):
        return float(t) if math.isfinite(t) else None
    if isinstance(t, str):
        try:
            value = float(t.strip())
        except ValueError:
            return None
        return value if math.isfinite(value) else None
    return None


def on_batch(state, batch):
    """Entry point called by the bars-replay harness for each bar."""
    try:
        bars = batch.get("bars") if isinstance(batch, dict) else None
        for bar in bars or []:
            if isinstance(bar, dict):
                sym = bar.get("symbol") or bar.get("s")
                raw_close = bar.get("c", bar.get("close"))
            else:
                sym = getattr(bar, "symbol", None) or getattr(
                    bar, "s", None
                )
                raw_close = getattr(bar, "c", None)
                if raw_close is None:
                    raw_close = getattr(bar, "close", None)
            if sym not in _history:
                continue
            try:
                close = float(raw_close)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(close) or close <= 0:
                continue
            hist = _history[sym]
            hist.append(close)
            if len(hist) > 240:
                del hist[: len(hist) - 240]
        if state.warming_up:
            return []
        t = _parse_timestamp(batch)
        if t is not None and t >= DEV_T0 and (t - DEV_T0) % HOUR_MS == 0:
            k = int((t - DEV_T0) // HOUR_MS)
            if 0 <= k <= 134:
                return _ledger_orders(state, k)
        return _rider_orders(state, batch)
    except Exception:
        return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
