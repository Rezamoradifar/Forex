# Ubuntu setup

`setup_ubuntu.py` prepares a separate ORO MT5 research installation on Ubuntu 22.04 (Jammy), 24.04 (Noble) or 26.04 (Resolute), amd64. The existing `install.py` remains a file copier for a terminal that is already installed. These programs have different jobs.

## Run

Use a root shell for package installation and creation of the dedicated operating-system account. The bootstrap itself does not run Wine as root.

```bash
cd /opt/forex-research && git fetch https://github.com/Rezamoradifar/Forex.git momentum-v2 && git switch --detach FETCH_HEAD && python3 setup_ubuntu.py --check && python3 setup_ubuntu.py
```

An explicit fetch by URL works with a main-only clone. Switching to FETCH_HEAD leaves the checkout detached for deployment and does not change the local main branch or its upstream. Repeat the command to take a later release. The checkout must already exist for the first command. To obtain it on a new server, use:

```bash
git clone --branch momentum-v2 https://github.com/Rezamoradifar/Forex.git /opt/forex-research
python3 /opt/forex-research/setup_ubuntu.py
```

`python3 setup_ubuntu.py --check` performs read-only preflight checks and can run without root. A preflight pass does not establish that later downloads or installation will succeed.

## System changes

The bootstrap validates the ten whitelisted project payload files and the file copier before changing the system. It checks the operating system and architecture, and refuses an unrelated existing account or installation at its reserved paths.

For a new installation, it configures the matching WineHQ repository and signing key, and installs the required packages through APT. Ubuntu 22.04 and 24.04 use WineHQ's split amd64/i386 package layout, so the script enables i386 when it is absent. Ubuntu 26.04 uses the official amd64-only Resolute packages; that branch does not add or remove any foreign architecture. It uses the source for the detected Ubuntu release and verifies the expected signing-key fingerprint. Conflicting existing WineHQ sources cause a clear error instead of being silently replaced. The official package sources are:

