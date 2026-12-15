"""Pure-Python Android boot.img parser, ramdisk patcher, and rebuilder."""

from __future__ import annotations

import gzip
import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

BOOT_MAGIC = b"ANDROID!"
CPIO_MAGICS = (b"070701", b"070702")


def _align(n: int, boundary: int) -> int:
    return ((n + boundary - 1) // boundary) * boundary


def _pad(data: bytes, boundary: int) -> bytes:
    rem = len(data) % boundary
    return data if rem == 0 else data + b"\x00" * (boundary - rem)


@dataclass
class BootImage:
    """In-memory representation of an Android boot image."""

    total_size: int
    kernel: bytes
    kernel_addr: int
    ramdisk_gz: bytes
    ramdisk_addr: int
    second: bytes
    second_addr: int
    tags_addr: int
    page_size: int
    dt: bytes
    unused: int
    name: bytes
    cmdline: bytes

    @classmethod
    def from_bytes(cls, data: bytes) -> "BootImage":
        if len(data) < 608 or data[:8] != BOOT_MAGIC:
            raise ValueError("Invalid Android boot image (missing ANDROID! magic).")
        (
            kernel_size,
            kernel_addr,
            ramdisk_size,
            ramdisk_addr,
            second_size,
            second_addr,
            tags_addr,
            page_size,
            dt_size,
            unused,
        ) = struct.unpack("<10I", data[8:48])
        name = data[48:64]
        cmdline = data[64:576]

        off_kernel = page_size
        off_ramdisk = off_kernel + _align(kernel_size, page_size)
        off_second = off_ramdisk + _align(ramdisk_size, page_size)
        off_dt = off_second + _align(second_size, page_size)
        end_dt = off_dt + _align(dt_size, page_size)

        if any(data[end_dt:]):
            raise ValueError(
                "Boot image contains non-zero trailing signature/AVB data after DT; "
                "refusing automatic patch for safety."
            )

        return cls(
            total_size=len(data),
            kernel=data[off_kernel : off_kernel + kernel_size],
            kernel_addr=kernel_addr,
            ramdisk_gz=data[off_ramdisk : off_ramdisk + ramdisk_size],
            ramdisk_addr=ramdisk_addr,
            second=data[off_second : off_second + second_size],
            second_addr=second_addr,
            tags_addr=tags_addr,
            page_size=page_size,
            dt=data[off_dt : off_dt + dt_size],
            unused=unused,
            name=name,
            cmdline=cmdline,
        )

    def to_bytes(self) -> bytes:
        """Serialize the boot image back to exact partition size with updated SHA-1."""
        sha = hashlib.sha1()
        for chunk in (self.kernel, self.ramdisk_gz, self.second, self.dt):
            sha.update(chunk)
            sha.update(struct.pack("<I", len(chunk)))
        img_id = sha.digest() + b"\x00" * 12

        hdr = bytearray(self.page_size)
        hdr[0:8] = BOOT_MAGIC
        hdr[8:48] = struct.pack(
            "<10I",
            len(self.kernel),
            self.kernel_addr,
            len(self.ramdisk_gz),
            self.ramdisk_addr,
            len(self.second),
            self.second_addr,
            self.tags_addr,
            self.page_size,
            len(self.dt),
            self.unused,
        )
        hdr[48:64] = self.name
        hdr[64:576] = self.cmdline
        hdr[576:608] = img_id

        out = bytearray()
        out.extend(hdr)
        out.extend(_pad(self.kernel, self.page_size))
        out.extend(_pad(self.ramdisk_gz, self.page_size))
        if self.second:
            out.extend(_pad(self.second, self.page_size))
        if self.dt:
            out.extend(_pad(self.dt, self.page_size))

        if len(out) > self.total_size:
            raise ValueError(
                f"Patched boot image ({len(out)} bytes) exceeds partition size ({self.total_size} bytes)."
            )
        out.extend(b"\x00" * (self.total_size - len(out)))
        return bytes(out)


def _iter_cpio(cpio_data: bytes):
    pos = 0
    while pos + 110 <= len(cpio_data):
        hdr = bytearray(cpio_data[pos : pos + 110])
        if bytes(hdr[:6]) not in CPIO_MAGICS:
            break
        namesize = int(hdr[94:102], 16)
        filesize = int(hdr[54:62], 16)
        name_start = pos + 110
        name_raw = cpio_data[name_start : name_start + namesize]
        fname = name_raw[:-1].decode("utf-8", errors="replace")
        data_start = _align(name_start + namesize, 4)
        fdata = cpio_data[data_start : data_start + filesize]
        pos = _align(data_start + filesize, 4)
        yield fname, hdr, name_raw, fdata
        if fname == "TRAILER!!!":
            break


def extract_ramdisk_file(boot_path: Path, target_entry: str) -> bytes:
    """Extract a single file (e.g. `default.prop` or `sbin/adbd`) from a boot image."""
    img = BootImage.from_bytes(boot_path.read_bytes())
    cpio_data = gzip.decompress(img.ramdisk_gz)
    for fname, _, _, fdata in _iter_cpio(cpio_data):
        if fname == target_entry:
            return fdata
    raise FileNotFoundError(f"Entry '{target_entry}' not found in ramdisk of {boot_path}")


def patch_default_prop_text(text: str) -> str:
    """Ensure `ro.secure=0` and `ro.debuggable=1` in default.prop text."""
    lines = text.splitlines()
    found_secure = False
    found_debug = False
    out_lines: list[str] = []
    for line in lines:
        if line.startswith("ro.secure="):
            out_lines.append("ro.secure=0")
            found_secure = True
        elif line.startswith("ro.debuggable="):
            out_lines.append("ro.debuggable=1")
            found_debug = True
        else:
            out_lines.append(line)
    if not found_secure:
        out_lines.append("ro.secure=0")
    if not found_debug:
        out_lines.append("ro.debuggable=1")
    suffix = "\n" if text.endswith("\n") else ""
    return "\n".join(out_lines) + suffix


def patch_boot_for_root(
    boot_in: Path,
    boot_out: Path,
    replacement_adbd: Optional[bytes] = None,
) -> dict[str, int]:
    """Patch `default.prop` (and optionally `sbin/adbd`) in a boot image for permanent ADB root."""
    img = BootImage.from_bytes(boot_in.read_bytes())
    cpio_data = gzip.decompress(img.ramdisk_gz)

    out_cpio = bytearray()
    patched_prop = False
    replaced_adbd = False

    for fname, hdr, name_raw, fdata in _iter_cpio(cpio_data):
        if fname == "default.prop":
            new_text = patch_default_prop_text(fdata.decode("utf-8"))
            fdata = new_text.encode("utf-8")
            hdr[54:62] = f"{len(fdata):08x}".encode("ascii")
            patched_prop = True
        elif fname == "sbin/adbd" and replacement_adbd is not None:
            fdata = replacement_adbd
            hdr[54:62] = f"{len(fdata):08x}".encode("ascii")
            replaced_adbd = True

        entry = bytearray()
        entry.extend(hdr)
        entry.extend(name_raw)
        entry = bytearray(_pad(bytes(entry), 4))
        entry.extend(fdata)
        entry = bytearray(_pad(bytes(entry), 4))
        out_cpio.extend(entry)

    if not patched_prop:
        raise RuntimeError("default.prop was not found inside the boot ramdisk.")

    old_ramdisk_size = len(img.ramdisk_gz)
    img.ramdisk_gz = gzip.compress(bytes(out_cpio), compresslevel=9, mtime=0)
    boot_out.parent.mkdir(parents=True, exist_ok=True)
    boot_out.write_bytes(img.to_bytes())

    return {
        "old_ramdisk_size": old_ramdisk_size,
        "new_ramdisk_size": len(img.ramdisk_gz),
        "replaced_adbd": int(replaced_adbd),
        "output_size": img.total_size,
    }
