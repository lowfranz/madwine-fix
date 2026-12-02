from __future__ import annotations

import argparse
import hashlib
import os
import pathlib
import sys

from madwine_fix.launcher import run_appimage
from madwine_fix.patcher import (
    DEFAULT_CDN_BASE,
    fetch_json,
    fetch_to_file,
    is_valid_pe,
    sha256_file,
    sync_all,
)
from madwine_fix.paths import MadwineLayout, resolve_layout
from madwine_fix.tls_probe import find_proton_crypt32, inspect_crypt32

UPSTREAM_LATEST_RELEASE = "https://api.github.com/repos/Ring0lw/madwine/releases/latest"


def _status_line(ok: bool, label: str, detail: str) -> str:
    tag = "[OK]" if ok else "[FAIL]"
    return f"{tag:6s} {label}: {detail}"


def _cmd_doctor(args: argparse.Namespace) -> int:
    layout: MadwineLayout = resolve_layout(
        prefix_override=args.prefix,
        appimage_override=args.appimage,
    )
    ok = True

    print(_status_line(layout.drive_c.is_dir(), "prefix", str(layout.prefix_dir)))
    ok &= layout.drive_c.is_dir()

    if layout.appimage_path is not None:
        print(f"[INFO] appimage: {layout.appimage_path}")
    else:
        print("[WARN] appimage: not found (run 'madwine-fix fetch-appimage' if needed)")

    if layout.proton_dir is not None:
        probe = inspect_crypt32(find_proton_crypt32(layout.proton_dir))
        if probe.has_ip_san_support:
            print(f"[OK]   proton crypt32: IP-SAN supported ({', '.join(probe.imported_ip_funcs)})")
        else:
            print(f"[WARN] proton crypt32: missing IP-SAN support in {layout.proton_dir.name} (madwine-fix needed)")
    else:
        print("[INFO] proton: not configured in config.json")

    if layout.madium_dir is None:
        print(_status_line(False, "madium_dir", "AppData/Local/Madium not found in prefix"))
        return 1

    madium_exe = layout.madium_dir / "Bin" / "Madium.exe"
    has_exe = is_valid_pe(madium_exe)
    print(_status_line(has_exe, "Madium.exe", str(madium_exe)))
    ok &= has_exe

    lsp_exe = layout.madium_dir / "Bin" / "lsp" / "luau-lsp.exe"
    has_lsp = is_valid_pe(lsp_exe)
    print(_status_line(has_lsp, "luau-lsp.exe", str(lsp_exe)))
    ok &= has_lsp

    mcp_exe = layout.madium_dir / "MCP" / "madium-mcp.exe"
    has_mcp = is_valid_pe(mcp_exe)
    print(_status_line(has_mcp, "madium-mcp.exe", str(mcp_exe)))
    ok &= has_mcp

    ver_dir = layout.roblox_version_dir
    if ver_dir is None:
        print(_status_line(False, "roblox_version", "no Roblox version directory found"))
        return 1
    print(_status_line(True, "roblox_version", f"{ver_dir.name} ({ver_dir})"))

    has_old = (ver_dir / "RobloxPlayerBeta_old.dll").is_file()
    print(_status_line(has_old, "backup", "RobloxPlayerBeta_old.dll"))
    ok &= has_old

    ver_file = ver_dir / "Madium.version"
    installed_ver = ver_file.read_text(encoding="utf-8").strip() if ver_file.is_file() else ""
    print(_status_line(bool(installed_ver), "Madium.version", installed_ver or "missing"))
    ok &= bool(installed_ver)

    has_cache_marker = (ver_dir / "Madium.cache-added").is_file() or (ver_dir / "cache_old.bin").is_file()
    print(_status_line(has_cache_marker, "cache_marker", "Madium.cache-added / cache_old.bin"))
    ok &= has_cache_marker

    if not args.offline:
        try:
            manifest = fetch_json(f"{args.cdn.rstrip('/')}/manifest.json")
            manifest_ver = str(manifest["version"])
            ver_match = installed_ver == manifest_ver
            print(_status_line(ver_match, "manifest_version", f"installed={installed_ver or '-'} remote={manifest_ver}"))
            ok &= ver_match

            for entry in manifest.get("files", []):
                if not isinstance(entry, dict):
                    continue
                name = str(entry["name"])
                p = ver_dir / name
                match = p.is_file() and p.stat().st_size == int(entry["size"]) and sha256_file(p) == str(entry["sha256"]).lower()
                print(_status_line(match, f"sha256:{name}", str(entry["sha256"]) if match else "mismatch or missing"))
                ok &= match
        except Exception as exc:
            print(_status_line(False, "manifest", str(exc)))
            return 1
    else:
        for name in ("Madium.dll", "RobloxPlayerBeta.dll", "cache.bin"):
            present = (ver_dir / name).is_file()
            print(_status_line(present, f"file:{name}", "present" if present else "missing"))
            ok &= present

    return 0 if ok else 1


def _cmd_sync(args: argparse.Namespace) -> int:
    layout = resolve_layout(prefix_override=args.prefix)
    if layout.madium_dir is None:
        print("[FAIL] AppData/Local/Madium not found in prefix. Open Madwine and install Madium first.")
        return 1
    if layout.roblox_version_dir is None:
        print("[FAIL] No Roblox version directory found in prefix. Launch Roblox once first.")
        return 1

    report = sync_all(
        madium_dir=layout.madium_dir,
        roblox_ver_dir=layout.roblox_version_dir,
        cdn_base=args.cdn,
        update_helpers=args.update_helpers,
    )
    print(f"[OK] target: {report.roblox_version_dir.name}")
    print(f"[OK] manifest version: {report.manifest_version}")
    print(f"[OK] patch updated: {'yes' if report.updated_patch else 'already up to date'}")
    print(f"[OK] helpers updated: {'yes' if report.updated_helpers else 'already valid'}")
    return 0


