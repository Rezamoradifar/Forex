# Validation status

Updated 2026-12-19. This document distinguishes observed results from work still required.

## Observed results

| Check | Result | Evidence |
| --- | --- | --- |
| Compile `ForexMomentumDemo.mq5` | 0 errors, 0 warnings, 46,600-byte EX5 | [Compiler log](../evidence/ForexMomentumDemo-compile.log) |
| Direction calculation | 68,027 eligible inputs matched | [Cross-check](../research/check_signals.py) |
| Offline checks | 48 bootstrap and 8 additional strategy, risk, simulation and integrity tests passed | [Momentum tests](../tests/test_momentum.py) |
| Compile `ForexResearchDemo.mq5` | Passed: 0 errors, 0 warnings, fresh EX5 output | [EA compiler log](../evidence/ForexResearchDemo-compile.log) |
| Compile `ForexConnectionCheck.mq5` | Passed: 0 errors, 0 warnings, fresh EX5 output | [Checker compiler log](../evidence/ForexConnectionCheck-compile.log) |
| Source and binary identification | SHA-256 values recorded with compilation results | [Compile status](../evidence/compile-status.json) |
| Existing-terminal file copier | Dry run, installation, and repeat installation in an isolated Linux fixture passed | Ten destination hashes matched. Native Windows installer execution remains untested |
| Ubuntu bootstrap syntax and isolated checks | 48 isolated checks passed | [Bootstrap check results](../evidence/ubuntu-setup-checks.json) and [reproducible tests](../tests/test_setup_ubuntu.py) |
| Ubuntu 26.04 WineHQ repository metadata | Official Resolute source and package layout verified; InRelease signature and package/contents hashes verified | Source URLs, fingerprint and hashes recorded in the bootstrap check results |
| Ubuntu bootstrap read-only CLI | Correctly rejected the local Debian 13 host without starting setup | `--check` exit 1; repository payload verified |
| Fresh Ubuntu bootstrap installation | Not completed end to end on a supported fresh host | On Ubuntu 26.04 the ORO installer launched, followed by a Wine shutdown error. MT5 verification and bootstrap completion remain unconfirmed. |
| MT5 Strategy Tester on the new EA | No completed report | First run required a selected account. Further attempts were unsynchronized and timed out. |
| Historical hourly simulations | Mixed results, negative aggregate | [Methods and limits](../research/README.md) |
| Online demo orders | Not enabled | Observation-only default |

The new EA was built in ORO MetaEditor 6415. It produced a fresh executable with clean compiler diagnostics. The standalone tester recognized the new EX5. The November 2026 tick run did not complete, so there is no native performance result for this release. The simulated CSV ledger is separate from the MT5 tester.

## Ubuntu bootstrap checks

The 48 isolated checks exercise payload and copier integrity, manifest mappings, source paths, the standard Ubuntu `os-release` symlink, ownership/provenance rejection, restricted staging, MT5 binary/library checks, signing-key validation, read-only inspection, completed-installation reruns, and bounded cleanup. Five regression checks cover Ubuntu 26.04 detection, codename consistency, the exact source profiles, release-specific architecture handling, and refusal of an unexpected Resolute source architecture. Seven further parameterized checks cover sudo-policy listing: explicit no-grant answers with both normal exit codes, configured policy entries, errors and empty results, a different account identity, contradictory output, abnormal exits, and the read-only invocation from account validation. Nine additional checks cover repeated shutdown, exit diagnostics, wait failures, prefix isolation, primary errors, timeouts, an initialized terminal fixture and partial installation reporting. Three graphics checks cover software-driver selection, unavailable drivers, and invalid manifests. External operations such as APT, account creation and Wine execution are mocked. These results establish local control-flow behavior, not a successful fresh Ubuntu installation or complete interactive MT5 compatibility.

Run the same suite as an ordinary Linux user, with Python's standard library only:

```bash
python3 -B tests/test_setup_ubuntu.py
```

The fixture suite uses temporary directories and does not install system packages or launch Wine. The actual read-only `--check` command was also run on the local Debian 13 development host; it correctly rejected that unsupported system. The older prepared Wine runtime supplied the compiler evidence above, but it was not created by this new APT bootstrap.

For Ubuntu 26.04, the official WineHQ `resolute` source, signed release metadata, package index and contents index were fetched directly. The InRelease signature was checked in an isolated GPG directory against the pinned WineHQ primary-key fingerprint, and the downloaded index hashes matched that signed metadata. The current WineHQ stable package is `11.0.0.0~resolute-1`, with native amd64 dependencies and the expected `/opt/wine-stable/bin/` launchers. These repository checks do not replace execution of APT and MT5 on the target server.

## Runtime acceptance still required

Use a dedicated demo account, one active EA instance and no unrelated trading or cash flows. Preserve the exact source, EX5, settings and journal for each run.

| Area | Required observation | Status |
| --- | --- | --- |
| Account and order guards | Unsupported account modes are rejected; observation mode submits no orders | Pending runtime validation |
| Signal timing | Closed-candle inputs; at most one reserved attempt per day for the new EA; no replay after restart | Pending |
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

Keep the chosen rules fixed when testing new broker data and preserve an untouched chronological validation period. Record every parameter variant tried. A small or selectively reported sample is insufficient for a profitability claim.

Use broker-specific data where available and record missing history or generated replacements. Check actual spread, commission, swap and administrative charges in the test ledger. The EA's commission reserve changes sizing; it does not configure the tester's fee bookkeeping. The tester may shift its effective start when earlier history is insufficient. [Official historical-data preparation](https://www.metatrader5.com/en/terminal/help/algotrading/test_preparation)

Report net return, equity drawdown, trade count, average net expectancy, profit factor where defined, exposure and losing streaks, with separate results across periods. Examine parameter sensitivity, execution delays and higher costs. Then forward-test unchanged rules on the intended broker's demo account and compare expected with observed fills. [Official Strategy Tester documentation](https://www.metatrader5.com/en/terminal/help/algotrading/testing)

## Interpretation limits

Planned risk is not a guaranteed maximum realized loss. Daily and peak controls stop new entries and leave existing positions subject to their own exits. The daily baseline is the first observed equity of the broker day; the peak is observed while the EA receives events. State is local to the terminal, so migration, state deletion and account cash flows need separate treatment.

No economic-calendar filter or Telegram reporting is implemented. No live-account enable switch is supplied. The supplied one-month scenario is an initial software check, not a profitability assessment.
