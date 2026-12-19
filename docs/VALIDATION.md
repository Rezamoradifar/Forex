# Validation status

Updated 2026-12-19. This document distinguishes observed results from work still required.

## Observed results

| Check | Result | Evidence |
| --- | --- | --- |
| Compile `ForexResearchDemo.mq5` | Passed: 0 errors, 0 warnings, fresh EX5 output | [EA compiler log](../evidence/ForexResearchDemo-compile.log) |
| Compile `ForexConnectionCheck.mq5` | Passed: 0 errors, 0 warnings, fresh EX5 output | [Checker compiler log](../evidence/ForexConnectionCheck-compile.log) |
| Source and binary identification | SHA-256 values recorded with compilation results | [Compile status](../evidence/compile-status.json) |
| Initial EURUSD/H1 tester launch | Did not start: no trading account specified | MT5 journal message quoted below |
| Historical performance evaluation | Not run | No backtest report |
| Broker demo execution | Not run | No demo execution result |

Compilation used the official ORO MT5/MetaEditor build 6415. The initial tester attempt requested real ticks for 2026-11-01 through 2026-12-01, a virtual USD 1,000 deposit and 1:500 leverage. MT5 reported:

> tester not started because the account is not specified

This establishes a blocked launch, not a completed test or a trading result. No return, win rate, expectancy, profit factor or measured drawdown is reported.

## Runtime acceptance still required

Use a dedicated demo account, one active EA instance and no unrelated trading or cash flows. Preserve the exact source, EX5, settings and journal for each run.

| Area | Required observation | Status |
| --- | --- | --- |
| Account and order guards | Unsupported account modes are rejected; observation mode submits no orders | Pending runtime validation |
| Signal timing | Closed-candle inputs; at most one reserved attempt per signal bar; no replay after restart | Pending |
| Data and symbol checks | Missing history, invalid specifications or excessive spread prevent entry | Pending |
| Position sizing | Volume rounds down; an unaffordable minimum lot is skipped; margin is sufficient | Pending |
| Account isolation | Any existing position or pending order blocks an additional entry | Pending |
| Request handling | Rejections and uncertain results are logged without blind resubmission | Pending |
| Daily state | Broker-day rollover behaves as documented; same-day restarts preserve limits | Pending |
| Peak state | The peak drawdown lock remains latched across ordinary restarts and day changes | Pending |
| Persistence failure | Missing or corrupt state cannot silently erase known risk limits | Pending |
| Execution differences | Gaps and adverse fills are recorded as realized outcomes, not assumed stop prices | Pending |

Source review and successful compilation do not establish that these runtime cases have passed. Account-type controls should be validated without exposing funded accounts.

## Strategy evaluation still required

Freeze the initial rules before evaluation and preserve an untouched chronological validation period. Record every parameter variant tried. A small or selectively reported sample is insufficient for a profitability claim.

Use broker-specific data where available and record missing history or generated replacements. Check actual spread, commission, swap and administrative charges in the test ledger. The EA's commission reserve changes sizing; it does not configure the tester's fee bookkeeping. The tester may shift its effective start when earlier history is insufficient. [Official historical-data preparation](https://www.metatrader5.com/en/terminal/help/algotrading/test_preparation)

Report net return, equity drawdown, trade count, average net expectancy, profit factor where defined, exposure and losing streaks, with separate results across periods. Examine parameter sensitivity, execution delays and higher costs. Then forward-test unchanged rules on the intended broker's demo account and compare expected with observed fills. [Official Strategy Tester documentation](https://www.metatrader5.com/en/terminal/help/algotrading/testing)

## Interpretation limits

Planned risk is not a guaranteed maximum realized loss. Daily and peak controls stop new entries and leave existing positions subject to their own exits. The daily baseline is the first observed equity of the broker day; the peak is observed while the EA receives events. State is local to the terminal, so migration, state deletion and account cash flows need separate treatment.

No economic-calendar filter or Telegram reporting is implemented. No live-account enable switch is supplied. The supplied one-month scenario is an initial software check, not a profitability assessment.
