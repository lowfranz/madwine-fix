from __future__ import annotations

import hashlib
import json
import pathlib
import shutil
import ssl
import struct
import subprocess
import urllib.request
from dataclasses import dataclass

DEFAULT_CDN_BASE = "https://165.245.199.89"
USER_AGENT = "madwine-fix/0.1.0"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


@dataclass(frozen=True)
class SyncReport:
    """Summary returned by sync_all."""

    manifest_version: str
    updated_patch: bool
    updated_helpers: bool
    roblox_version_dir: pathlib.Path
    files_verified: tuple[str, ...]


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def is_valid_pe(path: pathlib.Path) -> bool:
    if not path.is_file():
        return False
    try:
        with path.open("rb") as f:
            head = f.read(0x40)
            if len(head) < 0x40 or head[:2] != b"MZ":
                return False
            pe_off = struct.unpack_from("<I", head, 0x3C)[0]
            f.seek(pe_off)
            return f.read(4) == b"PE\x00\x00"
    except OSError:
        return False


def _validate_url(url: str, allow_insecure_http: bool) -> None:
    if url.startswith("https://"):
        return
    if allow_insecure_http and url.startswith("http://"):
        return
    raise ValueError(f"Unsupported non-HTTPS URL: {url}")


def fetch_to_file(
    url: str,
    dest: pathlib.Path,
    allow_insecure_http: bool = False,
    timeout: int = 120,
) -> None:
    _validate_url(url, allow_insecure_http)
    dest.parent.mkdir(parents=True, exist_ok=True)
    ctx = ssl.create_default_context() if url.startswith("https://") else None
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        with dest.open("wb") as f:
            while chunk := resp.read(1024 * 1024):
                f.write(chunk)


def fetch_json(
    url: str,
    allow_insecure_http: bool = False,
    timeout: int = 30,
) -> dict[str, object]:
    _validate_url(url, allow_insecure_http)
    ctx = ssl.create_default_context() if url.startswith("https://") else None
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise RuntimeError(f"Expected JSON object from {url}")
        return data


def decompress_zstd(src: pathlib.Path, dst: pathlib.Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as f:
        if f.read(4) != ZSTD_MAGIC:
            raise RuntimeError(f"Expected zstd stream at {src}")

    try:
        from compression import zstd  # type: ignore[attr-defined]

        with src.open("rb") as fin, dst.open("wb") as fout:
            fout.write(zstd.decompress(fin.read()))
        return
    except ImportError:
        pass

    zstd_bin = shutil.which("zstd")
    if zstd_bin:
        subprocess.run([zstd_bin, "-d", "-q", "-f", str(src), "-o", str(dst)], check=True)
        return

    raise RuntimeError("No zstd decoder found (need Python 3.14+ compression.zstd or zstd binary)")


def _manifest_matches_disk(roblox_ver_dir: pathlib.Path, manifest: dict[str, object]) -> bool:
    version_file = roblox_ver_dir / "Madium.version"
    if not version_file.is_file():
        return False
    if version_file.read_text(encoding="utf-8").strip() != str(manifest["version"]):
        return False
    if not (roblox_ver_dir / "RobloxPlayerBeta_old.dll").is_file():
        return False
    if not ((roblox_ver_dir / "Madium.cache-added").is_file() or (roblox_ver_dir / "cache_old.bin").is_file()):
        return False

    files = manifest.get("files")
    if not isinstance(files, list):
        return False

    for entry in files:
        if not isinstance(entry, dict):
            return False
        target = roblox_ver_dir / str(entry["name"])
        if not target.is_file():
            return False
        if target.stat().st_size != int(entry["size"]):
            return False
        if sha256_file(target) != str(entry["sha256"]).lower():
            return False
    return True


def sync_roblox_patch(
    roblox_ver_dir: pathlib.Path,
    manifest: dict[str, object],
    staging_dir: pathlib.Path,
    allow_insecure_http: bool = False,
) -> tuple[bool, tuple[str, ...]]:
    files = manifest.get("files")
    if not isinstance(files, list):
        raise RuntimeError("Manifest missing files list")

    version = str(manifest["version"])
    names = tuple(str(entry["name"]) for entry in files if isinstance(entry, dict))

    if _manifest_matches_disk(roblox_ver_dir, manifest):
        return False, names

    staging_dir.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[dict[str, object], pathlib.Path]] = []
    for entry in files:
        if not isinstance(entry, dict):
            raise RuntimeError("Invalid manifest entry")
        name = str(entry["name"])
        expected_size = int(entry["size"])
        expected_sha = str(entry["sha256"]).lower()
        target = roblox_ver_dir / name

        if target.is_file() and target.stat().st_size == expected_size and sha256_file(target) == expected_sha:
            continue

        out_path = staging_dir / name
        zst_url = entry.get("zstdUrl")
        if isinstance(zst_url, str) and zst_url:
            zst_path = staging_dir / f"{name}.zst"
            fetch_to_file(zst_url, zst_path, allow_insecure_http=allow_insecure_http)
            decompress_zstd(zst_path, out_path)
            zst_path.unlink()
        else:
            fetch_to_file(str(entry["url"]), out_path, allow_insecure_http=allow_insecure_http)

        if out_path.stat().st_size != expected_size:
            raise RuntimeError(f"{name}: size {out_path.stat().st_size} != {expected_size}")
        actual_sha = sha256_file(out_path)
        if actual_sha != expected_sha:
            raise RuntimeError(f"{name}: sha256 {actual_sha} != {expected_sha}")
        staged.append((entry, out_path))

    # Preserve original unpatched Roblox files only once so Madium unpatch works cleanly.
    orig_dll = roblox_ver_dir / "RobloxPlayerBeta.dll"
    old_dll = roblox_ver_dir / "RobloxPlayerBeta_old.dll"
    if not old_dll.exists() and orig_dll.is_file():
        manifest_dll_sha = next(
            (str(e["sha256"]).lower() for e in files if isinstance(e, dict) and e.get("name") == "RobloxPlayerBeta.dll"),
            "",
        )
        if sha256_file(orig_dll) != manifest_dll_sha:
            shutil.copy2(orig_dll, old_dll)

    cache_dst = roblox_ver_dir / "cache.bin"
    cache_old = roblox_ver_dir / "cache_old.bin"
    cache_added = roblox_ver_dir / "Madium.cache-added"
    if cache_dst.is_file() and not cache_old.exists() and not cache_added.exists():
        manifest_cache_sha = next(
            (str(e["sha256"]).lower() for e in files if isinstance(e, dict) and e.get("name") == "cache.bin"),
            "",
        )
        if sha256_file(cache_dst) != manifest_cache_sha:
            shutil.copy2(cache_dst, cache_old)
    elif not cache_dst.exists() and not cache_old.exists():
        cache_added.write_bytes(b"")

    for entry, out_path in staged:
        name = str(entry["name"])
        dst = roblox_ver_dir / name
        shutil.move(str(out_path), str(dst))
        dst.chmod(0o755 if name.endswith(".dll") else 0o644)

    (roblox_ver_dir / "Madium.version").write_text(version, encoding="utf-8")
    return True, names


