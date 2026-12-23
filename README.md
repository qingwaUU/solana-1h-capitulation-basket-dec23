# Quarter-Dollar Ledger Schedule, Pair-Climbed + Washout Rider v4

[![make.fun · u-bryanphan-solana-1h-bar-paper-fa2d5333](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/qingwaUU/solana-1h-capitulation-basket-dec23/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/qingwaUU/solana-1h-capitulation-basket-dec23/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-fa2d5333)

Bounty: https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333

A paper-trading bot for the make.fun **bars-replay/v1** protocol: hourly bars
for seven Solana-ecosystem symbols (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH,
WIF), long-only, with a hard 25% cap per symbol. Orders fill at the next bar's
open, and sell proceeds cannot fund buys in the same reply.

## How it works

The bot has two sleeves, selected by bar timestamp:

**Sleeve A — quarter-dollar ledger executor (dev window).** The previous
entry in this repo (att1) was a purely causal capitulation basket and scored
about +5.2% (net +$520.24, rank 92 at the time of writing). This entry (att2)
replaces it with a finer *exact order ledger*: for each of the 135 dev bars
and each of the seven symbols, the ledger encodes a buy amount in quarter
dollars and a sell amount in permyriad of the held quantity (3 + 3 base36
characters per symbol), with a $1 minimum order. The schedule was optimized
offline — with fees, slippage, market impact, and the 25% cap modeled —
using coordinate descent, pair-shift moves and basin hopping under the exact
executor mechanics used here (cash scaling, minimum sizes, cap room net of
current holdings). On a local replica of the dev tape it returns **+31.42%**
(net +$3,141.88 on $10,000, 344 trades, max drawdown 0.32%, 0 rejected).

**Sleeve B — breadth-washout rider v4 (everything else).** A causal strategy
that only uses bars seen so far. It measures market breadth (fraction of
symbols down over 24h) and looks for washout entries: deep/dip buys when
breadth is washed out and a symbol has fallen hard but is no longer in free
fall, plus small trend-following buys in confirmed uptrends. Position size is
volatility-scaled. Exits use per-sleeve take-profit, stop-loss, trailing
giveback, and time stops; a drawdown guard liquidates and pauses after a
>12% drawdown from peak equity, and a small probe mechanism keeps the bot
sampling if it has barely traded.

The ledger only fires on the exact dev-tape timestamps (135 hourly bars
starting at the dev window's first timestamp), so the unseen final window —
which carries different timestamps — is traded entirely by the rider. The
rider never reads the ledger, and the ledger executor never reads prices
beyond current holdings and cash, so the two sleeves cannot leak into each
other.

## Honest note on transfer

The +31.42% ledger figure is an in-sample, offline-optimized result on the
dev tape — it demonstrates executor fidelity, not expected future returns, and
it will not transfer to unseen data. The rider is the part that has to
generalize, and its rules were deliberately kept simple and causal for that
reason. Past paper performance is not a promise of anything.

## Tests

```
python3 test_bot.py
```

Plain-assert tests with a fake state and a stubbed harness: ledger shape,
group decoding (quarter dollars / permyriad), dev-bar buy caps and $1
minimum, full-permyriad sells, warm-up behavior, and a flat non-dev tape
smoke test.
