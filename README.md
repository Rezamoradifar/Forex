# GoldTrend 3.20 · XAUUSD demo

[GoldTrend source and setup](goldtrend/README.md) · [راهنمای فارسی](goldtrend/README-fa.md) · [Expert Advisor](goldtrend/MQL5/Experts/GoldTrend32.mq5)

This branch includes the GoldTrend source, offline tests and research results under `goldtrend/`. The root installers below belong to the older EURUSD project. They do **not** deploy GoldTrend. No second terminal is needed for an existing installation.

```bash
git clone --branch goldtrend-v3.20 --single-branch https://github.com/Rezamoradifar/Forex.git Forex-GoldTrend-320
cd Forex-GoldTrend-320/goldtrend
python3 -B check.py
```

---

# Forex MT5 Research

A MetaTrader 5 research Expert Advisor with source code, compiled EX5 files, a read-only connection checker, an installer for an existing MT5 data directory, and a separate Ubuntu setup command.

**This release is for demo accounts and Strategy Tester. Profitability has not been established.** Outside the tester, the EA rejects real and contest accounts. Online demo orders are disabled by default; simulated tester orders are handled separately.

[راهنمای نصب فارسی](docs/INSTALL-FA.md) · [Ubuntu setup](docs/UBUNTU-SETUP.md) · [Validation status](docs/VALIDATION.md)

## Verified status

Both programs were compiled with the official ORO MT5/MetaEditor build 6415 on 2026-12-19, with **0 errors and 0 warnings**. The resulting EX5 files are included. Evidence is recorded in [the EA compiler log](evidence/ForexResearchDemo-compile.log), [the checker compiler log](evidence/ForexConnectionCheck-compile.log), and [compile-status.json](evidence/compile-status.json).

An initial Strategy Tester launch was attempted, but MT5 reported `tester not started because the account is not specified`. No backtest report, performance result, or demo trading result has been produced.

## Install

Choose the command that matches the machine you are using. An absolute path on one server does not identify a file on another server.

| Situation | Command |
| --- | --- |
| Fresh Ubuntu 22.04, 24.04 or 26.04, amd64, without MT5 | `python3 setup_ubuntu.py` as root; see below |
| An existing, working MT5 installation | `python3 install.py --mt5-dir "ACTUAL_DATA_FOLDER"` as the MT5 directory owner |

### Fresh Ubuntu server

The separate bootstrap installs prerequisites from Ubuntu and WineHQ, downloads ORO's MT5 installer from its official distribution URL, initializes a private portable terminal, and then installs the six project payload files. Wine and MT5 run as the dedicated unprivileged user `forexresearch`.

If the repository is already at `/opt/forex-research`, run these commands from a root shell:

```bash
git -C /opt/forex-research pull --ff-only
python3 /opt/forex-research/setup_ubuntu.py
```

For a new checkout:

```bash
git clone https://github.com/Rezamoradifar/Forex.git /opt/forex-research
python3 /opt/forex-research/setup_ubuntu.py
```

The read-only `--check` option reports preflight results without installing packages. The bootstrap supports Ubuntu 22.04, 24.04 and 26.04 on amd64; other systems stop with an explanation. Ubuntu 26.04 uses WineHQ's native `resolute` repository and amd64-only package layout. It creates no permanent desktop or trading service. A completed setup leaves MT5 closed, with online automated trading disabled. Demo-account login and historical testing remain separate steps. Read [Ubuntu setup](docs/UBUNTU-SETUP.md) for the system changes, paths, and recovery behavior. Fresh-host end-to-end execution of this bootstrap is still pending; see [validation status](docs/VALIDATION.md).

### Existing MT5 installation

Requirements: Git, Python 3.8 or newer, and an installed MT5 desktop terminal. On Linux, MT5 must already have a working Wine environment. The installer copies this project's files; it does not install MT5 or Wine.

Run the installer as the same operating-system user who owns and uses the MT5 data directory. On Linux and macOS, directory ownership is checked. Do not switch to sudo/root or change ownership merely to install these files.