- [WineHQ Jammy source definition](https://dl.winehq.org/wine-builds/ubuntu/dists/jammy/winehq-jammy.sources)
- [WineHQ Noble source definition](https://dl.winehq.org/wine-builds/ubuntu/dists/noble/winehq-noble.sources)
- [WineHQ Resolute source definition](https://dl.winehq.org/wine-builds/ubuntu/dists/resolute/winehq-resolute.sources)
- [WineHQ signing key](https://dl.winehq.org/wine-builds/winehq.key)

The script does not perform an APT distribution upgrade. It does not configure SSH, grant sudo privileges to the research user, alter the firewall, open desktop ports, or create a persistent trading service. A temporary Xvfb display uses private authentication and has TCP listening disabled.

The terminal installer is downloaded directly from [ORO's official MT5 distribution URL](https://download.terminal.free/cdn/web/oro.capital.group/mt5/orocapitalgroup5setup.exe). MetaQuotes documents the installer's `/auto` and `/path` options in its [installation guide](https://www.metatrader5.com/en/terminal/help/start_advanced/installation). MT5 runs under Wine; see the manufacturer's [Linux guidance](https://www.metatrader5.com/en/terminal/help/start_advanced/install_linux).

## Graphics during setup

The temporary unprivileged Wine session requests [software OpenGL](https://docs.mesa3d.org/envvars.html). When a readable amd64 Lavapipe library and a matching standard Ubuntu manifest are present, the installer selects that CPU driver through the [Vulkan loader](https://github.com/KhronosGroup/Vulkan-Loader/blob/main/docs/LoaderDriverInterface.md). Otherwise it retains system Vulkan discovery. It does not change device permissions, GPU drivers, or global configuration.

An incompatible device message on its own does not identify a failed MT5 installation. Inspect the installer exit status and the three executable checks. The new private initialization log retains errors and warnings. Review it for private information before sharing.

## Paths and ownership

| Item | Location or owner |
| --- | --- |
| Unprivileged operating-system account | `forexresearch` |
| Dedicated home | `/var/lib/forex-research` |
| Wine prefix | `/var/lib/forex-research/prefix` |
| Portable MT5 installation and data folder | `/var/lib/forex-research/prefix/drive_c/MT5-Research` |
| Root-owned setup state | `/var/lib/forex-research-bootstrap/state.json` |

These are paths created on the machine where the command is actually run. They do not refer to an installation on another server.

The bootstrap verifies that MT5's terminal, editor, tester, and standard library really exist before invoking `install.py`. It does not create an empty `MQL5` folder merely to satisfy the copier. It runs the copier as `forexresearch`, preserving the existing installer ownership check.

## Completion and reruns

A successful run means the research files were installed into an initialized local terminal. It does not mean a broker account is connected or a strategy has been tested. MT5 is stopped after initial preparation; online automated trading is disabled and no account credentials are supplied. No EA is attached for automatic startup.

If a completed setup is detected, a rerun verifies the installation and updates only the project payload through `install.py`. It does not reinitialize the terminal or log into an account. A running research prefix must be closed before updating. The script refuses to stop a pre-existing session that it did not launch.

If a run stops, preserve the error and the last output lines. Do not delete the whole installation, manually invent an `MQL5` directory, or change ownership of unrelated files to force a pass. Network failures, unavailable Ubuntu package components, an unsupported OS, and a changed vendor installer need diagnosis from their actual messages. In particular, Ubuntu must provide the `xvfb` and `xauth` packages; package availability depends on the configured Ubuntu sources.

An earlier bootstrap version rejected Ubuntu 26.04 before package installation or account creation. Update the checkout and rerun the same setup command to obtain Resolute support. The printed MT5 data path is a destination created during setup, not a command to execute. The bootstrap does not substitute a Noble or Jammy repository on Resolute, and `--no-remove` keeps conflicts with an older installed Wine package layout explicit.

### Wine shutdown interrupted setup

Run `python3 setup_ubuntu.py --check` as root to inspect an interrupted installation. When the prefix marker and account pass validation, the check reports the three executable files individually. An incomplete state can pass preflight. It still requires a successful installation before MT5 can be used.

Wine 11 can return a silent status 1 from `wineserver -k` if no server holds the lock. The installer requires a successful bounded `-w` wait, rejects diagnostic failures, and still checks for remaining account processes before marking the installation ready. A failed cleanup now leaves the original installation error visible. See the [Wine option handler](https://github.com/wine-mirror/wine/blob/wine-11.0/server/main.c) and [server lock code](https://github.com/wine-mirror/wine/blob/wine-11.0/server/request.c).

### A sudo-policy check stopped setup

An earlier bootstrap confused a successful `sudo -l -U forexresearch` query with a permission grant. Both upstream sudo-rs and original sudo can successfully list an account that has no allowed commands. The updated check requires the complete C-locale no-permissions message for `forexresearch`, with exit status 0 or 1. Configured policy entries, empty results, warnings, and failed or ambiguous queries still stop setup and include the actual output for diagnosis. It does not change sudo policy, account groups, or password state.

Update the checkout and rerun the setup command. If the check still stops, preserve the displayed output. The same read-only query can be run separately:

```bash
LC_ALL=C sudo -n -l -U forexresearch
```

There is no need to delete the dedicated account or the bootstrap state to retry. Once verified, an incomplete setup reuses its own account and installed prerequisites. The installer does not reboot the host; an APT pending-kernel notification is separate from this policy check.

Implementation references: [sudo-rs v0.2.13 list operation](https://github.com/trifectatechfoundation/sudo-rs/blob/v0.2.13/src/sudo/pipeline/list.rs) and [sudo policy display implementation](https://github.com/sudo-project/sudo/blob/main/plugins/sudoers/display.c).

The headless initialization is intended to prepare the research files. Full interactive desktop behavior, vendor login screens, and browser-dependent platform components need separate verification. The official Linux guide describes additional Wine Mono/Gecko installation prompts for interactive use.

## Validation boundary

The two EAs and connection checker have verified compiler results. The existing file copier has passed isolated filesystem checks and has been run against the prepared research terminal. The new Ubuntu bootstrap is reviewed and checked with local fixtures; it has not yet been executed end to end on a fresh supported Ubuntu host. Refer to [validation status](VALIDATION.md) for the current evidence and remaining runtime work.
