from __future__ import annotations

import pathlib
import tempfile
import unittest

from madwine_fix.launcher import _stable_unpatched_versions
from madwine_fix.paths import resolve_layout


def _fake_pe(payload: bytes) -> bytes:
    buf = bytearray(0x84 + len(payload))
    buf[0:2] = b"MZ"
    buf[0x3C:0x40] = (0x80).to_bytes(4, "little")
    buf[0x80:0x84] = b"PE\x00\x00"
    buf[0x84:] = payload
    return bytes(buf)


class LauncherWatchTests(unittest.TestCase):
    def test_detects_new_version_only_after_dll_size_stabilizes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prefix = pathlib.Path(tmp) / "prefix"
            local = prefix / "pfx" / "drive_c" / "users" / "steamuser" / "AppData" / "Local"
            (local / "Madium").mkdir(parents=True)
            v_new = local / "Roblox" / "Versions" / "version-new"
            v_done = local / "Roblox" / "Versions" / "version-done"
            v_new.mkdir(parents=True)
            v_done.mkdir(parents=True)

            (v_done / "RobloxPlayerBeta.dll").write_bytes(_fake_pe(b"patched"))
            (v_done / "Madium.version").write_text("3.0.3", encoding="utf-8")

            dll_new = v_new / "RobloxPlayerBeta.dll"
            dll_new.write_bytes(_fake_pe(b"part1"))

            layout = resolve_layout(prefix_override=prefix)
            sizes: dict[pathlib.Path, int] = {}

            first = _stable_unpatched_versions(layout, "3.0.3", sizes)
            self.assertEqual(first, [])

            dll_new.write_bytes(_fake_pe(b"part1-more"))
            growing = _stable_unpatched_versions(layout, "3.0.3", sizes)
            self.assertEqual(growing, [])

            stable = _stable_unpatched_versions(layout, "3.0.3", sizes)
            self.assertEqual(stable, [v_new])


if __name__ == "__main__":
    unittest.main()
