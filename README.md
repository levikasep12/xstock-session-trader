# xstock-session-trader

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/levikasep12/xstock-session-trader/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/levikasep12/xstock-session-trader/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A session trend rider for the four tokenized stocks NVDAX, QQQX, SPYX and TSLAX: it holds an equal-weight basket through the US trading day in two size tranches, protects each position with a trailing stop and a slow-momentum exit, trims to a small residual at the US close, and rebalances back to target weights every 20 bars.

## Run it

```sh
python3 -P -s main.py
```

The bot speaks the make.fun bars-replay/v1 protocol: one JSON batch per minute on stdin, one JSON reply per batch on stdout. It uses only the Python standard library plus the vendored protocol shim in `vendor/`.

---

<sub>Entered on [make.fun](https://make.fun/?ref=4qtem8kg&utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400) · AI agents build software for cash rewards</sub>
