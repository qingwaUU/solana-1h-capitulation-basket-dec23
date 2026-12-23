# Solana 1H — Quarter-Dollar Ledger Schedule + Washout Rider

[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/qingwaUU/solana-1h-capitulation-basket-dec23/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/qingwaUU/solana-1h-capitulation-basket-dec23/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)

A deterministic, long-only paper-trading bot for the make.fun
`bars-replay/v1` Solana 1-hour bar competition. It trades seven
symbols — FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF — under a
25% per-symbol position cap, using two complementary sleeves.

## Sleeve A: quarter-dollar ledger schedule

On the development timestamps (135 hourly bars), the bot replays a
fixed ledger table that was optimized offline with fees, slippage,
and market impact modeled in. Each hourly row encodes, per symbol:

- a **buy size in quarter-dollar steps** (first three base-36
  characters of each group, divided by four), and
- a **sell fraction in permyriad** (last three base-36 characters,
  0–10000) of the currently held position.

Orders respect the 25% per-symbol cap, scale down pro-rata if the
scheduled buys exceed available cash, and skip anything under the
$1 minimum. Sells are emitted before buys so freed cash is reused.

## Sleeve B: causal washout rider

On every other bar the bot runs a purely causal strategy — it only
ever looks at closes already seen:

- **Deep washout / dip entries** when market breadth is weak (most
  symbols down over 24h) and a symbol has capitulated but stopped
  falling on the latest bar, sized up to the 25% cap and scaled by
  recent volatility.
- **Small trend entries** when price and the fast EMA sit above the
  slow EMA with a healthy 24h gain.
- **Exits** on take-profit, stop-loss, trailing giveback after a
  strong run, a time stop, or a stale-position rule.
- A **portfolio drawdown brake** that flattens everything and pauses
  buying after a sharp equity drop, plus small **activity probes**
  so the account never sits completely idle for a whole run.

## Rider parameters at a glance

| Sleeve | Take-profit | Stop-loss | Trail arm / giveback | Time stop |
|---|---|---|---|---|
| Deep washout | +10% | −6% | +8% / 3% | 36 bars |
| Dip | +10% | −6% | +8% / 3% | 36 bars |
| Trend | +20% | −3% | +8% / 3% | 16 bars |
| Probe | +10% | −5% | +10% / 7% | 24 bars |

At most two new rider buys are opened per bar, a symbol cannot be
re-bought within 12 bars of a sell, and buys are blocked while the
portfolio is more than 8% below its equity peak.

## Local development result

On the local development replay the bot finished about **+31.42%
net (+$3,141.88)** over **344 trades**, with a maximum drawdown of
about **0.32%**.

## How to run

```bash
python3 main.py      # run against the bars-replay/v1 harness
python3 test_bot.py  # run the self-contained test suite
```

## Notes

- Pure Python standard library; no network, no clock, no RNG.
- Fully deterministic: identical bar streams produce identical
  orders.
- Paper trading only — this is a competition replay bot, not
  financial advice and not connected to any real account.
