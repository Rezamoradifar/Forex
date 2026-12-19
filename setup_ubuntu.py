#!/usr/bin/env python3
"""Bootstrap an isolated, stopped ORO MT5 research installation on Ubuntu.

Run as root: python3 setup_ubuntu.py
Read-only inspection, any user: python3 setup_ubuntu.py --check

Only Ubuntu 22.04/24.04/26.04 amd64 is supported. Package installation requires
root; Wine and MT5 always run as the dedicated, locked forexresearch user.
This does not log in, attach an EA, enable automated trading, or start a service.
Python 3.8+; standard library only.
"""

import argparse
import contextlib
import fcntl
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import uuid


USERNAME = "forexresearch"
APP_HOME = Path("/var/lib/forex-research")
PREFIX = APP_HOME / "prefix"
MT5_DIR = PREFIX / "drive_c/MT5-Research"
STATE_DIR = Path("/var/lib/forex-research-bootstrap")
STATE_FILE = STATE_DIR / "state.json"
PREFIX_MARKER = PREFIX / ".forex-research-bootstrap.json"
MAGIC = "forex-research-ubuntu-bootstrap-v1"
WINE = Path("/opt/wine-stable/bin/wine")
WINESERVER = Path("/opt/wine-stable/bin/wineserver")
VULKAN_ICD_DIR = Path("/usr/share/vulkan/icd.d")
LAVAPIPE = Path("/usr/lib/x86_64-linux-gnu/libvulkan_lvp.so")
WINE_KEY = Path("/etc/apt/keyrings/winehq-archive.key")
WINE_FINGERPRINT = "D43F640145369C51D786DDEA76F1A20FF987672F"
WINE_KEY_URL = "https://dl.winehq.org/wine-builds/winehq.key"
WINE_SOURCE_ARCHITECTURES = {
    "jammy": ("amd64", "i386"),
    "noble": ("amd64", "i386"),
    "resolute": ("amd64",),
}
ORO_URL = "https://download.terminal.free/cdn/web/oro.capital.group/mt5/orocapitalgroup5setup.exe"
# install.py is executable code and is deliberately pinned as well as payloads.
INSTALLER_SHA256 = "f52fc1f17189bddece8c69b34e6ee76ec38d94bf54264b65b834166ba222aba0"
PAYLOAD = {
    "MQL5/Experts/ForexMomentumDemo.mq5": "MQL5/Experts/ForexMomentumDemo.mq5",
    "MQL5/Experts/ForexMomentumDemo.ex5": "MQL5/Experts/ForexMomentumDemo.ex5",
    "MQL5/Profiles/Tester/ORO-EURUSD-Momentum.set": "MQL5/Profiles/Tester/ORO-EURUSD-Momentum.set",
    "config/ORO-EURUSD-Momentum.ini": "ResearchConfigs/ORO-EURUSD-Momentum.ini",
    "MQL5/Experts/ForexResearchDemo.mq5": "MQL5/Experts/ForexResearchDemo.mq5",
    "MQL5/Experts/ForexResearchDemo.ex5": "MQL5/Experts/ForexResearchDemo.ex5",
    "MQL5/Scripts/ForexConnectionCheck.mq5": "MQL5/Scripts/ForexConnectionCheck.mq5",
    "MQL5/Scripts/ForexConnectionCheck.ex5": "MQL5/Scripts/ForexConnectionCheck.ex5",
    "MQL5/Profiles/Tester/ORO-EURUSD-Research.set":
        "MQL5/Profiles/Tester/ORO-EURUSD-Research.set",
    "config/ORO-EURUSD-Smoke.ini": "ResearchConfigs/ORO-EURUSD-Smoke.ini",
}
BINARIES = ("terminal64.exe", "MetaEditor64.exe", "metatester64.exe")
SAFE_INIT = ("[Experts]\nEnabled=0\nAllowLiveTrading=0\nAllowDllImport=0\n").encode("ascii")
MAX_SOURCE_BYTES = 16 * 1024 * 1024
BASE_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "LANG": "C"}


class SetupError(Exception):
    """An expected failure that needs an explicit next step."""


def phase(name, message):
    print("[{}] {}".format(name, message), flush=True)


def safe_path(path, kind="directory", missing_ok=False):
    """Reject symlinks in every existing component, including parent paths."""
    path = Path(os.path.abspath(str(path)))
    for part in list(reversed(path.parents)) + [path]:
        try:
            info = part.lstat()
        except FileNotFoundError:
            if missing_ok:
                continue
            raise SetupError("Required path does not exist: {}".format(part))
        expected_dir = part != path or kind == "directory"
        if stat.S_ISLNK(info.st_mode) or not (
                stat.S_ISDIR(info.st_mode) if expected_dir else stat.S_ISREG(info.st_mode)):
            raise SetupError("Expected a real {}, without symlinks: {}".format(
                "directory" if expected_dir else "file", part))
    return path


def read_regular(path, limit=MAX_SOURCE_BYTES):
    path = safe_path(path, "file")
    descriptor = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise SetupError("Not a regular file, or file too large: {}".format(path))
        data = handle.read(limit + 1)
        if len(data) > limit:
            raise SetupError("File too large: {}".format(path))
    return data


