from __future__ import annotations

import json
import pathlib
import tempfile
import unittest
from contextlib import redirect_stdout
import io

from madwine_fix.cli import main


def _fake_pe(payload: bytes) -> bytes:
    buf = bytearray(0x84 + len(payload))
    buf[0:2] = b"MZ"
    buf[0x3C:0x40] = (0x80).to_bytes(4, "little")
    buf[0x80:0x84] = b"PE\x00\x00"
    buf[0x84:] = payload
    return bytes(buf)


class CliTests(unittest.TestCase):
    def test_doctor_offline_reports_healthy_install(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            prefix = root / "prefix"
            local = prefix / "pfx" / "drive_c" / "users" / "steamuser" / "AppData" / "Local"
            madium_dir = local / "Madium"
            roblox_ver = local / "Roblox" / "Versions" / "version-cli1"
            (madium_dir / "Bin" / "lsp").mkdir(parents=True)
            (madium_dir / "MCP").mkdir(parents=True)
            (madium_dir / "Config").mkdir(parents=True)
            roblox_ver.mkdir(parents=True)

            (madium_dir / "Bin" / "Madium.exe").write_bytes(_fake_pe(b"exe"))
            (madium_dir / "Bin" / "lsp" / "luau-lsp.exe").write_bytes(_fake_pe(b"lsp"))
            (madium_dir / "MCP" / "madium-mcp.exe").write_bytes(_fake_pe(b"mcp"))
            (madium_dir / "Config" / "settings.json").write_text(
                json.dumps(
                    {
                        "roblox.install_path": "C:\\users\\steamuser\\AppData\\Local\\Roblox\\Versions\\version-cli1"
                    }
                ),
                encoding="utf-8",
            )

            (roblox_ver / "RobloxPlayerBeta_old.dll").write_bytes(_fake_pe(b"orig"))
            (roblox_ver / "RobloxPlayerBeta.dll").write_bytes(_fake_pe(b"patched"))
            (roblox_ver / "Madium.dll").write_bytes(_fake_pe(b"madium"))
            (roblox_ver / "cache.bin").write_bytes(b"cache" * 10)
            (roblox_ver / "Madium.version").write_text("3.0.3", encoding="utf-8")
            (roblox_ver / "Madium.cache-added").write_bytes(b"")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["doctor", "--offline", "--prefix", str(prefix)])

            out = buf.getvalue()
            self.assertEqual(rc, 0, out)
            self.assertIn("version-cli1", out)
            self.assertIn("[OK]", out)

    def test_doctor_offline_fails_when_patch_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prefix = pathlib.Path(tmp) / "empty-prefix"
            prefix.mkdir()
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["doctor", "--offline", "--prefix", str(prefix)])
            self.assertEqual(rc, 1)
            self.assertIn("[FAIL]", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
