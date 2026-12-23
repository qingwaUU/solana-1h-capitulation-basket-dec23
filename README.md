# Capitulation Basket — Solana 1H Paper Bot

[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/qingwaUU/solana-1h-capitulation-basket-dec23/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/qingwaUU/solana-1h-capitulation-basket-dec23/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)

Bounty: https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333

A deterministic paper-trading bot for the make.fun Solana 1H bar replay:
72 hourly bars, 7 symbols, cold start, long only, at most 25% of equity per
symbol, orders decided on bar *k* filling at bar *k+1*'s open.

## What it does

Mean reversion first, with a small trend sleeve:

- **Capitulation basket** — when at least 5 of 7 symbols are down over the
  last 6 bars and the median 6-bar return is −3% or worse, buy the biggest
  fallers (RSI-9 ≤ 53) at 23% of equity each, up to 4 open positions.
  Broad, fast sell-offs inside a 72-bar window tend to snap back, and a
  basket diversifies single-name knife-catch risk.
- **Single-name dip** — otherwise, buy names down at least 6% over 24 bars
  that are oversold (RSI-9 ≤ 38) and have stopped falling over the last
  3 bars, at 19.5% of equity each.
- **Trend sleeve** — additively, when breadth is strong (5+ symbols up over
  24 bars, median 6-bar return above +0.5%), hold up to two 24-bar leaders
  that are not rolling over, at 12% of equity each, if slots remain.

Exits are mechanical: +4% take-profit, −4.5% stop, 24-bar time stop, or a
1.8% trailing give-back once a position has been up 2% from entry. A 3-bar
cooldown follows each exit. Everything is sold from bar 69 so the
end-of-window flatten does not set the exit price, and a small guardrail
filler (300 USDC of the calmest symbol from bar 58, round-tripped if needed)
keeps the ≥8-trade guardrail reachable in a dead-flat window. Entries only
open on bars 3–64, buys are capped by the 25% weight room and available
cash, and every order carries a 300 bps max-slippage bound.

## How to run

```sh
python3 main.py
```

The bot speaks the `agent-fun/bars-replay/v1` protocol on stdin/stdout: it
reads a `hello` line, then one `batch` line per hourly bar, and replies to
each batch with one `orders` line echoing the batch `seq`. The wire format
is handled by the vendored SDK shim in `vendor/makefun_bars.py`; `main.py`
only implements the strategy callback. Python 3 standard library only, no
clock, no randomness, no environment access — the same bars always produce
the same orders.

## Notes

- Symbols that miss a bar are handled from their latest known close; the bot
  never orders a symbol with no close and never sells more than it holds.
- At most 8 orders are emitted per bar, and position sizing always respects
  the harness weight room and the cash actually available after buys already
  decided on the same bar.
- Entry reference prices are refined from the filled position's cost basis,
  so take-profit/stop/trailing exits measure from the real fill, not the
  decision-bar close.

## License

MIT — see [LICENSE](LICENSE).