def _cmd_fetch_appimage(args: argparse.Namespace) -> int:
    release = fetch_json(UPSTREAM_LATEST_RELEASE)
    assets = release.get("assets")
    if not isinstance(assets, list):
        print("[FAIL] No release assets found in Ring0lw/madwine")
        return 1

    chosen = next(
        (a for a in assets if isinstance(a, dict) and str(a.get("name", "")).endswith("_amd64.AppImage")),
        None,
    )
    if chosen is None:
        print("[FAIL] No amd64 AppImage asset in latest Ring0lw/madwine release")
        return 1

    dest_dir = args.dest
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / str(chosen["name"])
    url = str(chosen["browser_download_url"])

    expected_sha = ""
    digest = chosen.get("digest")
    if isinstance(digest, str) and digest.startswith("sha256:"):
        expected_sha = digest.split(":", 1)[1].lower()

    if dest.is_file() and expected_sha and sha256_file(dest) == expected_sha:
        print(f"[OK] already up to date: {dest}")
        return 0

    tmp = dest.with_suffix(".AppImage.part")
    print(f"[INFO] downloading {url} -> {dest}")
    fetch_to_file(url, tmp, timeout=300)
    if expected_sha:
        actual = hashlib.sha256(tmp.read_bytes()).hexdigest()
        if actual != expected_sha:
            tmp.unlink(missing_ok=True)
            print(f"[FAIL] sha256 mismatch: {actual} != {expected_sha}")
            return 1
    tmp.replace(dest)
    dest.chmod(0o755)
    print(f"[OK] installed {dest}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    layout = resolve_layout(prefix_override=args.prefix, appimage_override=args.appimage)
    if layout.appimage_path is None:
        print("[FAIL] Madwine AppImage not found. Run 'madwine-fix fetch-appimage' or pass --appimage.")
        return 1

    extra = list(args.extra)
    if extra and extra[0] == "--":
        extra = extra[1:]

    return run_appimage(
        appimage=layout.appimage_path,
        extra_args=extra,
        prefix_override=args.prefix,
        cdn_base=args.cdn,
        sync_first=not args.no_sync,
        watch=not args.no_watch,
    )


def _cmd_desktop(args: argparse.Namespace) -> int:
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = pathlib.Path(xdg_data) if xdg_data else pathlib.Path.home() / ".local" / "share"
    apps_dir = base / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)

    icon_path = base / "madwine" / "icon.png"
    exec_bin = args.bin_path or (pathlib.Path.home() / ".local" / "bin" / "madwine-fix")
    desktop_file = apps_dir / "madwine-fix.desktop"

    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=Madwine Fix",
        "Comment=Run Madwine with automatic Madium CDN/LSP/MCP sync",
        f'Exec="{exec_bin}" run',
        "Categories=Game;",
        "Terminal=false",
        "StartupWMClass=madwine",
    ]
    if icon_path.is_file():
        lines.insert(5, f"Icon={icon_path}")

    desktop_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[OK] wrote {desktop_file}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="madwine-fix",
        description="Sync Madium CDN, Luau LSP, and MCP files on Linux for Madwine",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Download and verify Madium patch + LSP/MCP binaries")
    p_sync.add_argument("--prefix", type=pathlib.Path, default=None)
    p_sync.add_argument("--cdn", default=DEFAULT_CDN_BASE)
    p_sync.add_argument("--update-helpers", action="store_true", help="Re-download luau-lsp.exe and madium-mcp.exe")
    p_sync.set_defaults(func=_cmd_sync)

    p_doc = sub.add_parser("doctor", help="Check prefix, Proton IP-SAN support, and SHA-256 integrity")
    p_doc.add_argument("--prefix", type=pathlib.Path, default=None)
    p_doc.add_argument("--appimage", type=pathlib.Path, default=None)
    p_doc.add_argument("--cdn", default=DEFAULT_CDN_BASE)
    p_doc.add_argument("--offline", action="store_true", help="Skip live manifest.json fetch")
    p_doc.set_defaults(func=_cmd_doctor)

    p_run = sub.add_parser("run", help="Sync files, launch official Madwine AppImage, and watch for updates")
    p_run.add_argument("--prefix", type=pathlib.Path, default=None)
    p_run.add_argument("--appimage", type=pathlib.Path, default=None)
    p_run.add_argument("--cdn", default=DEFAULT_CDN_BASE)
    p_run.add_argument("--no-sync", action="store_true")
    p_run.add_argument("--no-watch", action="store_true")
    p_run.add_argument("extra", nargs=argparse.REMAINDER)
    p_run.set_defaults(func=_cmd_run)

    p_fetch = sub.add_parser("fetch-appimage", help="Download official Madwine AppImage from Ring0lw/madwine")
    p_fetch.add_argument("--dest", type=pathlib.Path, default=pathlib.Path.home() / "Applications")
    p_fetch.set_defaults(func=_cmd_fetch_appimage)

    p_desk = sub.add_parser("desktop", help="Install madwine-fix.desktop launcher entry")
    p_desk.add_argument("--bin-path", type=pathlib.Path, default=None)
    p_desk.set_defaults(func=_cmd_desktop)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