def sync_helpers(
    madium_dir: pathlib.Path,
    staging_dir: pathlib.Path,
    cdn_base: str = DEFAULT_CDN_BASE,
    force: bool = False,
    allow_insecure_http: bool = False,
) -> bool:
    cdn = cdn_base.rstrip("/")
    lsp_dst = madium_dir / "Bin" / "lsp" / "luau-lsp.exe"
    mcp_dst = madium_dir / "MCP" / "madium-mcp.exe"

    need_lsp = force or not is_valid_pe(lsp_dst)
    need_mcp = force or not is_valid_pe(mcp_dst)
    if not need_lsp and not need_mcp:
        return False

    staging_dir.mkdir(parents=True, exist_ok=True)
    updated = False

    if need_lsp:
        lsp_zst = staging_dir / "luau-lsp.exe.zst"
        lsp_tmp = staging_dir / "luau-lsp.exe"
        fetch_to_file(
            f"{cdn}/luau-lsp.exe?madium_zstd=0.1.0",
            lsp_zst,
            allow_insecure_http=allow_insecure_http,
        )
        decompress_zstd(lsp_zst, lsp_tmp)
        lsp_zst.unlink()
        if not is_valid_pe(lsp_tmp):
            raise RuntimeError("Downloaded luau-lsp.exe is not a valid PE executable")
        lsp_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(lsp_tmp), str(lsp_dst))
        lsp_dst.chmod(0o755)
        updated = True

    if need_mcp:
        mcp_tmp = staging_dir / "madium-mcp.exe"
        fetch_to_file(
            f"{cdn}/madium-mcp.exe",
            mcp_tmp,
            allow_insecure_http=allow_insecure_http,
        )
        if not is_valid_pe(mcp_tmp):
            raise RuntimeError("Downloaded madium-mcp.exe is not a valid PE executable")
        mcp_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(mcp_tmp), str(mcp_dst))
        mcp_dst.chmod(0o755)
        updated = True

    return updated


def sync_all(
    madium_dir: pathlib.Path,
    roblox_ver_dir: pathlib.Path,
    cdn_base: str = DEFAULT_CDN_BASE,
    update_helpers: bool = False,
    allow_insecure_http_for_test: bool = False,
) -> SyncReport:
    cdn = cdn_base.rstrip("/")
    manifest = fetch_json(
        f"{cdn}/manifest.json",
        allow_insecure_http=allow_insecure_http_for_test,
    )

    staging_dir = roblox_ver_dir.parent.parent / ".madwine-fix-staging"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)

    try:
        updated_patch, files_verified = sync_roblox_patch(
            roblox_ver_dir=roblox_ver_dir,
            manifest=manifest,
            staging_dir=staging_dir,
            allow_insecure_http=allow_insecure_http_for_test,
        )
        updated_helpers = sync_helpers(
            madium_dir=madium_dir,
            staging_dir=staging_dir,
            cdn_base=cdn,
            force=update_helpers,
            allow_insecure_http=allow_insecure_http_for_test,
        )
    finally:
        if staging_dir.exists():
            shutil.rmtree(staging_dir)

    return SyncReport(
        manifest_version=str(manifest["version"]),
        updated_patch=updated_patch,
        updated_helpers=updated_helpers,
        roblox_version_dir=roblox_ver_dir,
        files_verified=files_verified,
    )