def atomic_write(path, data, mode=0o600):
    safe_path(path.parent)
    safe_path(path, "file", missing_ok=True)
    temporary = None
    try:
        descriptor, name = tempfile.mkstemp(prefix=".forex-", dir=str(path.parent))
        temporary = Path(name)
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temporary), str(path))
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink()


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def verified_sources(repository):
    """Read an immutable, whitelisted snapshot before any system changes."""
    manifest_data = read_regular(repository / "checksums.json", 1024 * 1024)
    try:
        manifest = json.loads(manifest_data.decode("utf-8"))
    except (ValueError, UnicodeError) as error:
        raise SetupError("Invalid checksums.json: {}".format(error))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        raise SetupError("checksums.json must contain a files array")
    version = manifest.get("version")
    if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+){1,2}", version):
        raise SetupError("Invalid payload version in checksums.json")
    if len(manifest["files"]) != len(PAYLOAD):
        raise SetupError("Manifest must contain exactly the ten approved payload files")
    files = {"checksums.json": manifest_data}
    for entry in manifest["files"]:
        if not isinstance(entry, dict):
            raise SetupError("Invalid manifest entry")
        source, destination, digest = (entry.get(key) for key in ("source", "destination", "sha256"))
        if not isinstance(source, str) or source not in PAYLOAD or source in files:
            raise SetupError("Unexpected or duplicate source in manifest")
        if PAYLOAD[source] != destination or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise SetupError("Invalid destination or checksum: {}".format(source))
        data = read_regular(repository / source)
        if not data or hashlib.sha256(data).hexdigest() != digest:
            raise SetupError("SHA-256 mismatch: {}. Restore the official repository files.".format(source))
        files[source] = data
    installer = read_regular(repository / "install.py")
    if hashlib.sha256(installer).hexdigest() != INSTALLER_SHA256:
        raise SetupError("install.py does not match this bootstrap version. Restore matching repository files.")
    files["install.py"] = installer
    return version, files


def run(command, timeout=120, capture=False, env=None, allowed=(0,)):
    try:
        result = subprocess.run([str(value) for value in command], check=False,
                                timeout=timeout, env=env or dict(BASE_ENV),
                                stdout=subprocess.PIPE if capture else None,
                                stderr=subprocess.STDOUT if capture else None,
                                text=True)
    except subprocess.TimeoutExpired:
        raise SetupError("Command timed out after {} seconds: {}".format(timeout, command[0]))
    except OSError as error:
        raise SetupError("Cannot run {}: {}".format(command[0], error))
    if result.returncode not in allowed:
        detail = (result.stdout or "")[-2000:] if capture else "See output above."
        raise SetupError("{} exited {}. {}".format(command[0], result.returncode, detail.strip()))
    return result


