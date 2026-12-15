"""Qualcomm EDL (9008) detection and wrapper around bkerler/edl."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

import usb.core

EDL_VID = 0x05C6
EDL_PID = 0x9008
DEFAULT_SKIP_PARTITIONS = ("userdata", "cache")


def find_edl_devices() -> list[dict[str, str]]:
    """Detect Qualcomm 9008 devices currently connected on USB."""
    found = []
    for dev in usb.core.find(find_all=True, idVendor=EDL_VID, idProduct=EDL_PID) or []:
        found.append(
            {
                "vid": f"{dev.idVendor:04x}",
                "pid": f"{dev.idProduct:04x}",
                "bus": str(getattr(dev, "bus", "?")),
                "address": str(getattr(dev, "address", "?")),
            }
        )
    return found


def resolve_edl_script(edl_dir: Optional[Path] = None) -> Path:
    """Locate `edl.py` from an explicit path, env var `QCOM_LTE_EDL_DIR`, or sibling folder."""
    candidates: list[Path] = []
    if edl_dir:
        candidates.append(edl_dir / "edl.py")
    env_dir = os.environ.get("QCOM_LTE_EDL_DIR")
    if env_dir:
        candidates.append(Path(env_dir) / "edl.py")
    # Common relative locations from cwd or toolkit root
    cwd = Path.cwd()
    candidates.extend(
        [
            cwd / "edl" / "edl.py",
            cwd.parent / "edl" / "edl.py",
            Path(__file__).resolve().parents[4] / "edl" / "edl.py",
        ]
    )
    for c in candidates:
        if c.is_file():
            return c
    raise FileNotFoundError(
        "Could not find bkerler/edl (`edl.py`). "
        "Pass --edl-dir or set QCOM_LTE_EDL_DIR to your cloned `edl` folder."
    )


def _run_edl(args: list[str], edl_dir: Optional[Path] = None, loader: Optional[Path] = None) -> int:
    edl_script = resolve_edl_script(edl_dir)
    cmd = [sys.executable, str(edl_script), *args, "--memory=emmc"]
    if loader:
        cmd.append(f"--loader={loader}")
    proc = subprocess.run(cmd, cwd=str(edl_script.parent))
    return proc.returncode


def print_gpt(edl_dir: Optional[Path] = None, loader: Optional[Path] = None) -> int:
    """Print the eMMC GPT partition table via EDL."""
    return _run_edl(["printgpt"], edl_dir=edl_dir, loader=loader)


def backup_device(
    output_dir: Path,
    skip_partitions: tuple[str, ...] = DEFAULT_SKIP_PARTITIONS,
    edl_dir: Optional[Path] = None,
    loader: Optional[Path] = None,
) -> int:
    """Back up all partitions (except skipped ones) + GPT + rawprogram0.xml."""
    output_dir.mkdir(parents=True, exist_ok=True)
    args = ["rl", str(output_dir), "--genxml"]
    if skip_partitions:
        args.append(f"--skip={','.join(skip_partitions)}")
    return _run_edl(args, edl_dir=edl_dir, loader=loader)


def write_partition(
    partition: str,
    image_path: Path,
    edl_dir: Optional[Path] = None,
    loader: Optional[Path] = None,
) -> int:
    """Flash a single partition image via EDL."""
    if not image_path.is_file():
        raise FileNotFoundError(f"Image file not found: {image_path}")
    return _run_edl(["w", partition, str(image_path)], edl_dir=edl_dir, loader=loader)


def reset_device(edl_dir: Optional[Path] = None, loader: Optional[Path] = None) -> int:
    """Reboot the device out of EDL mode back into normal OS."""
    return _run_edl(["reset"], edl_dir=edl_dir, loader=loader)
