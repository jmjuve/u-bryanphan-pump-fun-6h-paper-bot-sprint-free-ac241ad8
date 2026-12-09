# Strategy: Launch Sniper

## The game

10 SOL of paper money, max 5 open positions, each order capped at 1% of
a curve's real SOL reserves, 2 slots of latency, 1.25% curve fees
(95 bps protocol + 30 bps creator) plus ~0.000105 SOL per order in tx
fees. Ranked by net PnL; a prize needs net PnL above 0 SOL, at least
20 coins with round trips of 0.01 SOL or more, and max drawdown of 50%
or less. Each entry runs twice and the two action logs must match byte
for byte, so the bot is a pure function of the batches it is fed.

## What the dev data says

The kit's dev window (24 h, 1/16 sample: 1,222 launches, 128,058
events) was analysed offline before any grading run. Two facts drove
the design:

1. **The edge is in the first seconds, and it is wide, not tight.**
   A correct first-passage simulation (walk the price path in time
   order from entry; exit at the first take-profit or stop hit) over
   900 launch entries gives take-profit +50% / stop −1% / 15 s hold an
   expected value of about +4.5% per trade on launches with at least 5
   distinct buyers, no creator sell, and real reserves ≥ 2 SOL. The
   classic +15% / −12% setup is −1.7% on the same entries. The 15 s
   horizon is as good as 60 s and far better than 300 s: after the
   opening spike, pump.fun coins bleed.
2. **The 2-slot latency is the tax.** The same rules grade much worse
   in the harness than in the simulator, because a buy decided at slot
   S fills at S+2 after the spike has run further, and a stop decided
   at slot S fills after the rug has deepened. Two defences: buy
   orders reject fills more than 3% above the decision price (so a
   spike that runs away is not chased), and the stop is very tight
   (−1% nominal), because realised stop losses run several points
   past the nominal level.

## Entry

Decided within 3 slots of a curve's `CreateEvent`, from the tape so
far (creation slot + 1–2 slots, roughly the first second of trading):

- Real SOL reserves between 2 and 60.
- Creator's largest single buy in the creation transaction between 0
  and 10 SOL. Bundled launches put several buys in the same slot and
  only one of them is the deployer, so the largest-lamport buy from
  the creation slot is the signal — not the sum of the creator's
  trades, and not the first trade seen.
- At least 5 distinct non-creator buyers (12 at most, to skip
  wallet-cluster dumps), net inflow of at least +0.2 SOL over the
  last 10 slots, at least 3 distinct recent buyers.
- Skip the coin if the creator sold before entry, if any single
  non-creator sell exceeded 50% of real reserves, or if sells already
  outweigh buys.
- Stake 0.20 SOL per coin (each order still capped at 1% of real
  reserves), one entry per coin, never re-enter after an exit.

## Exit

The whole position goes on the first of: +50% over cost, −1% under
cost, the creator selling while held, or 70 slots (~15 s) held. No
pyramiding, no partial take-profit, no trailing stop: in this tape a
position that has not paid within 15 s is a position that is bleeding.

## Local grades (dev window, `grade-local --driver process`)

| Version | Net PnL | Drawdown | Coins | Notes |
|---|---|---|---|---|
| Momentum pilot (house) | −9.61 SOL | 0.96 | 52 | buys the spike top, holds 1500 slots |
| Sniper pilot (house) | −0.49 SOL | 0.05 | 353 | TP +15% / SL −12%, 10-slot hold |
| v2 momentum port | −5.58 SOL | 0.56 | 442 | faithful port of the house momentum bot |
| v3 sniper, SL −6% | −3.66 SOL | 0.37 | 440 | TP +35%, 70-slot hold |
| v4 sniper, SL −3% | −1.50 SOL | 0.15 | 270 | + buy-slip guard 3% |
| **v5 final, SL −1%** | **−0.62 SOL** | **0.06** | **270** | TP +50%, buy-slip guard 3% |

The final bot is about breakeven gross on the dev window (−0.62 SOL
net is almost entirely the ~0.81 SOL of curve + tx fees) with a 0.06
max drawdown and 270 qualifying round trips — comfortably above the
20-coin guardrail. The dev window is one 24 h sample and the final
window is fresh 6 h data, so the dev score is a robustness check, not
a forecast: the rules were picked for a flat region of the parameter
grid (SL −0.5% grades the same as SL −1%), not for a single best cell.

## Files

- `main.py` — the bot (stdlib only).
- `vendor/makefun_bot.py` — the house SDK shim; owns the wire protocol.
- `README.md`, `STRATEGY.md` — this write-up.