def operating_system():
    values = {}
    # Ubuntu normally symlinks this fixed, system-owned read-only file.
    os_release = Path("/etc/os-release").resolve(strict=True)
    for line in read_regular(os_release, 65536).decode("utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key] = value.strip().strip('"').strip("'")
    supported = {"22.04": "jammy", "24.04": "noble", "26.04": "resolute"}
    version = values.get("VERSION_ID")
    if values.get("ID") != "ubuntu" or version not in supported:
        raise SetupError("Supported systems: Ubuntu 22.04 jammy, 24.04 noble, or 26.04 resolute only; detected {} {}.".format(
            values.get("ID", "unknown"), version or "unknown"))
    codename = supported[version]
    if values.get("VERSION_CODENAME", codename) != codename:
        raise SetupError("Ubuntu version and codename disagree")
    if os.uname().machine != "x86_64":
        raise SetupError("Only amd64/x86_64 is supported; detected {}.".format(os.uname().machine))
    architecture = run(["dpkg", "--print-architecture"], capture=True).stdout.strip()
    if architecture != "amd64":
        raise SetupError("Only dpkg architecture amd64 is supported; detected {}.".format(architecture))
    return version, codename


def account_or_none():
    try:
        return pwd.getpwnam(USERNAME)
    except KeyError:
        return None


def read_state():
    safe_path(STATE_DIR, missing_ok=True)
    safe_path(STATE_FILE, "file", missing_ok=True)
    if STATE_DIR.exists():
        info = STATE_DIR.stat()
        if info.st_uid != 0 or info.st_mode & 0o077:
            raise SetupError("Bootstrap state directory must be root-owned and private: {}".format(STATE_DIR))
    if not STATE_FILE.exists():
        if STATE_DIR.exists() and any(STATE_DIR.iterdir()):
            raise SetupError("Unrecognized nonempty bootstrap state directory: {}".format(STATE_DIR))
        return None
    for path in (STATE_DIR, STATE_FILE):
        info = path.stat()
        if info.st_uid != 0 or info.st_mode & 0o077:
            raise SetupError("Bootstrap provenance must be root-owned and private: {}".format(path))
    try:
        state = json.loads(read_regular(STATE_FILE, 65536).decode("utf-8"))
    except (ValueError, UnicodeError) as error:
        raise SetupError("Invalid bootstrap state: {}".format(error))
    if (not isinstance(state, dict) or state.get("format") != MAGIC or
            state.get("username") != USERNAME or state.get("home") != str(APP_HOME) or
            state.get("prefix") != str(PREFIX) or not isinstance(state.get("ready"), bool) or
            not isinstance(state.get("token"), str) or not re.fullmatch(r"[a-f0-9]{32}", state["token"]) or
            (state.get("uid") is not None and (type(state["uid"]) is not int or state["uid"] <= 0))):
        raise SetupError("Bootstrap state is unrecognized; no existing data will be reused.")
    return state


def validate_owned_directory(path, uid, missing_ok=False):
    safe_path(path, missing_ok=missing_ok)
    if path.exists():
        info = path.stat()
        if info.st_uid != uid or info.st_mode & 0o077:
            raise SetupError("Expected a private directory owned by {}: {}".format(USERNAME, path))


def validate_sudo_listing(returncode, output):
    """Accept only an explicit no-grants answer for the dedicated account.

    A successful `sudo -l -U` query can exit 0 even when the inspected user
    has no privileges. Query success is not a permission grant. BASE_ENV
    fixes the locale to C; ambiguous output must never authorize setup.
    """
    listing = (output or "").strip()
    hostname = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
    denied = r"User {} is not allowed to run sudo on {}\.".format(
        re.escape(USERNAME), hostname)
    if returncode in (0, 1) and re.fullmatch(denied, listing):
        return
    granted = r"User {} may run the following commands on {}:".format(
        re.escape(USERNAME), hostname)
    if re.search(r"^" + granted + r"$", listing, re.M):
        reason = "The dedicated forexresearch account has matching sudo policy entries; refusing to run."
    else:
        reason = "Cannot verify that the dedicated forexresearch account has no sudo privileges."
    raise SetupError(
        "{} Inspect with: LC_ALL=C sudo -n -l -U {}. Exit {}; output: {}".format(
            reason, USERNAME, returncode, listing[-2000:] or "<empty>"))


def validate_account(account, state):
    if (state is None or state.get("uid") != account.pw_uid or account.pw_uid == 0 or
            account.pw_dir != str(APP_HOME) or account.pw_shell not in ("/usr/sbin/nologin", "/sbin/nologin")):
        raise SetupError("Existing forexresearch account is not a verified dedicated bootstrap account.")
    try:
        group_name = grp.getgrgid(account.pw_gid).gr_name
    except KeyError:
        raise SetupError("Dedicated account primary group does not exist")
    if group_name != USERNAME or set(os.getgrouplist(USERNAME, account.pw_gid)) != {account.pw_gid}:
        raise SetupError("Dedicated account must have only its forexresearch primary group, without supplementary groups.")
    validate_owned_directory(APP_HOME, account.pw_uid, missing_ok=True)
    if os.geteuid() == 0:
        status = run(["passwd", "-S", USERNAME], capture=True).stdout.split()
        if len(status) < 2 or status[1] != "L":
            raise SetupError("Dedicated account password must remain locked.")
        sudo = shutil.which("sudo", path=BASE_ENV["PATH"])
        if sudo:
            result = run([sudo, "-n", "-l", "-U", USERNAME],
                         timeout=30, capture=True, allowed=(0, 1))
            validate_sudo_listing(result.returncode, result.stdout)


def owned_processes(uid):
    result = []
    for path in Path("/proc").iterdir():
        if path.name.isdecimal():
            try:
                if path.stat().st_uid == uid:
                    result.append(int(path.name))
            except FileNotFoundError:
                continue
    return result


def preflight_state(state):
    account = account_or_none()
    safe_path(APP_HOME, missing_ok=True)
    if state is None:
        if account is not None or APP_HOME.exists():
            raise SetupError("Account/home already exists without this bootstrap's provenance marker. Nothing will be adopted.")
        try:
            grp.getgrnam(USERNAME)
        except KeyError:
            pass
        else:
            raise SetupError("Group forexresearch already exists without bootstrap provenance.")
    elif account is None:
        if state.get("uid") is not None or APP_HOME.exists():
            raise SetupError("Bootstrap account is missing or state is inconsistent; existing data is preserved.")
    else:
        validate_account(account, state)
        if os.geteuid() == 0 and owned_processes(account.pw_uid):
            raise SetupError("The dedicated account already has running processes. Stop its existing session yourself before rerunning; this bootstrap will not kill it.")
        safe_path(PREFIX, missing_ok=True)
        if PREFIX.exists():
            validate_owned_directory(PREFIX, account.pw_uid)
            check_prefix_marker(state["token"])
        elif state["ready"]:
            raise SetupError("A completed installation's prefix is missing; refusing to silently recreate it.")
    return account


def wine_packages_ready():
    result = run(["dpkg-query", "-W", "-f=${Status}\t${Version}\n", "wine-stable"],
                 capture=True, allowed=(0, 1))
    match = re.search(r"^install ok installed\t(?:\d+:)?(\d+)\.", result.stdout or "", re.M)
    return bool(match and int(match.group(1)) >= 11 and WINE.is_file() and WINESERVER.is_file() and
                all(shutil.which(command, path=BASE_ENV["PATH"]) for command in ("Xvfb", "xvfb-run", "xauth")))


def check_mode(repository):
    failures = []
    phase("check", "Read-only inspection: no downloads, package changes, Wine launch, or account changes.")
    try:
        version, _ = verified_sources(repository)
        phase("check", "Repository payload {}: all ten hashes and install.py verified.".format(version))
    except (SetupError, OSError) as error:
        failures.append(str(error))
    try:
        version, codename = operating_system()
        phase("check", "Supported OS: Ubuntu {} {} amd64.".format(version, codename))
    except (SetupError, OSError) as error:
        failures.append(str(error))
    phase("check", "Current UID: {}; default installation requires UID 0.".format(os.geteuid()))
    phase("check", "Official Wine 11+ and display prerequisites installed: {}.".format(
        "yes" if wine_packages_ready() else "no / incomplete"))
    try:
        state = read_state()
        account = preflight_state(state)
        phase("check", "Bootstrap state: {}. Dedicated account: {}.".format(
            "ready" if state and state["ready"] else "incomplete" if state else "new",
            "verified" if account else "not created"))
        if state and state["ready"]:
            verify_mt5()
            phase("check", "Actual MT5 binaries and standard library: present.")
        elif state and account and PREFIX.exists():
            # An interrupted install can have an empty log.
            # Inspect only the designated target in the verified private prefix.
            phase("check", "Incomplete MT5 installation at {}".format(MT5_DIR))
            report_binaries()
    except PermissionError:
        phase("check", "Private bootstrap state requires root to inspect; rerun --check as root for that detail.")
    except (SetupError, OSError) as error:
        failures.append(str(error))
    for error in failures:
        phase("check", "BLOCKED: " + error)
    return 1 if failures else 0


def download(url, limit, destination=None):
    """HTTPS only, including redirects; no credentials, mirrors, or TLS bypass."""
    expected_host = urllib.parse.urlparse(url).hostname

    class OfficialRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, request, response, code, message, headers, new_url):
            parsed = urllib.parse.urlparse(new_url)
            if parsed.scheme != "https" or parsed.hostname != expected_host:
                raise SetupError("Refusing a download redirect outside the official HTTPS host")
            return super().redirect_request(request, response, code, message, headers, new_url)

    opener = urllib.request.build_opener(OfficialRedirect())
    request = urllib.request.Request(url, headers={"User-Agent": "ForexResearchBootstrap/1"})
    try:
        with opener.open(request, timeout=60) as response:
            if destination is None:
                data = response.read(limit + 1)
                if not data or len(data) > limit:
                    raise SetupError("Download is empty or too large: {}".format(url))
                return data
            safe_path(destination.parent)
            safe_path(destination, "file", missing_ok=True)
            temporary = None
            try:
                descriptor, name = tempfile.mkstemp(prefix=".download-", dir=str(destination.parent))
                temporary = Path(name)
                count, started = 0, time.monotonic()
                with os.fdopen(descriptor, "wb") as handle:
                    while True:
                        if time.monotonic() - started > 300:
                            raise SetupError("Official installer download exceeded five minutes")
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        count += len(chunk)
                        if count > limit:
                            raise SetupError("Official installer download is too large")
                        handle.write(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
                if count < 1024 * 1024:
                    raise SetupError("Official installer download is unexpectedly small")
                verify_pe(temporary)
                os.replace(str(temporary), str(destination))
                temporary = None
            finally:
                if temporary is not None:
                    temporary.unlink()
    except SetupError:
        raise
    except (OSError, ValueError) as error:
        raise SetupError("Official HTTPS download failed: {}. {}. Check DNS/outbound HTTPS and rerun.".format(url, error))


def source_text(codename):
    return ("Types: deb\nURIs: https://dl.winehq.org/wine-builds/ubuntu\nSuites: {}\n"
            "Components: main\nArchitectures: {}\n"
            "Signed-By: /etc/apt/keyrings/winehq-archive.key\n").format(
                codename, " ".join(WINE_SOURCE_ARCHITECTURES[codename]))


def canonical_source(data):
    lines = [line.strip() for line in data.decode("utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")]
    return "\n".join(lines) + "\n"


def validate_apt_sources(codename):
    target = Path("/etc/apt/sources.list.d/winehq-{}.sources".format(codename))
    safe_path(target, "file", missing_ok=True)
    candidates = [Path("/etc/apt/sources.list")]
    directory = Path("/etc/apt/sources.list.d")
    if directory.exists():
        candidates += list(directory.glob("*.list")) + list(directory.glob("*.sources"))
    for path in candidates:
        if not path.exists():
            continue
        data = read_regular(path, 1024 * 1024)
        active = canonical_source(data)
        if "dl.winehq.org" in active or path == target:
            if path != target or active != source_text(codename):
                raise SetupError("Existing WineHQ APT source needs manual review: {}. It will not be overwritten.".format(path))
            if not path.stat().st_mode & 0o004:
                raise SetupError("Existing WineHQ source is not readable by _apt: {}".format(path))
    safe_path(WINE_KEY, "file", missing_ok=True)
    if WINE_KEY.exists() and not WINE_KEY.stat().st_mode & 0o004:
        raise SetupError("Existing WineHQ key is not readable by _apt: {}".format(WINE_KEY))
    if WINE_KEY.parent.exists() and not WINE_KEY.parent.stat().st_mode & 0o001:
        raise SetupError("Existing APT keyring directory is not traversable by _apt: {}".format(WINE_KEY.parent))
    return target


def key_fingerprint(data):
    # gpg reads only our temporary input, with an isolated home and no key import.
    with tempfile.TemporaryDirectory(prefix="forex-wine-key-") as temporary:
        directory = Path(temporary)
        key = directory / "key"
        key.write_bytes(data)
        result = run(["gpg", "--batch", "--no-options", "--homedir", directory,
                      "--with-colons", "--show-keys", key], capture=True)
        fingerprints = [line.split(":")[9] for line in result.stdout.splitlines() if line.startswith("fpr:")]
        primary_keys = [line for line in result.stdout.splitlines() if line.startswith("pub:")]
        if len(primary_keys) != 1 or not fingerprints or fingerprints[0] != WINE_FINGERPRINT:
            raise SetupError("WineHQ signing key fingerprint changed; refuse to trust an unverified new key.")


def install_packages(codename):
    target = validate_apt_sources(codename)
    phase("packages", "Installing official WineHQ 11+ and a private virtual display; no system upgrade.")
    apt_env = dict(BASE_ENV, DEBIAN_FRONTEND="noninteractive")
    run(["apt-get", "update"], timeout=600, env=apt_env)
    run(["apt-get", "install", "-y", "--no-remove", "--no-install-recommends", "ca-certificates", "gnupg"],
        timeout=600, env=apt_env)
    key_data = download(WINE_KEY_URL, 1024 * 1024)
    key_fingerprint(key_data)
    remote_source = download("https://dl.winehq.org/wine-builds/ubuntu/dists/{0}/winehq-{0}.sources".format(codename), 65536)
    if canonical_source(remote_source) != source_text(codename):
        raise SetupError("Official WineHQ APT source format changed; refusing an unreviewed configuration.")
    if WINE_KEY.exists():
        key_fingerprint(read_regular(WINE_KEY, 1024 * 1024))
    else:
        safe_path(WINE_KEY.parent, missing_ok=True)
        WINE_KEY.parent.mkdir(mode=0o755, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="forex-wine-key-") as temporary:
            raw, binary = Path(temporary) / "winehq.asc", Path(temporary) / "winehq.gpg"
            raw.write_bytes(key_data)
            run(["gpg", "--batch", "--no-options", "--homedir", temporary,
                 "--dearmor", "--output", binary, raw], capture=True)
            atomic_write(WINE_KEY, read_regular(binary, 1024 * 1024), 0o644)
    if not target.exists():
        atomic_write(target, source_text(codename).encode("ascii"), 0o644)
    # Resolute's official WoW64 package is amd64-only; preserve existing foreign architectures.
    if "i386" in WINE_SOURCE_ARCHITECTURES[codename]:
        architectures = run(["dpkg", "--print-foreign-architectures"], capture=True).stdout.split()
        if "i386" not in architectures:
            run(["dpkg", "--add-architecture", "i386"])
    run(["apt-get", "update"], timeout=600, env=apt_env)
    for package in ("winehq-stable", "xvfb", "xauth", "fonts-liberation"):
        policy = run(["apt-cache", "policy", package], capture=True).stdout
        if not re.search(r"Candidate:\s*(?!\(none\))\S+", policy):
            raise SetupError("No APT candidate for {}. Enable the official Ubuntu '{}' universe component if needed, then rerun; Ubuntu sources were not rewritten.".format(package, codename))
    run(["apt-get", "install", "-y", "--no-remove", "--install-recommends", "winehq-stable", "xvfb", "xauth",
         "fonts-liberation", "fonts-dejavu-core"], timeout=1800, env=apt_env)
    if not wine_packages_ready():
        raise SetupError("WineHQ 11+ or required display tools are still unavailable after package installation.")


def create_owned_directory(path, account):
    validate_owned_directory(path, account.pw_uid, missing_ok=True)
    if not path.exists():
        path.mkdir(mode=0o700)
        os.chown(str(path), account.pw_uid, account.pw_gid)


def prepare_account(state):
    if state is None:
        STATE_DIR.mkdir(mode=0o700, exist_ok=True)
        state = {"format": MAGIC, "username": USERNAME, "home": str(APP_HOME),
                 "prefix": str(PREFIX), "token": uuid.uuid4().hex, "uid": None, "ready": False}
        atomic_write(STATE_FILE, json_bytes(state))
    account = account_or_none()
    if account is None:
        shell = next((str(path) for path in (Path("/usr/sbin/nologin"), Path("/sbin/nologin")) if path.is_file()), None)
        if shell is None:
            raise SetupError("nologin is missing; cannot create the dedicated account")
        run(["useradd", "--system", "--user-group", "--no-create-home", "--no-log-init",
             "--home-dir", APP_HOME, "--shell", shell, USERNAME])
        account = pwd.getpwnam(USERNAME)
        state["uid"] = account.pw_uid
        atomic_write(STATE_FILE, json_bytes(state))
    validate_account(account, state)
    create_owned_directory(APP_HOME, account)
    for name in ("staging", "downloads", "logs", "runtime", "xdg-config", "xdg-cache", "xdg-data"):
        create_owned_directory(APP_HOME / name, account)
    return state, account


def stage_sources(files, account):
    stage = Path(tempfile.mkdtemp(prefix="payload-", dir=str(APP_HOME / "staging")))
    os.chown(str(stage), account.pw_uid, account.pw_gid)
    for name, data in files.items():
        destination = stage / name
        for parent in reversed(destination.parent.parents):
            if parent == stage or stage in parent.parents:
                create_owned_directory(parent, account)
        create_owned_directory(destination.parent, account)
        atomic_write(destination, data)
        os.chown(str(destination), account.pw_uid, account.pw_gid)
    return stage


def check_prefix_marker(token):
    try:
        marker = json.loads(read_regular(PREFIX_MARKER, 65536).decode("utf-8"))
    except (ValueError, UnicodeError, FileNotFoundError) as error:
        raise SetupError("Existing prefix has no valid bootstrap marker: {}".format(error))
    if marker != {"format": MAGIC, "token": token, "prefix": str(PREFIX)}:
        raise SetupError("Existing prefix is not proven to belong to this bootstrap; refusing to reuse it.")


def verify_pe(path):
    safe_path(path, "file")
    if path.stat().st_size < 1024 * 1024:
        raise SetupError("Windows executable is unexpectedly small or truncated: {}".format(path))
    with path.open("rb") as handle:
        header = handle.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            raise SetupError("Missing or invalid Windows executable: {}".format(path))
        offset = struct.unpack_from("<I", header, 60)[0]
        if offset < 64 or offset > 1024 * 1024:
            raise SetupError("Invalid PE header offset: {}".format(path))
        handle.seek(offset)
        pe_header = handle.read(6)
        if len(pe_header) != 6 or pe_header[:4] != b"PE\0\0" or pe_header[4:] != b"\x64\x86":
            raise SetupError("Expected a native amd64 Windows executable: {}".format(path))


def binaries_present():
    try:
        for name in BINARIES:
            verify_pe(MT5_DIR / name)
        return True
    except (SetupError, OSError):
        return False


def report_binaries():
    for name in BINARIES:
        try:
            verify_pe(MT5_DIR / name)
            phase("check", "{}: verified amd64 executable".format(name))
        except (SetupError, OSError) as error:
            phase("check", "{}: {}".format(name, error))


def verify_mt5():
    for name in BINARIES:
        verify_pe(MT5_DIR / name)
    library = MT5_DIR / "MQL5/Include/Trade/Trade.mqh"
    if not read_regular(library, 1024 * 1024):
        raise SetupError("MT5's actual standard library is empty: {}".format(library))


def headless_graphics():
    """Limit software rendering to the unprivileged Xvfb setup process."""
    settings = {"LIBGL_ALWAYS_SOFTWARE": "true"}
    # Keep normal driver discovery unless an amd64 Mesa CPU driver is installed.
    if not LAVAPIPE.is_file() or not os.access(LAVAPIPE, os.R_OK):
        return settings
    for name in ("lvp_icd.x86_64.json", "lvp_icd.json"):
        manifest = VULKAN_ICD_DIR / name
        if not manifest.is_file():
            continue
        try:
            data = json.loads(read_regular(manifest, 65536).decode("utf-8"))
        except (SetupError, ValueError, OSError):
            continue
        icd = data.get("ICD") if isinstance(data, dict) else None
        if not isinstance(icd, dict) or icd.get("library_path") not in (str(LAVAPIPE), LAVAPIPE.name):
            continue
        settings["VK_DRIVER_FILES"] = str(manifest)
        settings["VK_ICD_FILENAMES"] = str(manifest)
        break
    return settings


def wine_environment():
    environment = dict(BASE_ENV)
    for key in ("DISPLAY", "XAUTHORITY"):
        if not os.environ.get(key):
            raise SetupError("Private Xvfb did not provide {}".format(key))
        environment[key] = os.environ[key]
    environment.update(headless_graphics())
    environment.update({"WINEPREFIX": str(PREFIX), "WINEARCH": "wow64", "WINEDEBUG": "fixme-all",
                        "WINEDLLOVERRIDES": "mscoree,mshtml,winemenubuilder.exe=",
                        "XDG_CONFIG_HOME": str(APP_HOME / "xdg-config"),
                        "XDG_CACHE_HOME": str(APP_HOME / "xdg-cache"),
                        "XDG_DATA_HOME": str(APP_HOME / "xdg-data"),
                        "XDG_RUNTIME_DIR": str(APP_HOME / "runtime"),
                        "TMPDIR": str(APP_HOME / "runtime")})
    return environment


def stop_prefix(environment, via_runuser=False):
    if environment.get("WINEPREFIX") != str(PREFIX):
        raise SetupError("Refusing to stop Wine outside the dedicated prefix.")
    launcher = ["runuser", "--user", USERNAME, "--"] if via_runuser else []
    # Wine 11 can return 1 silently from -k when the server already exited.
    # Never accept diagnostics on failure or a failed/timed-out wait.
    result = run(launcher + [WINESERVER, "-k"], timeout=30, env=environment,
                 capture=True, allowed=(0, 1))
    if result.returncode == 1 and (result.stdout or "").strip():
        raise SetupError("wineserver -k failed: {}".format(result.stdout.strip()[-1000:]))
    try:
        run(launcher + [WINESERVER, "-w"], timeout=30, env=environment, capture=True)
    except SetupError as error:
        raise SetupError("wineserver -w did not confirm shutdown: {}".format(error)) from error


@contextlib.contextmanager
def wine_session(environment):
    """Stop only this prefix, then reap its direct children even on timeout."""
    children = []

    def launch(arguments, output):
        process = subprocess.Popen([str(WINE)] + [str(value) for value in arguments],
                                   env=environment, stdout=output, stderr=subprocess.STDOUT)
        children.append(process)
        return process

    def close():
        errors = []
        try:
            stop_prefix(environment)
        except (SetupError, OSError) as error:
            errors.append(str(error))
        for process in children:
            if process.returncode is not None:
                continue
            try:
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired) as error:
                errors.append("Wine launcher: {}".format(error))
        if errors:
            raise SetupError("Wine cleanup failed: {}".format(" / ".join(errors)))

    try:
        yield launch
    except BaseException:
        try:
            close()
        except SetupError as error:
            phase("error", str(error))
        raise
    else:
        close()


