from __future__ import annotations

import contextlib
import functools
import hashlib
import http.server
import json
import pathlib
import subprocess
import tempfile
import threading
import unittest
from collections.abc import Iterator

from madwine_fix.patcher import sync_all


def _fake_pe(payload: bytes) -> bytes:
    buf = bytearray(0x84 + len(payload))
    buf[0:2] = b"MZ"
    buf[0x3C:0x40] = (0x80).to_bytes(4, "little")
    buf[0x80:0x84] = b"PE\x00\x00"
    buf[0x84:] = payload
    return bytes(buf)


def _zstd_compress(data: bytes) -> bytes:
    try:
        from compression import zstd  # type: ignore[attr-defined]

        return zstd.compress(data)
    except ImportError:
        return subprocess.run(["zstd", "-q", "-c", "-"], input=data, capture_output=True, check=True).stdout


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


@contextlib.contextmanager
def _serve_cdn(
    srv_dir: pathlib.Path,
    version: str,
    madium_dll: bytes,
    patched_dll: bytes,
    cache_bin: bytes,
    luau_lsp: bytes,
    madium_mcp: bytes,
    use_zstd_for_dll: bool,
) -> Iterator[str]:
    if use_zstd_for_dll:
        (srv_dir / "Madium.dll.zst").write_bytes(_zstd_compress(madium_dll))
    else:
        (srv_dir / "Madium.dll").write_bytes(madium_dll)
    (srv_dir / "RobloxPlayerBeta.dll").write_bytes(patched_dll)
    (srv_dir / "cache.bin").write_bytes(cache_bin)
    (srv_dir / "luau-lsp.exe").write_bytes(_zstd_compress(luau_lsp))
    (srv_dir / "madium-mcp.exe").write_bytes(madium_mcp)

    handler = functools.partial(_QuietHandler, directory=str(srv_dir))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    base_url = f"http://127.0.0.1:{httpd.server_address[1]}"

    madium_entry: dict[str, object] = {
        "name": "Madium.dll",
        "size": len(madium_dll),
        "sha256": hashlib.sha256(madium_dll).hexdigest(),
        "url": f"{base_url}/Madium.dll",
    }
    if use_zstd_for_dll:
        madium_entry["zstdUrl"] = f"{base_url}/Madium.dll.zst"

    manifest = {
        "version": version,
        "files": [
            madium_entry,
            {
                "name": "RobloxPlayerBeta.dll",
                "size": len(patched_dll),
                "sha256": hashlib.sha256(patched_dll).hexdigest(),
                "url": f"{base_url}/RobloxPlayerBeta.dll",
            },
            {
                "name": "cache.bin",
                "size": len(cache_bin),
                "sha256": hashlib.sha256(cache_bin).hexdigest(),
                "url": f"{base_url}/cache.bin",
            },
        ],
    }
    (srv_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield base_url
    finally:
        httpd.shutdown()
        httpd.server_close()


class PatcherTests(unittest.TestCase):
    def test_sync_all_installs_manifest_backups_and_helpers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            srv_dir = root / "cdn"
            srv_dir.mkdir()

            madium_dll = _fake_pe(b"madium-dll" * 50)
            patched_dll = _fake_pe(b"patched-roblox" * 50)
            cache_bin = b"cache-payload" * 40
            luau_lsp = _fake_pe(b"luau-lsp" * 30)
            madium_mcp = _fake_pe(b"madium-mcp" * 30)

            with _serve_cdn(srv_dir, "3.0.3", madium_dll, patched_dll, cache_bin, luau_lsp, madium_mcp, True) as base_url:
                madium_dir = root / "prefix" / "Madium"
                roblox_ver = root / "prefix" / "Roblox" / "Versions" / "version-test1"
                madium_dir.mkdir(parents=True)
                roblox_ver.mkdir(parents=True)
                orig_dll = _fake_pe(b"original-roblox" * 10)
                (roblox_ver / "RobloxPlayerBeta.dll").write_bytes(orig_dll)

                report = sync_all(
                    madium_dir=madium_dir,
                    roblox_ver_dir=roblox_ver,
                    cdn_base=base_url,
                    allow_insecure_http_for_test=True,
                )

                self.assertEqual(report.manifest_version, "3.0.3")
                self.assertTrue(report.updated_patch)
                self.assertTrue(report.updated_helpers)
                self.assertEqual((roblox_ver / "RobloxPlayerBeta_old.dll").read_bytes(), orig_dll)
                self.assertEqual((roblox_ver / "RobloxPlayerBeta.dll").read_bytes(), patched_dll)
                self.assertEqual((roblox_ver / "Madium.dll").read_bytes(), madium_dll)
                self.assertEqual((roblox_ver / "cache.bin").read_bytes(), cache_bin)
                self.assertEqual((roblox_ver / "Madium.version").read_text(encoding="utf-8"), "3.0.3")
                self.assertEqual((roblox_ver / "Madium.cache-added").read_bytes(), b"")
                self.assertEqual((madium_dir / "Bin" / "lsp" / "luau-lsp.exe").read_bytes(), luau_lsp)
                self.assertEqual((madium_dir / "MCP" / "madium-mcp.exe").read_bytes(), madium_mcp)

                second = sync_all(
                    madium_dir=madium_dir,
                    roblox_ver_dir=roblox_ver,
                    cdn_base=base_url,
                    allow_insecure_http_for_test=True,
                )
                self.assertFalse(second.updated_patch)
                self.assertFalse(second.updated_helpers)

    def test_preserves_preexisting_cache_as_cache_old(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            srv_dir = root / "cdn"
            srv_dir.mkdir()

            madium_dll = _fake_pe(b"madium")
            patched_dll = _fake_pe(b"patched")
            cache_bin = b"new-cache" * 10
            luau_lsp = _fake_pe(b"lsp")
            madium_mcp = _fake_pe(b"mcp")

            with _serve_cdn(srv_dir, "3.0.4", madium_dll, patched_dll, cache_bin, luau_lsp, madium_mcp, False) as base_url:
                madium_dir = root / "prefix" / "Madium"
                roblox_ver = root / "prefix" / "Roblox" / "Versions" / "version-test2"
                madium_dir.mkdir(parents=True)
                roblox_ver.mkdir(parents=True)
                (roblox_ver / "RobloxPlayerBeta.dll").write_bytes(_fake_pe(b"orig"))
                (roblox_ver / "cache.bin").write_bytes(b"original-cache")

                sync_all(
                    madium_dir=madium_dir,
                    roblox_ver_dir=roblox_ver,
                    cdn_base=base_url,
                    allow_insecure_http_for_test=True,
                )

                self.assertEqual((roblox_ver / "cache_old.bin").read_bytes(), b"original-cache")
                self.assertFalse((roblox_ver / "Madium.cache-added").exists())
                self.assertEqual((roblox_ver / "cache.bin").read_bytes(), cache_bin)


if __name__ == "__main__":
    unittest.main()
