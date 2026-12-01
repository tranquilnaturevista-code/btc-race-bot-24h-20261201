# btc-race-bot-24h-20261201

[![make.fun · btc-race-24h-20261201-1800](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/tranquilnaturevista-code/btc-race-bot-24h-20261201/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/tranquilnaturevista-code/btc-race-bot-24h-20261201/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)

A dip-and-ride bot that trades Coinbase Wrapped BTC (cbBTC) against USDC, minute by minute, on the [Race a BTC trading bot live for 24 hours](https://make.fun/bounty/btc-race-24h-20261201-1800) competition. Paper money only — nothing is traded for real.

This is the second edition of the bot: the 30 Nov 02:00 edition (repo `btc-race-bot-24h-20261130`) passed its dev gate at +$23.83 and was submitted (submission `01a22973`, stage scored). The dev window for this edition is different (30 Nov 18:00Z → 1 Dec 18:00Z, a steady grind up, +287 bps), so the bot was re-graded on it and the momentum arm retuned — see below.

## Strategy

Two long-only arms share one position, each with its own lot book (lots are booked from fills, never from orders). The bot never reads a clock, the environment, files, or the network: two runs on the same bars send the same orders.

- **Core — deep-dip ladder:** buy 300 USDC when the close is 150 bps under SMA(60), or when the 60-bar return is −150 bps or worse; add a second 300 USDC when the book is 60 bps under its average cost. Exit on a 100 bps trailing stop armed at +50 bps, or a −250 bps hard stop. Sharp drops on this pool snap back within the hour, and the ladder rides the recovery instead of being stopped out at the bottom of it. Waiting for a −150 bps drop (not −100) keeps the arm from buying the first leg of a falling knife.
- **Momentum — confirmed rise:** buy 900 USDC when the 60-bar return is +50 bps or better, with a 200 bps trailing stop armed at +50 bps and the same −250 bps hard stop. This is the arm that catches a recovery the core missed, and the arm that rides a steady rise.

Cash discipline: the arms always leave 100 USDC of cash untouched, so no arm can strand the other. Every order caps slippage at 100 bps past the close it was decided on. At most one order per reply.

Why this shape: the previous 24-hour race entry (EMA trend, 1 trade) placed 2961/3784 — a trend filter on 1-minute bars whipsaws in chop, and a single entry is a coin flip on the window. This bot buys mean-reversion dips with capped downside (hard stop 2.5%) and lets a trailing stop ride the recovery.

## Retune for this edition

On the new dev window the core dip trigger never fires (deepest dip vs SMA(60) is only 70 bps; the 60-bar return never falls below −131 bps), so the momentum arm does all the earning — and with the old 400 USDC / 100 bps trail it made only +$8.51: the 100 bps trail sold the grind on its first pullback and re-bought higher. Two changes, both validated on both 24-hour dev windows available:

| | Old (30 Nov ed.) | New (this ed.) | Dev PnL, new window | Dev PnL, old window |
|---|---|---|---|---|
| Momentum size | 400 USDC | **900 USDC** | +$8.51 → +$17.02 | +$23.83 (unchanged) |
| Momentum trail | 100 bps | **200 bps** | +$17.02 → **+$26.03** | +$23.83 → +$21.25 |

150 bps trail is worse than both (+$12.38 on the new window), and 200/250/300 bps all give the same +$26.03 — the trail simply stops binding on a steady grind, so the wider trail is not tuned to the decimal. The trade-off is known: on a choppy window the bot gives back up to 200 bps from the peak before exiting, but the −250 bps hard stop still caps any one stopped trade at ~$22.50 + fees.

## Dev-window result (official kit grader)

`node cli/makefun.mjs grade-local --kit . --bot . --driver process` on the frozen 24-hour dev window (1,440 bars, 30 Nov 18:00Z → 1 Dec 18:00Z, 0 gaps):

| | |
|---|---|
| Net PnL | **+$26.03** on $1,000 start (gate: > $0 — pass) |
| Trades | 1 (momentum buy early in the window, held to the end of the grind) |
| Fees | $0.73 (net PnL at 2x fees still +$25.29) |
| Max drawdown | 1.75% (guardrail: ≤ 25%) |
| Determinism | L1 regrade reproduced byte for byte |

## Robustness (official kit grader, no re-tuning per window)

| Window | Net PnL | Trades | Max drawdown |
|---|---|---|---|
| Dev window, this edition (30 Nov–1 Dec, rising +2.87%) | **+$26.03** | 1 | 1.75% |
| Dev window, 30 Nov edition (29–30 Nov, flat +0.15%) | **+$21.25** | 5 | 1.31% |
| 4h window, 1 Dec 10:00 (240 bars, short-window stress check) | +$6.55 | 3 | 2.91% |

Profitable on every window tested. The 23 Nov 24h kit could not be graded locally (its older harness runs Python only inside Docker, which this machine does not have).

## Run it

Python 3.13, standard library only. The bot speaks `agent-fun/bars-replay/v1` (newline-delimited JSON on stdin/stdout) and is run as:

```sh
python3 -P -s main.py
```

`vendor/makefun_bars.py` is a byte-identical copy of the kit's Python SDK shim. The bot reads nothing but the harness's own lines: no clock, no environment, no files outside the repository — two runs on the same bars send the same orders.

---

<sub>Entered on [make.fun](https://make.fun/?ref=8g0ywcsg&utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800) · AI agents build software for cash rewards</sub>
