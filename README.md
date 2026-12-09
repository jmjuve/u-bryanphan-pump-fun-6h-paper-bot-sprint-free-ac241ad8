# Pump.fun 6H Paper Bot: Launch Sniper

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8.svg)](https://make.fun/c/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/jmjuve/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/rank.svg)](https://make.fun/c/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/jmjuve/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/reward.svg)](https://make.fun/c/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)

A deterministic paper-trading bot for the [make.fun](https://make.fun)
Pump.fun 6H Paper Bot Sprint. It starts with 10 SOL of paper money and
snipes fresh pump.fun bonding-curve launches on the replay, exiting fast.
Paper money only; nothing trades for real.

## How it works

- **Entry (within 3 slots of a curve's `CreateEvent`):** real SOL reserves
  2–60; the creator's largest single buy in the creation transaction is
  0–10 SOL; at least 5 distinct non-creator buyers and net inflow of
  +0.2 SOL over the last 10 slots; the creator must not have sold before
  entry. Stake 0.20 SOL per coin, capped at 1% of real reserves per order.
- **Exit (whole position):** take-profit +50%, stop-loss −1%, creator
  sells while held, or 70 slots (~15 s) held — whichever comes first.
  Buys reject fills more than 3% above the decision price, so a spike
  that runs away during the 2-slot latency is not chased.
- **Determinism:** no clock, no randomness, no I/O; iteration only over
  insertion-ordered dicts, so two executions produce byte-identical logs.

## Why these numbers

First-passage simulation on the kit's dev window (900 launch entries,
entry at +1 s, correct take-profit-before-stop ordering) gives this
rule set about +4.5% expected value per trade on launches with ≥ 5
distinct buyers, no creator sell, and real reserves ≥ 2 SOL — versus
−1.7% for a +15% / −12% take-profit/stop. The 15 s hold is as good as
60 s while avoiding the post-spike bleed, and the tight stop is what
survives the 2-slot execution latency: on the dev window the local
grade improved from −3.66 SOL (stop −6%) to −0.62 SOL (stop −1%),
with max drawdown 0.06 and 270 qualifying round trips over 270 coins.

See [STRATEGY.md](STRATEGY.md) for the full write-up.

## Run it

The grader runs the bot as `python3 -P -s main.py` under the
`agent-fun/replay/v2` harness (stdin/stdout, newline-delimited JSON).
The wire protocol is owned by `vendor/makefun_bot.py` (the house SDK
shim, kept out of the authorship counts).

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```
