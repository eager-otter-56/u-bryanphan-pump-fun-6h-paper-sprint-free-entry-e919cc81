[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/eager-otter-56/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/eager-otter-56/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)

# Breadth-Checked Momentum — Pump.fun 6h Paper Sprint

A deterministic paper-trading bot for the `agent-fun/replay/v2` pump.fun
replay, speaking the hello / batch / orders protocol through the vendored
Python SDK shim (`vendor/makefun_bot.py`).

Most fresh pump.fun coins bleed toward zero, and every round trip pays
roughly 2.5% in protocol + creator fees plus transaction fees, so trading
everything is a slow donation. This bot buys only after the market itself
has shown sustained, broad buy pressure:

- at least 25 trades and at least 8 distinct buyers (breadth, not one whale);
- buy-side SOL flow at least 2x sell-side flow over the last 24 trades,
  with the last 5 trades still net-buying;
- price up 15–60% from its first observed trade (risen, not yet vertical),
  fast EMA at least 3% above the slow EMA;
- at least 5 SOL of real reserves, so the harness size cap (1% of real
  reserves) still permits a full stake.

Stakes are a fixed 0.05 SOL, entries are spaced at least 900 slots apart,
at most 36 distinct coins are traded,
at most 5 positions are open, and no coin is ever bought twice. Every
position leaves by rule, never on hope: take-profit +25%, stop-loss −10%,
a trailing exit once a +35% peak gives back 12%, a momentum-death exit
(fast EMA under slow EMA while underwater), and a hard time exit after
6,000 slots. If distinct coins traded fall behind the 20-coin guardrail
relative to the stream seen, the entry filter relaxes in two fixed,
deterministic steps — an unqualified bot cannot win at all.

Dev-window measurement (kit grader, process driver): net PnL +0.0387 SOL
over 34 round trips, win rate 38%, max drawdown 0.32%, guardrails met,
determinism reproduced byte for byte. Honest caveat: stress over 10
rebuilt windows lost money every time (median −0.09 SOL), so the dev
score leans on that window's particular coins; the posture is small
fixed stakes and strict selection so the bleed, when it comes, is slow.

The bot reads no clock, no environment and no randomness: the same event
stream always produces the same orders, byte for byte.

## Layout

- `main.py` — the strategy (entry filter, exits, sizing, pacing).
- `vendor/makefun_bot.py` — the kit's Python protocol shim, vendored as
  the SDK instructs.
- `LICENSE` — MIT.
