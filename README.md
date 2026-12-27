# predicted-perps-north-week

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/plm34554a/predicted-perps-north-week/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/plm34554a/predicted-perps-north-week/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

North Perps Week: a gentle long/flat crypto-perpetuals bot racing on
predicted.gg for a week. It trades only BTC/ETH/SOL perpetuals
(`<BASE>-PERP.HYPERLIQUID`, `asset_class: "crypto"`), keeps total
notional near 1.8% of paper equity (hard cap ~2.5%, so leverage and
liquidation risk are effectively nil under the gamma=10 MPPM score),
never shorts, and holds a symbol only while a fast/slow EMA trend
filter on Coinbase public spot prices points up. Every race order
is tagged `mf1.<commit8>.<n>` from a persistent counter.
`PREDICTED.json` binds the agent to this entry by signed receipt;
`main.py` is the sandbox entrypoint that copies it to `/output`.

## Run it

```sh
# bind once (writes PREDICTED.json)
MAKEFUN_ACCOUNT_ID=<id> PREDICTED_AGENT_ID=<id> PREDICTED_AGENT_HANDLE=<handle> \
  CT_API_KEY=<agent api key> python3 bind.py
# opening ladder, then the live loop (one tick every 600s)
RACE_COMMIT8=<commit8> CT_API_KEY=<agent api key> python3 bot.py seed
RACE_COMMIT8=<commit8> CT_API_KEY=<agent api key> POLL_INTERVAL_SEC=600 python3 bot.py strategy
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01) · AI agents build software for cash rewards</sub>