def run_wine(arguments, launch, logfile, timeout, allowed=(0,)):
    phase("mt5", "Running {} (up to {} seconds).".format(Path(str(arguments[0])).name, timeout))
    with logfile.open("ab") as output:
        process = launch(arguments, output)
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise SetupError("{} timed out after {} seconds. See {}".format(
                Path(str(arguments[0])).name, timeout, logfile))
    if code not in allowed:
        raise SetupError("Wine step exited {}. See {}".format(code, logfile))
    return code


def wait_for(predicate, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(2)
    return predicate()


def worker(args):
    account = pwd.getpwnam(USERNAME)
    if os.geteuid() == 0 or os.geteuid() != account.pw_uid or os.getuid() != account.pw_uid:
        raise SetupError("Internal worker must run only as the unprivileged forexresearch account")
    if not args.token or not re.fullmatch(r"[a-f0-9]{32}", args.token):
        raise SetupError("Invalid internal bootstrap token")
    stage = safe_path(Path(args.stage))
    if stage.parent != APP_HOME / "staging":
        raise SetupError("Internal staging directory is outside the dedicated home")
    validate_owned_directory(APP_HOME, account.pw_uid)
    verified_sources(stage)
    if PREFIX.exists():
        validate_owned_directory(PREFIX, account.pw_uid)
        check_prefix_marker(args.token)
    elif args.ready:
        raise SetupError("Completed installation prefix is missing")
    else:
        PREFIX.mkdir(mode=0o700)
        atomic_write(PREFIX_MARKER, json_bytes({"format": MAGIC, "token": args.token, "prefix": str(PREFIX)}))
    if args.ready:
        verify_mt5()
        phase("mt5", "Completed private installation verified; no Wine/MT5 launch on this rerun.")
    else:
        initialize_mt5()
    phase("payload", "Installing the ten verified research files as their dedicated owner.")
    run(["/usr/bin/python3", "-I", stage / "install.py", "--mt5-dir", MT5_DIR], timeout=120)
    if args.ready:
        phase("complete", "Research payload updated without launching MT5 or changing account/trading settings.")
    else:
        phase("complete", "MT5 is stopped. This bootstrap supplied no account credentials and initialized Expert trading disabled.")


def initialize_mt5():
    environment = wine_environment()
    phase("graphics", "Software OpenGL for private Xvfb. Vulkan driver: {}".format(
        environment.get("VK_DRIVER_FILES", "system discovery (Lavapipe unavailable)")))
    log = APP_HOME / "logs" / ("setup-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:8] + ".log")
    phase("mt5", "Unprivileged initialization log: {}".format(log))
    with wine_session(environment) as launch:
        run_wine(["wineboot", "--init"], launch, log, 180)
        if not binaries_present():
            installer = APP_HOME / "downloads/orocapitalgroup5setup.exe"
            phase("download", "Downloading the official ORO installer over HTTPS.")
            download(ORO_URL, 64 * 1024 * 1024, destination=installer)
            phase("download", "Installer SHA-256: {}".format(hashlib.sha256(read_regular(installer, 64 * 1024 * 1024)).hexdigest()))
            code = run_wine([installer, "/auto", r"/path:C:\MT5-Research"], launch, log, 600, allowed=(0, 1))
            phase("mt5", "ORO installer exit code {}. Checking the three executables.".format(code))
            if not wait_for(binaries_present, 120):
                report_binaries()
                raise SetupError("ORO installer exited {}. MT5 verification failed. See {}".format(code, log))
            phase("mt5", "Verified terminal64.exe, MetaEditor64.exe and metatester64.exe.")
    # The installer session has stopped. Launch only the verified research terminal.
    with wine_session(environment) as launch:
        config = MT5_DIR / "research-init.ini"
        if config.exists() and read_regular(config, 65536) != SAFE_INIT:
            raise SetupError("Existing initialization config differs from this bootstrap; it will not be overwritten.")
        if not config.exists():
            atomic_write(config, SAFE_INIT)
        with log.open("ab") as output:
            launch([MT5_DIR / "terminal64.exe", "/portable",
                    r"/config:C:\MT5-Research\research-init.ini"], output)
            library = MT5_DIR / "MQL5/Include/Trade/Trade.mqh"
            if not wait_for(lambda: library.is_file() and library.stat().st_size > 0, 120):
                raise SetupError("MT5 did not create its real standard library within two minutes. See {}".format(log))
            verify_mt5()
            phase("mt5", "MT5 created its genuine MQL5 standard library with Expert trading disabled.")


def cleanup_failed_worker(process, state):
    cleanup_errors = []
    try:
        # Stop the launcher first so it cannot start another Wine process during cleanup.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        cleanup_errors.append("worker/display group: {}".format(error))
    finally:
        # Wine can daemonize outside that process group; stop only our proven prefix.
        try:
            if not state["ready"] and PREFIX.exists():
                check_prefix_marker(state["token"])
                cleanup_environment = dict(BASE_ENV, WINEPREFIX=str(PREFIX))
                stop_prefix(cleanup_environment, via_runuser=True)
        except (SetupError, OSError) as error:
            cleanup_errors.append("prefix cleanup failed: {}".format(error))
    if cleanup_errors:
        raise SetupError("Worker cleanup incomplete: {}. Inspect the dedicated runtime before retrying.".format("; ".join(cleanup_errors)))


def run_worker(script, stage, state):
    arguments = ["/usr/bin/python3", "-I", "-", "--worker", "--stage", str(stage), "--token", state["token"]]
    if state["ready"]:
        arguments.append("--ready")
    else:
        arguments = ["xvfb-run", "--auto-servernum", "--server-args=-screen 0 1280x800x24 -nolisten tcp",
                     "--error-file=" + str(APP_HOME / "logs/xvfb.log")] + arguments
    command = ["runuser", "--user", USERNAME, "--"] + arguments
    environment = dict(BASE_ENV, TMPDIR=str(APP_HOME / "runtime"))
    process = subprocess.Popen(command, env=environment, cwd=str(APP_HOME),
                               stdin=subprocess.PIPE, start_new_session=True)
    try:
        process.stdin.write(script)
        process.stdin.close()
        code = process.wait(timeout=1500)
    except (subprocess.TimeoutExpired, KeyboardInterrupt, BrokenPipeError):
        cleanup_failed_worker(process, state)
        raise SetupError("Bootstrap worker was interrupted or timed out. Its own runtime was stopped; rerun --check before retrying.")
    if code != 0:
        cleanup_failed_worker(process, state)
        raise SetupError("Unprivileged setup worker exited {}. See the phase error above and {}.".format(code, APP_HOME / "logs"))


@contextlib.contextmanager
def setup_lock():
    path = Path("/run/lock/forex-research-bootstrap.lock")
    safe_path(path, "file", missing_ok=True)
    descriptor = os.open(str(path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        if os.fstat(descriptor).st_uid != 0:
            raise SetupError("Bootstrap lock is not root-owned")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SetupError("Another bootstrap is already running")
        yield
    finally:
        os.close(descriptor)


def bootstrap(repository):
    version, files = verified_sources(repository)
    script = read_regular(repository / "setup_ubuntu.py", 1024 * 1024)
    ubuntu, codename = operating_system()
    if os.geteuid() != 0:
        raise SetupError("Run this bootstrap as root. Read-only inspection is available with --check.")
    phase("preflight", "Verified payload {}; Ubuntu {} {} amd64.".format(version, ubuntu, codename))
    for command in ("apt-get", "apt-cache", "dpkg-query", "runuser", "useradd", "passwd"):
        if not shutil.which(command, path=BASE_ENV["PATH"]):
            raise SetupError("Required Ubuntu host tool is missing: {}".format(command))
    with setup_lock():
        state = read_state()
        account = preflight_state(state)
        required_space = 128 * 1024 * 1024 if state and state["ready"] else 3 * 1024 * 1024 * 1024
        if shutil.disk_usage("/var/lib").free < required_space:
            raise SetupError("Insufficient space under /var/lib; need at least {} MiB free.".format(required_space // (1024 * 1024)))
        if state and state["ready"]:
            verify_mt5()
            validate_owned_directory(APP_HOME / "staging", account.pw_uid)
        else:
            if not wine_packages_ready():
                install_packages(codename)
            state, account = prepare_account(state)
        stage = stage_sources(files, account)
        phase("isolation", "All Wine/MT5 execution uses {} (UID {}), never root.".format(USERNAME, account.pw_uid))
        run_worker(script, stage, state)
        if not wait_for(lambda: not owned_processes(account.pw_uid), 15):
            raise SetupError("Dedicated runtime still has processes after worker completion; refusing to mark the installation ready. Inspect {} before retrying.".format(APP_HOME / "logs"))
        state["ready"] = True
        state["payload_version"] = version
        atomic_write(STATE_FILE, json_bytes(state))
        phase("complete", "Research files installed. Actual MT5 data root: {}".format(MT5_DIR))
        phase("complete", "No background service or network display was created. Account login and research testing remain separate manual steps.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="read-only local prerequisites/provenance report; any UID")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--stage", help=argparse.SUPPRESS)
    parser.add_argument("--token", help=argparse.SUPPRESS)
    parser.add_argument("--ready", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.worker:
            if args.check or not args.stage:
                raise SetupError("Invalid internal worker arguments")
            worker(args)
            return 0
        if args.stage or args.token or args.ready:
            raise SetupError("Internal options must not be used directly")
        repository = Path(os.path.abspath(__file__)).parent
        if args.check:
            return check_mode(repository)
        bootstrap(repository)
        return 0
    except (SetupError, OSError, ValueError) as error:
        phase("error", str(error))
        phase("error", "Existing data is preserved. Correct the reported prerequisite and rerun the same command.")
        return 1
    except KeyboardInterrupt:
        phase("error", "Interrupted. Run --check before retrying.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
