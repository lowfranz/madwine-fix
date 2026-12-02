from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from madwine_fix.paths import MadwineLayout, resolve_layout


class PathsTests(unittest.TestCase):
    def test_resolve_proton_pfx_layout_reads_settings_and_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            cfg_dir = root / "config" / "madwine"
            cfg_dir.mkdir(parents=True)
            prefix = root / "data" / "madwine" / "prefix"
            proton = root / "data" / "madwine" / "proton" / "GE-Proton11-5-x86_64"
            proton.mkdir(parents=True)

            local = prefix / "pfx" / "drive_c" / "users" / "steamuser" / "AppData" / "Local"
            madium_cfg = local / "Madium" / "Config"
            madium_cfg.mkdir(parents=True)
            (local / "Madium" / "Bin").mkdir(parents=True)
            (local / "Madium" / "Bin" / "Madium.exe").write_bytes(b"MZ")

            ver_dir = local / "Roblox" / "Versions" / "version-aaa111"
            ver_dir.mkdir(parents=True)
            (ver_dir / "RobloxPlayerBeta.dll").write_bytes(b"orig")

            (cfg_dir / "config.json").write_text(
                json.dumps({"prefix": str(prefix), "proton": str(proton)}),
                encoding="utf-8",
            )
            (madium_cfg / "settings.json").write_text(
                json.dumps(
                    {
                        "roblox.install_path": "C:\\users\\steamuser\\AppData\\Local\\Roblox\\Versions\\version-aaa111"
                    }
                ),
                encoding="utf-8",
            )

            layout = resolve_layout(config_path=cfg_dir / "config.json")
            self.assertIsInstance(layout, MadwineLayout)
            self.assertEqual(layout.drive_c, prefix / "pfx" / "drive_c")
            self.assertEqual(layout.proton_dir, proton)
            self.assertEqual(layout.madium_dir, local / "Madium")
            self.assertEqual(layout.roblox_version_dir, ver_dir)

    def test_resolve_falls_back_to_plain_wine_and_newest_roblox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            prefix = root / "winepfx"
            local = prefix / "drive_c" / "users" / "alice" / "AppData" / "Local"
            (local / "Madium" / "Bin").mkdir(parents=True)
            v1 = local / "Roblox" / "Versions" / "version-old"
            v2 = local / "Roblox" / "Versions" / "version-new"
            v1.mkdir(parents=True)
            v2.mkdir(parents=True)
            (v1 / "RobloxPlayerBeta.dll").write_bytes(b"1")
            (v2 / "RobloxPlayerBeta.dll").write_bytes(b"2")
            import os

            os.utime(v1, (1000, 1000))
            os.utime(v2, (2000, 2000))

            layout = resolve_layout(prefix_override=prefix)
            self.assertEqual(layout.drive_c, prefix / "drive_c")
            self.assertEqual(layout.madium_dir, local / "Madium")
            self.assertEqual(layout.roblox_version_dir, v2)

    def test_prefers_real_user_dir_over_proton_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prefix = pathlib.Path(tmp) / "prefix"
            users = prefix / "pfx" / "drive_c" / "users"
            steam_local = users / "steamuser" / "AppData" / "Local"
            (steam_local / "Madium" / "Bin").mkdir(parents=True)
            (users / "franz").symlink_to("steamuser")

            layout = resolve_layout(prefix_override=prefix)
            self.assertEqual(layout.madium_dir, steam_local / "Madium")


if __name__ == "__main__":
    unittest.main()
