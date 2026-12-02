from __future__ import annotations

import json
import os
import pathlib
from dataclasses import dataclass


@dataclass(frozen=True)
class MadwineLayout:
    """Resolved host paths for a Madwine/Wine Madium installation."""

    config_path: pathlib.Path | None
    prefix_dir: pathlib.Path
    drive_c: pathlib.Path
    proton_dir: pathlib.Path | None
    madium_dir: pathlib.Path | None
    roblox_versions_dir: pathlib.Path | None
    roblox_version_dir: pathlib.Path | None
    appimage_path: pathlib.Path | None


def default_config_path() -> pathlib.Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = pathlib.Path(xdg) if xdg else pathlib.Path.home() / ".config"
    return base / "madwine" / "config.json"


def default_prefix_dir() -> pathlib.Path:
    env = os.environ.get("MADWINE_PREFIX") or os.environ.get("WINEPREFIX")
    if env:
        return pathlib.Path(env)
    xdg = os.environ.get("XDG_DATA_HOME")
    base = pathlib.Path(xdg) if xdg else pathlib.Path.home() / ".local" / "share"
    return base / "madwine" / "prefix"


def find_appimage(explicit: pathlib.Path | None = None) -> pathlib.Path | None:
    if explicit and explicit.is_file():
        return explicit
    env = os.environ.get("MADWINE_APPIMAGE")
    if env:
        p = pathlib.Path(env)
        if p.is_file():
            return p

    xdg_data = os.environ.get("XDG_DATA_HOME")
    data_dir = pathlib.Path(xdg_data) if xdg_data else pathlib.Path.home() / ".local" / "share"
    candidates: list[pathlib.Path] = []
    for folder in (
        pathlib.Path.home() / "Applications",
        data_dir / "madwine",
    ):
        if folder.is_dir():
            candidates.extend(folder.glob("Madwine*.AppImage"))
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _resolve_drive_c(prefix_dir: pathlib.Path) -> pathlib.Path:
    # Proton/umu prefixes nest Windows drive_c under pfx/.
    if (prefix_dir / "pfx" / "drive_c").is_dir():
        return prefix_dir / "pfx" / "drive_c"
    return prefix_dir / "drive_c"


def _windows_to_linux_path(drive_c: pathlib.Path, win_path: str) -> pathlib.Path | None:
    norm = win_path.replace("\\", "/")
    if len(norm) >= 2 and norm[1] == ":":
        if norm[0].lower() != "c":
            return None
        norm = norm[2:]
    rel = norm.lstrip("/")
    return drive_c / rel if rel else None


def _find_user_appdata_local(drive_c: pathlib.Path) -> list[pathlib.Path]:
    users_dir = drive_c / "users"
    if not users_dir.is_dir():
        return []
    real_dirs: list[pathlib.Path] = []
    symlinks: list[pathlib.Path] = []
    for entry in sorted(users_dir.iterdir()):
        local = entry / "AppData" / "Local"
        if not local.is_dir():
            continue
        if entry.is_symlink():
            symlinks.append(local.resolve())
        else:
            real_dirs.append(local)
    return real_dirs or symlinks


def resolve_roblox_version_dir(
    drive_c: pathlib.Path,
    madium_dir: pathlib.Path | None,
    roblox_versions_dir: pathlib.Path | None,
) -> pathlib.Path | None:
    if madium_dir is not None:
        settings_path = madium_dir / "Config" / "settings.json"
        if settings_path.is_file():
            try:
                settings = json.loads(settings_path.read_text(encoding="utf-8"))
                raw = settings.get("roblox.install_path")
                if isinstance(raw, str) and raw:
                    mapped = _windows_to_linux_path(drive_c, raw)
                    if mapped is not None and mapped.is_dir():
                        return mapped
            except (OSError, json.JSONDecodeError):
                pass

    if roblox_versions_dir is None or not roblox_versions_dir.is_dir():
        return None

    versions = [
        p
        for p in roblox_versions_dir.iterdir()
        if p.is_dir() and p.name.startswith("version-") and (p / "RobloxPlayerBeta.dll").exists()
    ]
    if not versions:
        return None
    return max(versions, key=lambda p: p.stat().st_mtime)


def resolve_layout(
    config_path: pathlib.Path | None = None,
    prefix_override: pathlib.Path | None = None,
    appimage_override: pathlib.Path | None = None,
) -> MadwineLayout:
    cfg_file = config_path or default_config_path()
    cfg_data: dict[str, object] = {}
    if cfg_file.is_file():
        try:
            loaded = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg_data = loaded
        except (OSError, json.JSONDecodeError):
            cfg_data = {}

    if prefix_override is not None:
        prefix_dir = prefix_override
    elif isinstance(cfg_data.get("prefix"), str) and cfg_data["prefix"]:
        prefix_dir = pathlib.Path(str(cfg_data["prefix"]))
    else:
        prefix_dir = default_prefix_dir()

    proton_dir: pathlib.Path | None = None
    if isinstance(cfg_data.get("proton"), str) and cfg_data["proton"]:
        p = pathlib.Path(str(cfg_data["proton"]))
        if p.is_dir():
            proton_dir = p

    drive_c = _resolve_drive_c(prefix_dir)
    locals_list = _find_user_appdata_local(drive_c)

    madium_dir: pathlib.Path | None = None
    roblox_versions_dir: pathlib.Path | None = None
    for local in locals_list:
        if madium_dir is None and (local / "Madium").is_dir():
            madium_dir = local / "Madium"
        if roblox_versions_dir is None and (local / "Roblox" / "Versions").is_dir():
            roblox_versions_dir = local / "Roblox" / "Versions"

    roblox_version_dir = resolve_roblox_version_dir(drive_c, madium_dir, roblox_versions_dir)
    appimage_path = find_appimage(appimage_override)

    return MadwineLayout(
        config_path=cfg_file if cfg_file.is_file() else None,
        prefix_dir=prefix_dir,
        drive_c=drive_c,
        proton_dir=proton_dir,
        madium_dir=madium_dir,
        roblox_versions_dir=roblox_versions_dir,
        roblox_version_dir=roblox_version_dir,
        appimage_path=appimage_path,
    )
