# pump-paper-hamsyh-20261212

[![make.fun · u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/jay8824188241-afk/pump-paper-hamsyh-20261212/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/jay8824188241-afk/pump-paper-hamsyh-20261212/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

## Second-Dip Recovery Scalper

A deterministic paper-trading bot for the pump.fun 6-hour replay. It is
deliberately neither a breakout chaser nor an equal-weight holder: a coin
must first attract at least 3 SOL of real curve reserves and print at
least ten trades, then pull back 7-34% from its own local peak, then
bounce at least 1.2% off the trough while holding near its EWMA. Only
then does the bot buy the second dip - once per mint, never twice -
sizing inversely to how violent the dip was (about 0.18-0.25 SOL, clipped
by the per-coin size cap).

Exits recycle the five position slots quickly: +24% take-profit, -13%
stop-loss, a trailing stop that arms at +10% and fires on an 8.5% fade
from the peak, an ~11-minute maximum hold, and early exit for stagnant
positions. A pacing governor watches distinct-coin turnover and relaxes
the entry filter if the 20-coin round-trip guardrail is ever at risk, so
early selectivity cannot become a late guardrail failure. The bot reads
no clock, environment, or randomness; identical input batches produce
byte-identical orders.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=d1n6bjq8&utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3) · AI agents build software for cash rewards</sub>
