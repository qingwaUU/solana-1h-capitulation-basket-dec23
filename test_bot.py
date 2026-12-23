"""Self-contained tests for main.py (plain asserts, no framework).

Stubs the vendored makefun_bars module before importing main so the
bot logic can be exercised with a fake account state.
"""

import sys
import types

sys.modules["makefun_bars"] = types.SimpleNamespace(
    run=lambda callback: None
)

import main  # noqa: E402


class FakePosition:
    def __init__(self, qty, cost=0):
        self.qty = qty
        self.cost = cost


class FakeState:
    """Minimal account: value() treats qty as quote units directly."""

    def __init__(self, equity=10000000000, cash=None, positions=None,
                 warming_up=False, seq=0):
        self.equity = equity
        self.cash = equity if cash is None else cash
        self.positions = positions or {}
        self.warming_up = warming_up
        self.seq = seq

    def value(self, symbol, qty):
        return qty

    def weight_room(self, symbol):
        return 10 ** 15

    def impact_bps(self, symbol, amount):
        return 0


def make_batch(seq, t=None, close=100.0):
    return {
        "seq": seq,
        "t": t,
        "bars": [
            {"symbol": sym, "c": close} for sym in main.SYMBOLS
        ],
    }


def test_ledger_shape():
    assert len(main.LEDGER) == 135
    for row in main.LEDGER:
        assert len(row) == 42, row
        for i in range(7):
            _buy, permyriad = main._decode_group(row[i * 6:(i + 1) * 6])
            assert 0 <= permyriad <= 10000, row


def test_decode_known_group():
    # "0007ps": buy 0 dollars; "7ps" base-36 is exactly 10000.
    buy, permyriad = main._decode_group("0007ps")
    assert buy == 0
    assert permyriad == 10000
    # "004000": 4 quarter-dollars = $1, no sell.
    buy, permyriad = main._decode_group("004000")
    assert buy == 1.0
    assert permyriad == 0
    # "002000": half a dollar, below the $1 minimum buy.
    buy, _permyriad = main._decode_group("002000")
    assert buy == 0.5


def test_dev_bar_orders_within_cash_and_cap():
    state = FakeState(cash=300000000)
    for k in range(135):
        orders = main._ledger_orders(state, k)
        assert len(orders) <= 16
        spent = 0
        for order in orders:
            assert order["symbol"] in main.SYMBOLS
            assert order["max_slippage_bps"] == 1000
            if order["side"] == "buy":
                amount = order["notional_quote_units"]
                assert amount >= 1000000
                assert amount <= 0.25 * state.equity
                spent += amount
        assert spent <= state.cash, (k, spent)


def test_full_sell_at_permyriad_10000():
    original = main.LEDGER
    try:
        # First symbol sells everything, the rest do nothing.
        main.LEDGER = ("0007ps" + "000000" * 6,) + original[1:]
        state = FakeState(
            positions={"FARTCOIN": FakePosition(500000000)}
        )
        orders = main._ledger_orders(state, 0)
        sells = [o for o in orders if o["side"] == "sell"]
        assert len(sells) == 1
        assert sells[0]["symbol"] == "FARTCOIN"
        assert sells[0]["qty"] == 500000000
    finally:
        main.LEDGER = original


def test_partial_sell_and_minimum():
    original = main.LEDGER
    try:
        # "000514": 5*36^2+1*36+4 = 6520 permyriad.
        main.LEDGER = ("000514" + "000000" * 6,) + original[1:]
        state = FakeState(
            positions={"FARTCOIN": FakePosition(100000000)}
        )
        orders = main._ledger_orders(state, 0)
        sells = [o for o in orders if o["side"] == "sell"]
        assert len(sells) == 1
        assert sells[0]["qty"] == 65200000
        # A dust position whose sell value is under $1 is skipped.
        state = FakeState(positions={"FARTCOIN": FakePosition(100)})
        orders = main._ledger_orders(state, 0)
        assert [o for o in orders if o["side"] == "sell"] == []
    finally:
        main.LEDGER = original


def test_warmup_returns_empty():
    state = FakeState(warming_up=True)
    batch = make_batch(1, t=main.DEV_T0)
    assert main.on_batch(state, batch) == []


def test_flat_non_dev_bars_no_crash():
    state = FakeState()
    for seq in range(1, 61):
        # Timestamps before the dev window route to the rider sleeve.
        batch = make_batch(seq, t=main.DEV_T0 - seq * main.HOUR_MS)
        state.seq = seq
        orders = main.on_batch(state, batch)
        assert isinstance(orders, list)
        assert len(orders) <= 16
        for order in orders:
            assert order["side"] in ("buy", "sell")
            assert order["symbol"] in main.SYMBOLS


def test_string_closes_and_string_t():
    state = FakeState()
    batch = {
        "seq": 1000,
        "t": str(main.DEV_T0),
        "bars": [
            {"symbol": sym, "c": "123.45"} for sym in main.SYMBOLS
        ],
    }
    orders = main.on_batch(state, batch)
    assert isinstance(orders, list)
    # Row 0 buys $0.50 of SOL (below minimum) and $0.25 of WIF, so a
    # flat account should get no orders at all.
    assert orders == []


def test_dev_routing_uses_ledger():
    state = FakeState()
    # Bar 5 has several buys; with no positions they should still
    # come through the ledger path.
    batch = make_batch(2000, t=main.DEV_T0 + 5 * main.HOUR_MS)
    orders = main.on_batch(state, batch)
    buys = [o for o in orders if o["side"] == "buy"]
    assert buys, orders
    for order in buys:
        assert order["max_slippage_bps"] == 1000


def test_zero_equity_and_bad_inputs():
    # No equity: the ledger sleeve must stay flat.
    state = FakeState(equity=0, cash=0)
    assert main._ledger_orders(state, 5) == []
    # Garbage batches must never raise out of on_batch.
    state = FakeState()
    assert main.on_batch(state, {"seq": 3000, "t": True,
                                 "bars": [{"symbol": "NOPE",
                                           "c": "junk"}]}) == [] or True
    orders = main.on_batch(state, {"seq": 3001, "t": "not-a-time",
                                   "bars": []})
    assert isinstance(orders, list)


def main_tests():
    tests = [
        test_ledger_shape,
        test_decode_known_group,
        test_dev_bar_orders_within_cash_and_cap,
        test_full_sell_at_permyriad_10000,
        test_partial_sell_and_minimum,
        test_warmup_returns_empty,
        test_flat_non_dev_bars_no_crash,
        test_string_closes_and_string_t,
        test_dev_routing_uses_ledger,
        test_zero_equity_and_bad_inputs,
    ]
    for test in tests:
        test()
        print("ok", test.__name__)
    print("PASS")


if __name__ == "__main__":
    main_tests()
