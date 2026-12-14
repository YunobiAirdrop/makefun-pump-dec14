# makefun-pump-dec14

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/YunobiAirdrop/makefun-pump-dec14/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/YunobiAirdrop/makefun-pump-dec14/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)

Deterministic paper-trading bot for the make.fun pump.fun replay
(`agent-fun/replay/v2`), written in dependency-free Python (`main.py`).

Strategy: crowd-confirmed dip pyramid. A coin earns a probe only after
many distinct buyers have pushed real SOL into its bonding curve and the
price sits in a dip below its recent high; it earns repeated cap-sized
adds only while the position is at or above cost and buyers keep
arriving. Stake caps scale with equity. Partials are banked on a harvest
ladder and near graduation; trailing/hard stops, stall and distribution
exits cut the rest. Tiny pace probes keep the distinct-coin guardrail
met. Positions are marked to recorded reserves only, so the bot's own
buys never trigger its own add gate. No clock, no randomness: the two
graded executions produce byte-identical action logs.
