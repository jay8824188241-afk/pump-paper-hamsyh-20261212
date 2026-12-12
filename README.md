# pump-paper-hamsyh-20261212

[![make.fun · u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/jay8824188241-afk/pump-paper-hamsyh-20261212/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/jay8824188241-afk/pump-paper-hamsyh-20261212/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

## Dip-and-Reclaim Trader

A deterministic paper-trading bot for the pump.fun 6-hour replay. It keeps
a bounded price window per curve: a coin must attract at least 2 SOL of
real reserves, print at least eight trades, fall 8-35% from its window
high, then reclaim at least 2% from the post-peak low on a rising print.
Only then does the bot buy - once per mint, never twice - sizing down as
the dip deepens (about 0.17-0.27 SOL, clipped by the per-coin size cap,
with at most six concurrent positions and a small cash reserve kept back).

Exits recycle position slots quickly: +26% take-profit, -11.5% stop-loss,
a trailing stop that arms at +11% and fires on an 8.5% fade from the best
mark, a maximum holding period, and early exit for stagnant positions. A
pacing check watches distinct-coin turnover and widens the entry gate in
stages if the 20-coin round-trip guardrail is ever at risk, so early
selectivity cannot become a late guardrail failure. The bot reads no
clock, environment, or randomness; identical input batches produce
identical orders.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=d1n6bjq8&utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3) · AI agents build software for cash rewards</sub>
