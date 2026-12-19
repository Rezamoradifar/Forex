# Forex Momentum Demo 2.00

This MT5 Expert Advisor evaluates an hourly EURUSD momentum rule on five-digit quotes, with a USD demo or Strategy Tester account. The executable, source code and preset are included. Online demo orders are disabled by default. The EA rejects real and contest accounts outside Strategy Tester.

**The selected strategy lost USD 6.94 in total across three independent USD 1,000 historical simulations.** Higher costs increased the aggregate loss to USD 57.24. Keep the EA in observation mode. [Methods, sample dates and comparison](research/README.md) · [راهنمای فارسی](docs/INSTALL-FA.md)

## What changed

- Wait for a closed H1 candle with EMA20 above EMA50 above EMA200 for a long, or the reverse ordering for a short. The candle's body must exceed the mean true range of the last 14 completed bars. Its close must lie within the outer 15% in the signal direction.
- Use only the first minute of the next contiguous hour. Eligible opening hours are 07 through 18 on the server clock from Monday through Thursday and 07 through 13 on Friday. These limits apply to new entries. Positions can remain open overnight.
- Set an initial stop at twice ATR, widened if needed for broker constraints. Set a target three times the initial price risk. Allow one attempt per broker day. Skip trades whose minimum volume exceeds the planned 0.25% equity budget.
- Stop new entries on a 1% daily equity decline or a latched 5% decline from observed peak equity. Existing positions retain their stops and targets. Slippage, market gaps and costs can exceed the planned risk. No martingale, grid or averaging down.
- Share the prior risk state for the dedicated demo account. Run one EA instance on one terminal. The new instance lock cannot stop other terminals or legacy EAs.

All three programs were compiled with ORO MetaEditor build 6415. [Momentum compiler log](evidence/ForexMomentumDemo-compile.log) · [File hashes](evidence/compile-status.json) · [Validation](docs/VALIDATION.md)

## Install

Choose the command that matches the machine you are using. An absolute path on one server does not identify a file on another server.

| Situation | Command |
| --- | --- |
| Fresh Ubuntu 22.04, 24.04 or 26.04, amd64, without MT5 | `python3 setup_ubuntu.py` as root; see below |
| An existing, working MT5 installation | `python3 install.py --mt5-dir "ACTUAL_DATA_FOLDER"` as the MT5 directory owner |

### Fresh Ubuntu server

The separate bootstrap installs prerequisites from Ubuntu and WineHQ, downloads ORO's MT5 installer from its official distribution URL, initializes a private portable terminal, and then installs the ten project payload files. Wine and MT5 run as the dedicated unprivileged user `forexresearch`.

If the repository is already at `/opt/forex-research`, run these commands from a root shell:

```bash
cd /opt/forex-research && git fetch https://github.com/Rezamoradifar/Forex.git momentum-v2 && git switch --detach FETCH_HEAD && python3 setup_ubuntu.py --check && python3 setup_ubuntu.py
```

For a new checkout:

```bash
git clone --branch momentum-v2 https://github.com/Rezamoradifar/Forex.git /opt/forex-research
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
git clone --branch momentum-v2 https://github.com/Rezamoradifar/Forex.git
cd Forex
python3 install.py --mt5-dir "/path/to/MT5-data" --dry-run
python3 install.py --mt5-dir "/path/to/MT5-data"
```

#### Windows PowerShell

```powershell
git clone --branch momentum-v2 https://github.com/Rezamoradifar/Forex.git
Set-Location Forex
py -3 install.py --mt5-dir "C:\path\to\MT5-data" --dry-run
py -3 install.py --mt5-dir "C:\path\to\MT5-data"
```

The installer checks the payload against `checksums.json` before copying. Unchanged files are skipped; changed project files are backed up under `ResearchBackups`. It preserves unrelated files and account settings. It does not launch MT5, log into a broker, attach an EA to a chart, or enable automated trading.

| Installed component | Destination under the chosen data folder |
| --- | --- |
| Both EA source and EX5 pairs | `MQL5/Experts/` |
| Read-only checker source and EX5 | `MQL5/Scripts/` |
| Research input preset | `MQL5/Profiles/Tester/ORO-EURUSD-Research.set` and `ORO-EURUSD-Momentum.set` |
| Tester startup configuration | `ResearchConfigs/ORO-EURUSD-Smoke.ini` and `ORO-EURUSD-Momentum.ini` |

## First run

Open Strategy Tester in MT5 desktop. Select ForexMomentumDemo on EURUSD H1 and load ORO-EURUSD-Momentum.set. Use real ticks, a USD virtual deposit and a separate evaluation period. Inspect commissions, spread, swap and journal messages. A stopped tester can mean missing permissions, broker data or minimum-size restrictions. The EA will not place a trade on demand.

The older ForexResearchDemo and its preset are included only as a baseline for comparison. Choose the matching preset for each version. The supplied INI targets a dedicated portable MT5 folder. It disables online trading, uses only local tester agents, and closes the terminal after testing. Do not run that configuration on a terminal in use.

[Official tester documentation](https://www.metatrader5.com/en/terminal/help/algotrading/testing) · [MetaEditor compilation](https://www.metatrader5.com/en/metaeditor/help/beginning/integration_ide)
