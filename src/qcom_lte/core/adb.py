"""ADB helper utilities for inspecting and rebooting 4G LTE USB modems."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional


@dataclass
class AdbDevice:
    """Represents a connected ADB device and its basic properties."""

    serial: str
    state: str
    model: str = ""
    product: str = ""
    device: str = ""


def find_adb_binary() -> str:
    """Locate the `adb` executable in PATH or raise a helpful error."""
    path = shutil.which("adb")
    if not path:
        raise FileNotFoundError(
            "ADB binary ('adb') not found in PATH. "
            "Install Android Platform Tools: winget install Google.PlatformTools"
        )
    return path


def run_adb(args: list[str], serial: Optional[str] = None, timeout: int = 15) -> str:
    """Execute an ADB command and return stripped stdout."""
    adb = find_adb_binary()
    cmd = [adb]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"ADB command failed ({' '.join(cmd)}): {err}")
    return proc.stdout.strip()


def list_devices() -> list[AdbDevice]:
    """Return all devices currently visible to `adb devices -l`."""
    out = run_adb(["devices", "-l"])
    devices: list[AdbDevice] = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        meta = {}
        for token in parts[2:]:
            if ":" in token:
                k, v = token.split(":", 1)
                meta[k] = v
        devices.append(
            AdbDevice(
                serial=serial,
                state=state,
                model=meta.get("model", ""),
                product=meta.get("product", ""),
                device=meta.get("device", ""),
            )
        )
    return devices


def collect_device_props(serial: str) -> dict[str, str]:
    """Collect key hardware, build, SIM, and root status properties from a modem."""
    script = (
        "id;"
        "echo '---';"
        "for p in ro.product.manufacturer ro.product.model ro.product.device "
        "ro.board.platform ro.build.version.release ro.build.type ro.build.display.id "
        "gsm.version.baseband ro.secure ro.debuggable ro.adb.secure "
        "gsm.sim.state gsm.operator.alpha sys.usb.config; do "
        "echo \"$p=$(getprop $p)\"; "
        "done"
    )
    out = run_adb(["shell", script], serial=serial)
    props: dict[str, str] = {}
    if "---" in out:
        id_part, prop_part = out.split("---", 1)
        props["_id"] = id_part.strip()
        props["is_root"] = "yes" if "uid=0(root)" in id_part else "no"
    else:
        prop_part = out
    for line in prop_part.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()
    return props


def reboot_to_edl(serial: str) -> None:
    """Attempt software reboot into Qualcomm EDL (9008) mode."""
    run_adb(["reboot", "edl"], serial=serial, timeout=10)


def reboot_to_bootloader(serial: str) -> None:
    """Reboot the device into Fastboot/bootloader mode."""
    run_adb(["reboot", "bootloader"], serial=serial, timeout=10)
