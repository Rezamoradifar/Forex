#!/usr/bin/env python3
"""Install the verified demo research files into an existing MT5 data folder.

This program only copies files. It does not launch MT5, connect an account,
attach a robot to a chart, or change terminal/account settings.
Python 3.8 or newer; standard library only.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
from datetime import datetime, timezone
import uuid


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
MAX_FILE_BYTES = 16 * 1024 * 1024


class InstallError(Exception):
    """An expected installation/preflight failure."""


def absolute_path(value):
    path = Path(value).expanduser()
    if ".." in path.parts:
        raise InstallError("Use a path without '..': {}".format(path))
    return Path(os.path.abspath(str(path)))


def check_path(path, kind, missing_ok=False):
    """Reject symlinks/reparse points in the complete path, including parents."""
    path = absolute_path(path)
    parts = list(reversed(path.parents)) + [path]
    for index, part in enumerate(parts):
        try:
            info = part.lstat()
        except FileNotFoundError:
            if missing_ok:
                continue
            raise InstallError("Required path does not exist: {}".format(part))
        reparse = getattr(info, "st_file_attributes", 0) & 0x400
        if stat.S_ISLNK(info.st_mode) or reparse:
            raise InstallError("Symlink or reparse-point paths are not supported: {}".format(part))
        expected = "directory" if index < len(parts) - 1 or kind == "directory" else "file"
        valid = stat.S_ISDIR(info.st_mode) if expected == "directory" else stat.S_ISREG(info.st_mode)
        if not valid:
            raise InstallError("Expected a regular {}: {}".format(expected, part))
    return path


def read_file(path, limit=MAX_FILE_BYTES):
    path = check_path(path, "file")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(path), flags)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise InstallError("Not a regular file, or file too large: {}".format(path))
        data = handle.read(limit + 1)
        if len(data) > limit:
            raise InstallError("File too large: {}".format(path))
        return data


def relative_path(value):
    if not isinstance(value, str) or not value or any(c in value for c in ("\\", ":", "\x00")):
        raise InstallError("Invalid manifest path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or str(path) != value:
        raise InstallError("Invalid manifest path: {!r}".format(value))
    return value


def build_plan(repository, target):
    manifest_path = repository / "checksums.json"
    manifest = json.loads(read_file(manifest_path, 1024 * 1024).decode("utf-8"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        raise InstallError("checksums.json must contain a files array")
    version = manifest.get("version")
    if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+){1,2}", version):
        raise InstallError("checksums.json has an invalid version")
    if len(manifest["files"]) != len(PAYLOAD):
        raise InstallError("Manifest must contain exactly the ten research payload files")

    seen = set()
    plan = []
    for entry in manifest["files"]:
        if not isinstance(entry, dict):
            raise InstallError("Invalid manifest entry")
        source = relative_path(entry.get("source"))
        destination = relative_path(entry.get("destination"))
        digest = entry.get("sha256")
        if source in seen or source not in PAYLOAD or PAYLOAD[source] != destination:
            raise InstallError("Unexpected or duplicate payload mapping: {}".format(source))
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise InstallError("Invalid SHA-256 for {}".format(source))
        data = read_file(repository / source)
        if not data or hashlib.sha256(data).hexdigest() != digest:
            raise InstallError("SHA-256 verification failed: {}".format(source))
        path = check_path(target / destination, "file", missing_ok=True)
        old_data = read_file(path) if path.exists() else None
        action = "unchanged" if old_data == data else "update" if old_data is not None else "install"
        plan.append({"source": source, "destination": destination, "path": path,
                     "data": data, "old_data": old_data, "action": action})
        seen.add(source)

    # Validate every possible output before creating directories or writing files.
    check_path(target / "Reports", "directory", missing_ok=True)
    check_path(target / "ResearchBackups", "directory", missing_ok=True)
    check_path(target / ".forex-research-install.lock", "file", missing_ok=True)
    return version, plan


def make_directory(path):
    check_path(path, "directory", missing_ok=True)
    path.mkdir(parents=True, exist_ok=True)
    check_path(path, "directory")


def atomic_write(path, data):
    make_directory(path.parent)
    check_path(path, "file", missing_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".forex-install-", dir=str(path.parent), delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        check_path(path.parent, "directory")
        check_path(path, "file", missing_ok=True)
        os.replace(str(temporary), str(path))
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink()


def install(target, plan):
    lock = target / ".forex-research-install.lock"
    try:
        descriptor = os.open(str(lock), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise InstallError("Installation lock exists: {}. If an earlier installer was interrupted, "
                           "confirm it has stopped before removing this lock.".format(lock))
    os.close(descriptor)
    changed = [item for item in plan if item["action"] != "unchanged"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    backup_root = target / "ResearchBackups" / stamp
    try:
        # Recheck the whole destination snapshot before the first payload write.
        for item in plan:
            path = check_path(item["path"], "file", missing_ok=True)
            current = read_file(path) if path.exists() else None
            if current != item["old_data"]:
                raise InstallError("Destination changed during preflight; run again: {}".format(path))
        for item in changed:
            if item["old_data"] is not None:
                backup = backup_root / item["destination"]
                atomic_write(backup, item["old_data"])
                print("BACKUP {}".format(backup))
        make_directory(target / "Reports")
        for item in changed:
            atomic_write(item["path"], item["data"])
        return len(changed)
    finally:
        lock.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mt5-dir", required=True,
                        help="Existing MT5 data folder containing MQL5 (File > Open Data Folder in MT5)")
    parser.add_argument("--dry-run", action="store_true", help="Verify files and show mappings without writing anything")
    args = parser.parse_args(argv)
    try:
        repository = check_path(Path(__file__).absolute(), "file").parent
        target = check_path(absolute_path(args.mt5_dir), "directory")
        check_path(target / "MQL5", "directory")
        if os.name == "posix" and target.stat().st_uid != os.geteuid():
            raise InstallError("Run as the owner of the MT5 data folder (UID {}); current UID is {}. "
                               "This installer does not change file ownership.".format(
                                   target.stat().st_uid, os.geteuid()))
        version, plan = build_plan(repository, target)
        print("Forex Research Demo {}".format(version))
        print("MT5 data folder: {}".format(target))
        print("All ten payload SHA-256 hashes verified.")
        for item in plan:
            print("{} {} -> {}".format(item["action"].upper(), item["source"], item["path"]))
        if args.dry_run:
            print("Dry run completed. No files written.")
            return 0
        count = install(target, plan)
        print("Installation completed: {} file(s) written, {} unchanged.".format(count, len(plan) - count))
        print("MT5 was not launched. No account or terminal trading settings were changed.")
        print("Research configuration: {}".format(target / "ResearchConfigs/ORO-EURUSD-Smoke.ini"))
        return 0
    except (InstallError, OSError, ValueError, UnicodeError) as error:
        print("ERROR: {}".format(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
