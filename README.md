# madwine-fix

Companion CLI and wrapper that fixes the Madium CDN/LSP/MCP download failure under Madwine and Proton on Linux.

## Why this error happens

During Madium setup (`Set up Madium` -> `Install files`), `Madium.exe` fails with:

```text
Couldn't reach the Madium server: error sending request for url (https://165.245.199.89/manifest.json) (after 3 CDN attempts)
```

In `Stderr.log`, `luau-lsp.exe` fails with the same transport error (`Couldn't reach https://165.245.199.89/luau-lsp.exe?madium_zstd=0.1.0`).

The server at `165.245.199.89` is online over TLS 1.3, using a valid certificate whose only identity is a Subject Alternative Name `IP Address:165.245.199.89` (empty `Subject`). Older Wine 11.0-based Proton builds such as `GE-Proton11-5-x86_64` used by Madwine lack `RtlIpv4StringToAddressW` / `RtlIpv6StringToAddressW` in `crypt32.dll` and only check `CERT_ALT_NAME_DNS_NAME` entries in `verify_ssl_policy`, returning `CERT_E_CN_NO_MATCH` (`0x800b010f`).

`madwine-fix` keeps using the official `Ring0lw/madwine` AppImage (`umu-run`, `GE-Proton`, `WebView2`, `ClipBridge.exe`, `MouseLock.exe`) and performs the TLS-verified `manifest.json`, `luau-lsp.exe`, and `madium-mcp.exe` sync natively on the Linux host.

## What it writes and checks

1. Reads prefix and Proton config from `~/.config/madwine/config.json` (with fallback to `~/.local/share/madwine/prefix` or `MADWINE_PREFIX` / `WINEPREFIX`), supporting both `pfx/drive_c` (Proton/umu) and `drive_c` (Wine).
2. Resolves the active Roblox folder from `Madium/Config/settings.json` (`roblox.install_path`) or the newest `version-*` directory.
3. Downloads `https://165.245.199.89/manifest.json` using strict host TLS (`ssl.create_default_context()`), decodes `.zst` payloads, verifies exact byte length and SHA-256 checksums, and installs into `Roblox/Versions/<version>/`:
   - `RobloxPlayerBeta_old.dll` (preserves original unpatched Roblox DLL)
   - `Madium.dll`
   - `RobloxPlayerBeta.dll`
   - `cache.bin` (with `cache_old.bin` backup if replacing a pre-existing cache, or 0-byte `Madium.cache-added` otherwise)
   - `Madium.version`
4. Installs and PE-validates helper binaries:
   - `Madium/Bin/lsp/luau-lsp.exe` (decompressed from zstd)
   - `Madium/MCP/madium-mcp.exe`
5. Includes a pure-Python PE import table probe (`doctor`) to inspect the active Proton's `crypt32.dll` for `RtlIpv4StringToAddressW` / `RtlIpv6StringToAddressW` without external tools.

## Requirements

- Linux with Python 3.10+
- `zstd` binary if running Python 3.10-3.13 (Python 3.14+ uses stdlib `compression.zstd`)
- An existing Madwine installation or `Madwine_*_amd64.AppImage` from [Ring0lw/madwine](https://github.com/Ring0lw/madwine)

## Install

Quick install from GitHub:

```sh
curl -fsSL https://raw.githubusercontent.com/lowfranz/madwine-fix/main/install.sh | sh
```

Or from a local clone:

```sh
git clone https://github.com/lowfranz/madwine-fix.git
cd madwine-fix
chmod +x install.sh
./install.sh
```

Optional flags for `install.sh`:
- `--fetch-appimage`: download the latest official `Madwine_*_amd64.AppImage` from `Ring0lw/madwine` into `~/Applications`
- `--desktop`: create `~/.local/share/applications/madwine-fix.desktop` launching `madwine-fix run`

Alternatively with `pipx`:

```sh
pipx install .
```

## Usage

Check your prefix, Proton `crypt32.dll` status, and SHA-256 integrity:

```sh
madwine-fix doctor
```

Offline check:

```sh
madwine-fix doctor --offline
```

Download/repair Madium patch files and LSP/MCP binaries for the active Roblox build:

```sh
madwine-fix sync
```

Force re-downloading `luau-lsp.exe` and `madium-mcp.exe`:

```sh
madwine-fix sync --update-helpers
```

Sync before launch, start the official Madwine AppImage, and automatically patch new `Roblox/Versions/version-*` folders if Roblox updates during the session:

```sh
madwine-fix run
```

Download only the upstream AppImage from `Ring0lw/madwine`:

```sh
madwine-fix fetch-appimage
```

## Running tests

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Credits and scope

This repository does not redistribute any binaries from Madium or [Ring0lw/madwine](https://github.com/Ring0lw/madwine). `fetch-appimage` downloads the official upstream release directly from `Ring0lw/madwine` and verifies its release digest when provided by the GitHub API.

Licensed under the [MIT License](LICENSE).
