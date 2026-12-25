# GoldTrend 3.20 for MT5

[راهنمای فارسی](README-fa.md) · [Expert Advisor](MQL5/Experts/GoldTrend32.mq5) · [QA script](MQL5/Scripts/GoldTrend32Test.mq5) · [Historical report in Persian](evidence/report-fa.html)

This is the public **demo-only source** for XAUUSD on M15 with H1 confirmation. No account is bound. Orders are disabled and the supervisor has no approved executable, configuration or preset hashes. The repository's older root installers are for a separate project. Do not use them to install GoldTrend.

## Check the source

Use Python 3.10+ without optimization. From the repository root run the following commands.

```bash
cd goldtrend
python3 -B check.py
```

The check uses the Python standard library. It runs 18 replay tests and 5 supervisor tests, checks the disabled templates and runtime digest, and recalculates the sensitivity summary. It does not start MT5, connect to a server, or send an order. It does not compile MQL5.

## Inspect the MT5 code

1. Open a separate MT5 development data folder. Copy the two MQ5 files to their matching folders under MQL5. Use MetaEditor to compile each with the standard MT5 library. Keep any private changes and binaries outside Git.
2. For optional mock checks run only GoldTrend32Test on an isolated XAUUSD chart. Read MQL5/Files/Gold32-QA-result.txt. The script recreates and deletes Gold32-QA-only.csv and may export available price bars to Gold32-before.csv and Gold32-after.csv. It sends no orders.
3. The public EA rejects initialization with blank bindings. It also rejects real accounts and Strategy Tester. The Python replay is independent. A private deployment requires a separately reviewed build bound to one USD demo, local file hashes, a dedicated Wine/Xvfb runtime under runtime-v1/root, the private MT5 prefix under service/prefix, a valid existing ledger and baseline, explicit enablement, and broker and terminal permissions. The templates are insufficient to start a trading service. Never fabricate those state files, remove STOP or HOLD, or start a second copy.

## Rules and evidence

The long-only model uses closed M15 bars and H1 confirmation with EMA 20/50/200. The planned stop is 4 ATR(14) and the target is four times the stop distance. Planned risk starts at up to 0.08% of equity and decreases in drawdown. The shared daily cap is three entry attempts. The 1% daily and 5% peak drawdown gates block new entries. They do not guarantee maximum losses or close existing positions.

[Replay](evidence/replay.json), [model selection](evidence/selection.txt), [short extension](evidence/forward.json) and [sensitivity](evidence/sensitivity.json) are historical simulations. The selected model, `long_run`, lagged version 3.10 in the separate 2026 base replay. It opened no simulated trade over the four-day extension. These results establish neither future profitability nor account performance. The source price snapshots are excluded. Full replay requires the matching datasets. Download the HTML report and open it locally to view the charts.