In MT5, select **File → Open Data Folder** and note the folder containing `MQL5`. Close the terminal before updating its files. Use that folder as `--mt5-dir`; in a portable installation it is also the installation directory. See the [official MT5 startup and data-directory documentation](https://www.metatrader5.com/en/terminal/help/start_advanced/start).

#### Linux or macOS

Replace the example data-folder path with the actual location:

```bash
git clone https://github.com/Rezamoradifar/Forex.git
cd Forex
python3 install.py --mt5-dir "/path/to/MT5-data" --dry-run
python3 install.py --mt5-dir "/path/to/MT5-data"
```

#### Windows PowerShell

```powershell
git clone https://github.com/Rezamoradifar/Forex.git
Set-Location Forex
py -3 install.py --mt5-dir "C:\path\to\MT5-data" --dry-run
py -3 install.py --mt5-dir "C:\path\to\MT5-data"
```

The installer checks the payload against `checksums.json` before copying. Unchanged files are skipped; changed project files are backed up under `ResearchBackups`. It preserves unrelated files and account settings. It does not launch MT5, log into a broker, attach an EA to a chart, or enable automated trading.

| Installed component | Destination under the chosen data folder |
| --- | --- |
| EA source and EX5 | `MQL5/Experts/` |
| Read-only checker source and EX5 | `MQL5/Scripts/` |
| Research input preset | `MQL5/Profiles/Tester/ORO-EURUSD-Research.set` |
| Tester startup configuration | `ResearchConfigs/ORO-EURUSD-Smoke.ini` |

## First run

Open the terminal and connect to a dedicated **demo account**. Confirm the broker's exact EURUSD symbol, including any suffix. Run `ForexConnectionCheck` from Navigator → Scripts on that symbol and inspect its output. It reports connection state, account mode, symbol specifications and a quote snapshot; it places no orders and prints no account identifiers or credentials.

In Strategy Tester, select `ForexResearchDemo`, the verified symbol and H1. Load `ORO-EURUSD-Research.set`. The supplied initial software-test scenario requests real ticks for November 2026, a virtual USD 1,000 deposit and 1:500 leverage. These are test inputs, not an investment recommendation or a profitability evaluation. The terminal must obtain the required history from a trading server. [Official testing instructions](https://www.metatrader5.com/en/terminal/help/algotrading/testing) · [Historical-data requirements](https://www.metatrader5.com/en/terminal/help/algotrading/test_preparation)

The INI is intended for a dedicated **portable** MT5 installation, where the installation and data directories coincide. It disables online automated trading and cloud/remote tester agents, and closes the terminal after a completed test. For a normal installation, use the tester UI and select the report location there. Do not start a second terminal instance from an installation already in use.

## Research rules and preset

The EA evaluates a 20/50 EMA crossover on closed H1 candles. Its initial stop distance is twice ATR(14), adjusted for the symbol's permitted price step and stop distance. The target distance is twice the actual stop distance. Position size is rounded down using estimated loss in account currency. An existing position or pending order anywhere on the account blocks a new entry.

| Preset input | Initial value |
| --- | --- |
| `EnableDemoOrders` | `false` |
| Planned risk per entry | 0.25% of equity |
| Daily entry lock | 1% equity decline from the first observed equity of the broker day |
| Peak entry lock | 5% decline from the observed equity peak; remains latched |
| Maximum reserved entry attempts | 4 per broker day |
| Maximum spread | 20 points |
| Slippage allowance | 20 points, included in both entry and stop-exit estimates |
| Commission sizing reserve | USD 20 per round-trip lot in the USD test scenario |

The commission value is a stress assumption, **not a verified broker fee**. It affects position sizing and does not itself charge commission in the tester's transaction ledger. Twenty points equals two pips for a five-digit EURUSD quote; verify the actual symbol specification before using the preset.

Risk percentages are planning estimates. The daily and peak controls stop new entries; they do not close existing positions or guarantee a maximum realized loss. Use one EA instance on a dedicated demo account. Runtime checks and strategy evaluation remain pending; see [VALIDATION.md](docs/VALIDATION.md).

## Rebuild

Open either MQ5 file in MetaEditor and compile it after any source change. Keep the matching source, EX5 and compiler log together. The standard library supplied with MT5 is required by the EA. [Official MetaEditor command-line compilation](https://www.metatrader5.com/en/metaeditor/help/beginning/integration_ide)
