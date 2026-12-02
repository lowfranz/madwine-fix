from __future__ import annotations

import pathlib
import subprocess
import threading
import time

from madwine_fix.patcher import DEFAULT_CDN_BASE, fetch_json, is_valid_pe, sync_all
from madwine_fix.paths import MadwineLayout, resolve_layout


def _stable_unpatched_versions(
    layout: MadwineLayout,
    manifest_version: str,
    last_sizes: dict[pathlib.Path, int],
) -> list[pathlib.Path]:
    versions_dir = layout.roblox_versions_dir
    if versions_dir is None or not versions_dir.is_dir():
        return []

    ready: list[pathlib.Path] = []
    for ver in versions_dir.iterdir():
        if not ver.is_dir() or not ver.name.startswith("version-"):
            continue
        dll = ver / "RobloxPlayerBeta.dll"
        if not dll.is_file():
            continue
        ver_file = ver / "Madium.version"
        if ver_file.is_file() and ver_file.read_text(encoding="utf-8").strip() == manifest_version:
            continue

        cur_size = dll.stat().st_size
        prev_size = last_sizes.get(ver)
        last_sizes[ver] = cur_size
        if prev_size is not None and prev_size == cur_size and is_valid_pe(dll):
            ready.append(ver)
    return ready


def _watch_versions(
    stop_event: threading.Event,
    prefix_override: pathlib.Path | None,
    cdn_base: str,
    interval_sec: float = 3.0,
) -> None:
    last_sizes: dict[pathlib.Path, int] = {}
    manifest_version = ""
    while not stop_event.wait(interval_sec):
        try:
            layout = resolve_layout(prefix_override=prefix_override)
            if layout.madium_dir is None:
                continue
            if not manifest_version:
                manifest = fetch_json(f"{cdn_base.rstrip('/')}/manifest.json")
                manifest_version = str(manifest["version"])
            for ver_dir in _stable_unpatched_versions(layout, manifest_version, last_sizes):
                sync_all(layout.madium_dir, ver_dir, cdn_base=cdn_base)
                print(f"[madwine-fix] patched {ver_dir.name} ({manifest_version})", flush=True)
        except Exception as exc:
            print(f"[madwine-fix] watch warning: {exc}", flush=True)


def run_appimage(
    appimage: pathlib.Path,
    extra_args: list[str],
    prefix_override: pathlib.Path | None = None,
    cdn_base: str = DEFAULT_CDN_BASE,
    sync_first: bool = True,
    watch: bool = True,
) -> int:
    layout = resolve_layout(prefix_override=prefix_override)
    if sync_first and layout.madium_dir is not None and layout.roblox_version_dir is not None:
        try:
            report = sync_all(layout.madium_dir, layout.roblox_version_dir, cdn_base=cdn_base)
            state = "updated" if report.updated_patch or report.updated_helpers else "up-to-date"
            print(f"[madwine-fix] sync {state} ({report.roblox_version_dir.name}, v{report.manifest_version})")
        except Exception as exc:
            print(f"[madwine-fix] pre-launch sync warning: {exc}")

    stop_event = threading.Event()
    watcher: threading.Thread | None = None
    if watch:
        watcher = threading.Thread(
            target=_watch_versions,
            args=(stop_event, prefix_override, cdn_base),
            daemon=True,
        )
        watcher.start()

    try:
        try:
            proc = subprocess.Popen([str(appimage), *extra_args])
        except OSError:
            proc = subprocess.Popen([str(appimage), "--appimage-extract-and-run", *extra_args])
        rc = proc.wait()
        if rc == 127:
            time.sleep(0.1)
        return rc
    finally:
        stop_event.set()
        if watcher is not None:
            watcher.join(timeout=1.0)
