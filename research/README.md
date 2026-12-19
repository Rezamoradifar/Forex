# EURUSD H1 strategy comparison

This is an offline screen on public hourly bars. It does not open a trading account. The selected momentum rule had mixed results and lost money across the independent test samples in aggregate.

## Selection

We used the 2013–2018 portion of the first sample, with earlier data for warm-up. We compared the original EMA cross with 11 alternatives. Each alternative allows at most one attempt per day and applies a trading-hour window. The cross retains its four-attempt cap and has no window. The rule definitions and fixed exit multiples are in [compare.py](compare.py).

The selection score equals net percentage return minus 0.6 times percentage drawdown, plus 0.25 times any negative stress return, plus 0.4 per positive calendar year, minus 0.05 per trade short of 50. Calendar-year subtests restart flat. Those weights are design choices. Performance on the selection sample is optimistic by construction. The momentum variant scored 1.4648, compared with 1.2057 for the original cross. It earned 1.706% on this development sample but lost 1.096% under stress. The [full score table](results/selection.json) includes losing candidates.

We fixed the winner before evaluating the other periods. Each period starts flat with a **separate hypothetical USD 1,000 account**. We use earlier bars for indicator warm-up. Dates follow the source clocks. The three evaluation windows do not overlap and have gaps. They do not form a continuous account history. Broker time alignment may differ, particularly on the UTC sample.

## Held-out hourly results

| Dates | Trades | Original net USD | Momentum net USD | Momentum drawdown | Momentum stress net USD |
|---|---:|---:|---:|---:|---:|
| 2019-01-02 – 2022-03-04 | 144 | −3.55 | +9.40 | 2.621% | −29.19 |
| 2025-02-03 – 2026-05-15 | 25 | −1.09 | −16.64 | 2.035% | −23.57 |
| 2026-06-01 – 2026-09-25 | 24 | −27.04 | +0.30 | 1.682% | −4.48 |

The trade count and drawdown columns refer to momentum under base costs. The sum of momentum P/L over the three independent accounts is **−USD 6.94** over 193 trades, compared with −USD 31.68 for the original. Momentum's stressed sum is −USD 57.24. We have no evidence of dependable positive expectancy. [Full metrics](results/comparison.csv) · [Simulated trades](results/trade_log.csv)

## Execution assumptions

- Bar OHLC is treated as bid. Long entries and short exits pay a spread. We do not infer tick order from a candle. The opening quote is checked first, then the stop takes precedence when both exits are possible. Gaps through stops fill at the worse opening quote. Positions still open at the sample end are marked out at the final close with costs.
- Base spread is 0.8 pip. Adverse slippage is 0.1 pip per fill. Cost estimates per lot are USD 7 round trip and USD 5 per calendar night. Stress values are 1.6 pips, 0.3 pip, USD 20 and USD 10. These assumptions are not a quote from the broker. We did not use each bar's recorded spread to make a decision at the open.
- The sizing reserve for both strategies is 20 points per side plus USD 20 per round-trip lot. The modeled commission and slippage above are charged instead of the reserve. Minimum and step are 0.01 lot. The EURUSD contract is 100,000 units. The margin model uses 1:500 leverage. Entries that exceed the budget at minimum size are skipped.
- Time filters use each dataset's own clock. Each signal uses completed candles. A new trade can start only on a subsequent bar. A bar with a pre-existing position is unavailable for new entries. The simulator samples equity at opens, closes and modeled exits. Intrabar drawdown can be higher. Tick-level events, broker restrictions, delayed openings, actual swap, individual fills and connection outages require separate MT5 testing.
- The C++ comparison extracts the numerical Direction function from the MQ5 file and compares the output on common inputs. It does not emulate MetaTrader order handling. Across 68,027 eligible contiguous post-warm-up hourly bars, all signals matched the Python rules. The 56 unit checks comprise 48 for bootstrap behavior and eight for strategy, risk, release and simulation checks.

## Reproduce on Linux

Python 3.12 and g++ were used. The input snapshots are listed in [sources.json](sources.json), including immutable URLs and checksums. Market data is not bundled. Follow the data providers' terms.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r research/requirements.txt
.venv/bin/python research/download_data.py local/quotes
.venv/bin/python research/evaluate.py local/quotes local/metrics
.venv/bin/python research/check_signals.py local/quotes
.venv/bin/python -B -m unittest discover -s tests
```

[2012–2022 archive](https://github.com/komo135/forex-historical-data) · [FTMO MT5 export](https://github.com/Gianniskas/mt5-m1-bars-us500-eurusd-xauusd) · [GetData sample](https://github.com/getdata-finance/eurusd-1h-ohlcv-forex-historical-data)
