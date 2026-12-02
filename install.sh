#!/bin/sh
set -eu

REPO="lowfranz/madwine-fix"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/madwine-fix"
BIN_DIR="${XDG_BIN_HOME:-$HOME/.local/bin}"
BIN_PATH="$BIN_DIR/madwine-fix"

WITH_DESKTOP=0
WITH_APPIMAGE=0
for arg in "$@"; do
    case "$arg" in
        --desktop) WITH_DESKTOP=1 ;;
        --fetch-appimage) WITH_APPIMAGE=1 ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

command -v python3 >/dev/null 2>&1 || {
    echo "python3 is required" >&2
    exit 1
}

SCRIPT_DIR=""
if [ -n "${0:-}" ] && [ -f "$0" ]; then
    SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
fi

rm -rf "$DATA_DIR"
mkdir -p "$DATA_DIR" "$BIN_DIR"

if [ -n "$SCRIPT_DIR" ] && [ -d "$SCRIPT_DIR/src/madwine_fix" ]; then
    cp -R "$SCRIPT_DIR/src/madwine_fix" "$DATA_DIR/"
else
    TMP_DIR=$(mktemp -d)
    trap 'rm -rf "$TMP_DIR"' EXIT INT TERM
    ARCHIVE="$TMP_DIR/madwine-fix.tar.gz"
    URL="https://github.com/$REPO/archive/refs/heads/main.tar.gz"
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL -o "$ARCHIVE" "$URL"
    elif command -v wget >/dev/null 2>&1; then
        wget -qO "$ARCHIVE" "$URL"
    else
        echo "curl or wget is required for remote install" >&2
        exit 1
    fi
    tar -xzf "$ARCHIVE" -C "$TMP_DIR"
    cp -R "$TMP_DIR"/madwine-fix-*/src/madwine_fix "$DATA_DIR/"
fi

cat > "$BIN_PATH" <<EOF
#!/bin/sh
PYTHONPATH="$DATA_DIR\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m madwine_fix.cli "\$@"
EOF
chmod 0755 "$BIN_PATH"

echo "Installed madwine-fix to $BIN_PATH"

if [ "$WITH_APPIMAGE" -eq 1 ]; then
    "$BIN_PATH" fetch-appimage
fi

if [ "$WITH_DESKTOP" -eq 1 ]; then
    "$BIN_PATH" desktop --bin-path "$BIN_PATH"
fi

case ":${PATH:-}:" in
    *":$BIN_DIR:"*) ;;
    *) echo "Add $BIN_DIR to PATH to invoke 'madwine-fix' directly." ;;
esac
