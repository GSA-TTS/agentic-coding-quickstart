"""Failure-only native test probe: metadata only, never reads stdin or names."""

from __future__ import annotations

import ctypes
import json
import msvcrt
import sys
from ctypes import wintypes


def main() -> None:
    class IOStatusBlock(ctypes.Structure):
        _fields_ = [("status", ctypes.c_void_p), ("information", ctypes.c_size_t)]

    dlls = getattr(ctypes, "windll", None)
    handle = msvcrt.get_osfhandle(sys.stdin.fileno())
    file_type = dlls.kernel32.GetFileType
    file_type.argtypes = [wintypes.HANDLE]
    file_type.restype = wintypes.DWORD
    query = dlls.ntdll.NtQueryInformationFile
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(IOStatusBlock), ctypes.c_void_p, wintypes.ULONG, ctypes.c_int]
    query.restype = ctypes.c_long
    iosb = IOStatusBlock()
    buf = ctypes.create_string_buffer(2052)
    status = query(handle, ctypes.byref(iosb), buf, len(buf), 9)
    length = int.from_bytes(buf.raw[:4], "little")
    name_flags = {"decode_ok": False, "contains_nul": False, "mintty_marker": False}
    if status == 0 and 0 < length <= len(buf) - 4 and length % 2 == 0:
        try:
            name = buf.raw[4:4 + length].decode("utf-16-le")
        except UnicodeError:
            pass  # probe reports decode_ok=False; no exception text or data
        else:
            from acq_py.commands.common import _is_mintty_pipe_name
            name_flags = {"decode_ok": True, "contains_nul": "\x00" in name,
                          "mintty_marker": _is_mintty_pipe_name(name)}
    print(json.dumps({
        "file_type": file_type(handle), "ntstatus": status & 0xFFFFFFFF,
        "iosb_status": (iosb.status or 0) & 0xFFFFFFFF, "information": iosb.information,
        "name_bytes": length, "pointer_bytes": ctypes.sizeof(ctypes.c_void_p),
        "iosb_bytes": ctypes.sizeof(IOStatusBlock), "information_offset": IOStatusBlock.information.offset,
        **name_flags,
    }), file=sys.stderr)


if __name__ == "__main__":
    main()
