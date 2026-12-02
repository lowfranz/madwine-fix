from __future__ import annotations

import pathlib
import struct
import tempfile
import unittest

from madwine_fix.tls_probe import inspect_crypt32


def _build_minimal_pe64(imports: dict[str, list[str]]) -> bytes:
    pe_offset = 0x80
    num_sections = 2
    opt_size = 0xF0

    rsrc_rva = 0x1000
    rsrc_raw = 0x400

    idata = bytearray()
    desc_size = (len(imports) + 1) * 20

    str_cursor = rsrc_rva + desc_size
    ilt_entries_per_dll: list[list[int]] = []
    dll_name_rvas: list[int] = []
    strings_buf = bytearray()
    for dll_name, funcs in imports.items():
        dll_name_rvas.append(str_cursor + len(strings_buf))
        strings_buf.extend(dll_name.encode("ascii") + b"\x00")
        fn_rvas: list[int] = []
        for fn in funcs:
            if len(strings_buf) % 2:
                strings_buf.append(0)
            fn_rvas.append(str_cursor + len(strings_buf))
            strings_buf.extend(struct.pack("<H", 0) + fn.encode("ascii") + b"\x00")
        ilt_entries_per_dll.append(fn_rvas)

    while (desc_size + len(strings_buf)) % 8:
        strings_buf.append(0)

    ilt_start_rva = rsrc_rva + desc_size + len(strings_buf)
    ilt_buf = bytearray()
    descs_buf = bytearray()
    for dll_rva, fn_rvas in zip(dll_name_rvas, ilt_entries_per_dll):
        ilt_rva = ilt_start_rva + len(ilt_buf)
        for r in fn_rvas:
            ilt_buf.extend(struct.pack("<Q", r))
        ilt_buf.extend(struct.pack("<Q", 0))
        descs_buf.extend(struct.pack("<IIIII", ilt_rva, 0, 0, dll_rva, ilt_rva))
    descs_buf.extend(b"\x00" * 20)

    idata.extend(descs_buf)
    idata.extend(strings_buf)
    idata.extend(ilt_buf)
    raw_size = ((len(idata) + 0x1FF) // 0x200) * 0x200
    idata.extend(b"\x00" * (raw_size - len(idata)))

    buf = bytearray(rsrc_raw + len(idata))
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, pe_offset)
    buf[pe_offset : pe_offset + 4] = b"PE\x00\x00"
    struct.pack_into("<HH", buf, pe_offset + 4, 0x8664, num_sections)
    struct.pack_into("<H", buf, pe_offset + 20, opt_size)

    opt = pe_offset + 24
    struct.pack_into("<H", buf, opt, 0x20B)
    struct.pack_into("<I", buf, opt + 108, 16)
    struct.pack_into("<II", buf, opt + 112 + 8, rsrc_rva, len(descs_buf))

    sec0 = opt + opt_size
    buf[sec0 : sec0 + 8] = b".text\x00\x00\x00"
    struct.pack_into("<IIII", buf, sec0 + 8, 0x100, 0x2000, 0, 0)
    sec1 = sec0 + 40
    buf[sec1 : sec1 + 8] = b".idata\x00\x00"
    struct.pack_into("<IIII", buf, sec1 + 8, len(idata), rsrc_rva, len(idata), rsrc_raw)

    buf[rsrc_raw : rsrc_raw + len(idata)] = idata
    return bytes(buf)


class TlsProbeTests(unittest.TestCase):
    def test_detects_missing_ip_san_imports(self) -> None:
        pe = _build_minimal_pe64({"ntdll.dll": ["NtClose"], "kernel32.dll": ["LocalFree"]})
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "crypt32.dll"
            p.write_bytes(pe)
            res = inspect_crypt32(p)
            self.assertTrue(res.exists)
            self.assertFalse(res.has_ip_san_support)
            self.assertEqual(res.imported_ip_funcs, ())

    def test_detects_present_ip_san_imports(self) -> None:
        pe = _build_minimal_pe64(
            {"ntdll.dll": ["NtClose", "RtlIpv4StringToAddressW", "RtlIpv6StringToAddressW"]}
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "crypt32.dll"
            p.write_bytes(pe)
            res = inspect_crypt32(p)
            self.assertTrue(res.exists)
            self.assertTrue(res.has_ip_san_support)
            self.assertEqual(
                set(res.imported_ip_funcs),
                {"RtlIpv4StringToAddressW", "RtlIpv6StringToAddressW"},
            )


if __name__ == "__main__":
    unittest.main()
