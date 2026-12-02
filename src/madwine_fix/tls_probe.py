from __future__ import annotations

import pathlib
import struct
from dataclasses import dataclass

TARGET_IP_FUNCS = ("RtlIpv4StringToAddressW", "RtlIpv6StringToAddressW")


@dataclass(frozen=True)
class Crypt32ProbeResult:
    """Result of inspecting a Windows crypt32.dll for IP-SAN import support."""

    path: pathlib.Path
    exists: bool
    has_ip_san_support: bool
    imported_ip_funcs: tuple[str, ...]
    error: str | None = None


def find_proton_crypt32(proton_dir: pathlib.Path) -> pathlib.Path:
    for rel in (
        pathlib.Path("files/lib/wine/x86_64-windows/crypt32.dll"),
        pathlib.Path("dist/lib/wine/x86_64-windows/crypt32.dll"),
    ):
        candidate = proton_dir / rel
        if candidate.is_file():
            return candidate
    return proton_dir / "files/lib/wine/x86_64-windows/crypt32.dll"


def _read_cstr(data: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(data):
        return ""
    end = data.find(b"\x00", offset)
    if end == -1:
        return ""
    return data[offset:end].decode("ascii", errors="replace")


def _rva_to_offset(sections: list[tuple[int, int, int, int]], rva: int) -> int | None:
    for v_size, v_addr, raw_size, raw_ptr in sections:
        span = max(v_size, raw_size)
        if v_addr <= rva < v_addr + span:
            off = raw_ptr + (rva - v_addr)
            if off < raw_ptr + raw_size:
                return off
    return None


def inspect_crypt32(dll_path: pathlib.Path) -> Crypt32ProbeResult:
    if not dll_path.is_file():
        return Crypt32ProbeResult(dll_path, False, False, (), "file not found")

    try:
        data = dll_path.read_bytes()
    except OSError as exc:
        return Crypt32ProbeResult(dll_path, True, False, (), str(exc))

    if len(data) < 0x40 or data[:2] != b"MZ":
        return Crypt32ProbeResult(dll_path, True, False, (), "invalid MZ header")

    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off : pe_off + 4] != b"PE\x00\x00":
        return Crypt32ProbeResult(dll_path, True, False, (), "invalid PE signature")

    num_sections = struct.unpack_from("<H", data, pe_off + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
    opt_off = pe_off + 24
    if opt_off + opt_size > len(data):
        return Crypt32ProbeResult(dll_path, True, False, (), "truncated optional header")

    magic = struct.unpack_from("<H", data, opt_off)[0]
    if magic == 0x20B:
        dir_base = opt_off + 112
        thunk_fmt, thunk_size, ordinal_bit = "<Q", 8, 1 << 63
    elif magic == 0x10B:
        dir_base = opt_off + 96
        thunk_fmt, thunk_size, ordinal_bit = "<I", 4, 1 << 31
    else:
        return Crypt32ProbeResult(dll_path, True, False, (), f"unsupported PE magic 0x{magic:x}")

    if dir_base + 16 > opt_off + opt_size:
        return Crypt32ProbeResult(dll_path, True, False, (), "missing import directory")

    import_rva, _ = struct.unpack_from("<II", data, dir_base + 8)
    if import_rva == 0:
        return Crypt32ProbeResult(dll_path, True, False, ())

    sec_off = opt_off + opt_size
    sections: list[tuple[int, int, int, int]] = []
    for i in range(num_sections):
        entry = sec_off + i * 40
        if entry + 40 > len(data):
            break
        v_size, v_addr, raw_size, raw_ptr = struct.unpack_from("<IIII", data, entry + 8)
        sections.append((v_size, v_addr, raw_size, raw_ptr))

    desc_off = _rva_to_offset(sections, import_rva)
    if desc_off is None:
        return Crypt32ProbeResult(dll_path, True, False, (), "invalid import RVA")

    found_funcs: list[str] = []
    while desc_off + 20 <= len(data):
        orig_first, _, _, name_rva, first_thunk = struct.unpack_from("<IIIII", data, desc_off)
        if orig_first == 0 and name_rva == 0 and first_thunk == 0:
            break
        desc_off += 20

        ilt_rva = orig_first or first_thunk
        ilt_off = _rva_to_offset(sections, ilt_rva)
        if ilt_off is None:
            continue

        while ilt_off + thunk_size <= len(data):
            val = struct.unpack_from(thunk_fmt, data, ilt_off)[0]
            ilt_off += thunk_size
            if val == 0:
                break
            if val & ordinal_bit:
                continue
            hint_off = _rva_to_offset(sections, val)
            if hint_off is None or hint_off + 2 >= len(data):
                continue
            fn_name = _read_cstr(data, hint_off + 2)
            if fn_name in TARGET_IP_FUNCS and fn_name not in found_funcs:
                found_funcs.append(fn_name)

    return Crypt32ProbeResult(
        path=dll_path,
        exists=True,
        has_ip_san_support=bool(found_funcs),
        imported_ip_funcs=tuple(found_funcs),
    )
