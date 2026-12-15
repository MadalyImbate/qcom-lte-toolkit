"""Unit tests for BootImage parser/patcher and device profile detection."""

import gzip
import io
import struct
import tempfile
import unittest
from pathlib import Path

from qcom_lte.core.bootimg import (
    BOOT_MAGIC,
    BootImage,
    extract_ramdisk_file,
    patch_boot_for_root,
    patch_default_prop_text,
)
from qcom_lte.devices.profiles import detect_profile


def _make_cpio_newc(files: dict[str, bytes]) -> bytes:
    buf = bytearray()
    for idx, (name, data) in enumerate(files.items(), start=1):
        name_raw = name.encode("utf-8") + b"\x00"
        hdr = (
            f"070701"
            f"{idx:08x}"
            f"{0o100644:08x}"
            f"{0:08x}{0:08x}"
            f"{1:08x}{0:08x}"
            f"{len(data):08x}"
            f"{0:08x}{0:08x}{0:08x}{0:08x}"
            f"{len(name_raw):08x}"
            f"{0:08x}"
        ).encode("ascii")
        buf.extend(hdr)
        buf.extend(name_raw)
        while len(buf) % 4:
            buf.append(0)
        buf.extend(data)
        while len(buf) % 4:
            buf.append(0)
    trailer = b"TRAILER!!!\x00"
    hdr = (
        f"070701"
        f"{999:08x}"
        f"{0:08x}"
        f"{0:08x}{0:08x}"
        f"{1:08x}{0:08x}"
        f"{0:08x}"
        f"{0:08x}{0:08x}{0:08x}{0:08x}"
        f"{len(trailer):08x}"
        f"{0:08x}"
    ).encode("ascii")
    buf.extend(hdr)
    buf.extend(trailer)
    while len(buf) % 4:
        buf.append(0)
    return bytes(buf)


def _make_synthetic_boot(default_prop: bytes, adbd: bytes, total_size: int = 65536) -> bytes:
    cpio = _make_cpio_newc({"default.prop": default_prop, "sbin/adbd": adbd})
    ramdisk_gz = gzip.compress(cpio, mtime=0)
    img = BootImage(
        total_size=total_size,
        kernel=b"FAKE_KERNEL" * 200,
        kernel_addr=0x80008000,
        ramdisk_gz=ramdisk_gz,
        ramdisk_addr=0x81000000,
        second=b"",
        second_addr=0x80F00000,
        tags_addr=0x80000100,
        page_size=2048,
        dt=b"FAKE_DT" * 100,
        unused=0,
        name=b"\x00" * 16,
        cmdline=b"console=ttyHSL0\x00" + b"\x00" * (512 - 16),
    )
    return img.to_bytes()


class TestBootImgPatcher(unittest.TestCase):
    def test_patch_default_prop_text(self) -> None:
        src = "ro.secure=1\nro.debuggable=0\n"
        out = patch_default_prop_text(src)
        self.assertIn("ro.secure=0", out)
        self.assertIn("ro.debuggable=1", out)

    def test_patch_boot_roundtrip_and_adbd_swap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            boot_in = tmp_path / "boot.bin"
            boot_out = tmp_path / "boot_root.bin"

            raw = _make_synthetic_boot(
                b"ro.secure=1\nro.debuggable=0\n",
                b"OLD_ADBD",
            )
            boot_in.write_bytes(raw)

            info = patch_boot_for_root(boot_in, boot_out, replacement_adbd=b"NEW_ADBD_ROOT")
            self.assertEqual(info["replaced_adbd"], 1)
            self.assertEqual(boot_out.stat().st_size, len(raw))
            self.assertTrue(boot_out.read_bytes().startswith(BOOT_MAGIC))

            new_prop = extract_ramdisk_file(boot_out, "default.prop").decode("utf-8")
            self.assertIn("ro.secure=0", new_prop)
            self.assertIn("ro.debuggable=1", new_prop)
            self.assertEqual(extract_ramdisk_file(boot_out, "sbin/adbd"), b"NEW_ADBD_ROOT")


class TestDeviceProfiles(unittest.TestCase):
    def test_detect_himi_ufi(self) -> None:
        prof = detect_profile({"ro.product.manufacturer": "HiMI", "ro.product.model": "UFI"})
        self.assertEqual(prof.id, "himi-ufi")
        self.assertEqual(prof.edl_entry, "hardware_reset")

    def test_detect_une3022(self) -> None:
        prof = detect_profile(
            {"ro.product.model": "msm8916_32_512", "ro.build.display.id": "UNE3022", "ro.build.type": "user"}
        )
        self.assertEqual(prof.id, "une3022")
        self.assertTrue(prof.needs_adbd_swap)

    def test_detect_fallback(self) -> None:
        prof = detect_profile({"ro.product.model": "CustomStick"})
        self.assertEqual(prof.id, "generic-msm8916")


if __name__ == "__main__":
    unittest.main()
