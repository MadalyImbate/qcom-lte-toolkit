"""Beginner-friendly CLI for Qualcomm 4G LTE USB modems."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from qcom_lte import __version__
from qcom_lte.core import adb, bootimg, edl
from qcom_lte.devices import detect_profile, list_profiles

console = Console()


def _pick_adb_serial(requested: Optional[str]) -> str:
    devices = [d for d in adb.list_devices() if d.state == "device"]
    if not devices:
        raise RuntimeError(
            "No authorized ADB devices found. Connect your modem via USB and check `adb devices`."
        )
    if requested:
        if not any(d.serial == requested for d in devices):
            raise RuntimeError(f"ADB device '{requested}' not found.")
        return requested
    if len(devices) == 1:
        return devices[0].serial

    console.print("[yellow]Multiple ADB devices detected:[/yellow]")
    for idx, dev in enumerate(devices, start=1):
        console.print(f"  {idx}. [bold]{dev.serial}[/bold] ({dev.model or dev.product})")
    choice = console.input("Select device number: ").strip()
    if not choice.isdigit() or not (1 <= int(choice) <= len(devices)):
        raise RuntimeError("Invalid selection.")
    return devices[int(choice) - 1].serial


def _require_edl_device() -> None:
    found = edl.find_edl_devices()
    if not found:
        raise RuntimeError(
            "No Qualcomm EDL (05c6:9008) device detected.\n"
            "Run `qcom-lte edl` or hold the RESET button while plugging in the modem."
        )


def cmd_info(args: argparse.Namespace) -> int:
    """Inspect connected ADB and EDL devices."""
    edl_devs = edl.find_edl_devices()
    if edl_devs:
        console.print(
            Panel.fit(
                "\n".join(
                    f"VID:PID = {d['vid']}:{d['pid']} (Bus {d['bus']} Addr {d['address']})"
                    for d in edl_devs
                ),
                title="[bold green]EDL (9008) Devices Connected[/bold green]",
            )
        )

    try:
        adb_devs = adb.list_devices()
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1

    if not adb_devs:
        if not edl_devs:
            console.print("[yellow]No ADB or EDL devices currently detected.[/yellow]")
        return 0

    table = Table(title="Connected ADB Modems")
    table.add_column("Serial", style="bold cyan")
    table.add_column("Profile")
    table.add_column("Model / Build")
    table.add_column("Baseband")
    table.add_column("SIM")
    table.add_column("Root", style="bold")

    for dev in adb_devs:
        if dev.state != "device":
            table.add_row(dev.serial, dev.state, "-", "-", "-", "-")
            continue
        if args.serial and dev.serial != args.serial:
            continue
        props = adb.collect_device_props(dev.serial)
        profile = detect_profile(props)
        root_str = "[green]YES (uid=0)[/green]" if props.get("is_root") == "yes" else "[red]NO[/red]"
        model_info = f"{props.get('ro.product.model', '?')} ({props.get('ro.build.display.id', '?')})"
        table.add_row(
            dev.serial,
            profile.name,
            model_info,
            props.get("gsm.version.baseband", "?"),
            props.get("gsm.sim.state", "?"),
            root_str,
        )

    console.print(table)
    return 0


def cmd_profiles(_args: argparse.Namespace) -> int:
    """List supported modem profiles."""
    table = Table(title="Supported Device Profiles")
    table.add_column("ID", style="bold cyan")
    table.add_column("Name")
    table.add_column("Chipset")
    table.add_column("EDL Method")
    table.add_column("Swap adbd?")
    table.add_column("Notes")

    for p in list_profiles():
        table.add_row(
            p.id,
            p.name,
            p.chipset,
            p.edl_entry,
            "Yes" if p.needs_adbd_swap else "No",
            p.notes,
        )
    console.print(table)
    return 0


def cmd_edl(args: argparse.Namespace) -> int:
    """Enter Qualcomm EDL (9008) mode."""
    if edl.find_edl_devices():
        console.print("[green]Device is already in EDL (05c6:9008) mode.[/green]")
        return 0

    serial = _pick_adb_serial(args.serial)
    props = adb.collect_device_props(serial)
    profile = detect_profile(props)
    console.print(f"Detected profile: [bold cyan]{profile.name}[/bold cyan]")

    if profile.edl_entry == "hardware_reset":
        console.print(
            Panel(
                "This model ignores `adb reboot edl`.\n"
                "1. Unplug the modem from USB.\n"
                "2. Hold the internal/pinhole [bold]RESET[/bold] button.\n"
                "3. Plug the modem back into USB while holding RESET for 3-5 seconds, then release.",
                title="[bold yellow]Hardware EDL Instructions[/bold yellow]",
            )
        )
        return 0

    console.print(f"Rebooting [bold]{serial}[/bold] into EDL mode...")
    adb.reboot_to_edl(serial)
    for _ in range(10):
        time.sleep(1)
        if edl.find_edl_devices():
            console.print("[green]Success! Device entered EDL (05c6:9008) mode.[/green]")
            return 0

    console.print(
        "[yellow]Device did not appear in 9008 mode after `adb reboot edl`. "
        "Try holding the RESET button while plugging it in.[/yellow]"
    )
    return 1


def cmd_backup(args: argparse.Namespace) -> int:
    """Back up modem partitions via EDL."""
    _require_edl_device()
    out_dir = Path(args.out).resolve()
    skip = () if args.include_userdata else edl.DEFAULT_SKIP_PARTITIONS

    console.print(
        Panel(
            f"Target folder: [bold]{out_dir}[/bold]\n"
            f"Skipping: [bold]{', '.join(skip) if skip else 'None (full dump)'}[/bold]\n"
            "[yellow]Keep this backup private — it contains your unique IMEI and RF calibration.[/yellow]",
            title="[bold cyan]Starting EDL Backup[/bold cyan]",
        )
    )
    rc = edl.backup_device(
        output_dir=out_dir,
        skip_partitions=skip,
        edl_dir=Path(args.edl_dir) if args.edl_dir else None,
        loader=Path(args.loader) if args.loader else None,
    )
    if rc != 0:
        console.print(f"[red]EDL backup failed with exit code {rc}.[/red]")
        return rc

    files = [f for f in out_dir.iterdir() if f.is_file()]
    empty = [f.name for f in files if f.stat().st_size == 0]
    total_mb = sum(f.stat().st_size for f in files) / (1024 * 1024)
    if empty:
        console.print(f"[red]Warning: empty files detected: {', '.join(empty)}[/red]")
        return 1

    console.print(
        f"[bold green]Backup complete![/bold green] {len(files)} files ({total_mb:.2f} MB) saved to {out_dir}"
    )
    return 0


def cmd_patch_boot(args: argparse.Namespace) -> int:
    """Patch a backed-up boot.bin locally without flashing."""
    adbd_bytes = (
        bootimg.extract_ramdisk_file(Path(args.adbd_from_boot), "sbin/adbd")
        if args.adbd_from_boot
        else None
    )
    info = bootimg.patch_boot_for_root(
        boot_in=Path(args.boot_in),
        boot_out=Path(args.boot_out),
        replacement_adbd=adbd_bytes,
    )
    console.print(
        f"[green]Patched boot image saved to {args.boot_out}[/green] "
        f"(ramdisk {info['old_ramdisk_size']} -> {info['new_ramdisk_size']} bytes, "
        f"adbd_swapped={bool(info['replaced_adbd'])})"
    )
    return 0


def cmd_root(args: argparse.Namespace) -> int:
    """Patch boot.bin from a backup directory and flash it via EDL."""
    _require_edl_device()
    backup_dir = Path(args.backup_dir).resolve()
    boot_in = backup_dir / "boot.bin"
    if not boot_in.is_file():
        raise FileNotFoundError(f"boot.bin not found in backup folder: {boot_in}")

    boot_out = backup_dir / "boot_root.bin"
    adbd_bytes = (
        bootimg.extract_ramdisk_file(Path(args.adbd_from_boot), "sbin/adbd")
        if args.adbd_from_boot
        else None
    )
    info = bootimg.patch_boot_for_root(boot_in, boot_out, replacement_adbd=adbd_bytes)
    console.print(
        f"Built [bold]{boot_out.name}[/bold] "
        f"(ramdisk {info['old_ramdisk_size']} -> {info['new_ramdisk_size']} bytes)"
    )

    edl_dir = Path(args.edl_dir) if args.edl_dir else None
    loader = Path(args.loader) if args.loader else None
    rc = edl.write_partition("boot", boot_out, edl_dir=edl_dir, loader=loader)
    if rc != 0:
        console.print(f"[red]Flashing boot failed (exit code {rc}).[/red]")
        return rc

    if not args.no_reset:
        console.print("Rebooting device out of EDL...")
        edl.reset_device(edl_dir=edl_dir, loader=loader)
        console.print("[bold green]Done! Wait ~20s for Android to boot, then run `qcom-lte info`.[/bold green]")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    """Restore a partition from a backup directory via EDL."""
    _require_edl_device()
    backup_dir = Path(args.backup_dir).resolve()
    img_path = backup_dir / f"{args.partition}.bin"
    edl_dir = Path(args.edl_dir) if args.edl_dir else None
    loader = Path(args.loader) if args.loader else None

    console.print(f"Restoring [bold]{args.partition}[/bold] from {img_path}...")
    rc = edl.write_partition(args.partition, img_path, edl_dir=edl_dir, loader=loader)
    if rc == 0 and not args.no_reset:
        edl.reset_device(edl_dir=edl_dir, loader=loader)
    return rc


def cmd_wizard(args: argparse.Namespace) -> int:
    """Interactive beginner-friendly wizard: inspect -> EDL -> backup -> root."""
    console.print(
        Panel.fit(
            "Welcome to [bold cyan]qcom-lte-toolkit[/bold cyan]!\n"
            "This wizard guides you safely: [bold]1) Inspect -> 2) EDL -> 3) Backup -> 4) Root[/bold].\n"
            "[yellow]Tip: Keep only ONE modem plugged in while flashing.[/yellow]",
            title="DIY Modem Wizard",
        )
    )
    cmd_info(argparse.Namespace(serial=None))

    if not edl.find_edl_devices():
        if console.input("\nAttempt to enter EDL mode now? [Y/n]: ").strip().lower() in ("", "y", "yes", "s", "sim"):
            cmd_edl(argparse.Namespace(serial=None))
            if not edl.find_edl_devices():
                console.input("Press Enter once the modem is in EDL (05c6:9008) mode...")

    _require_edl_device()
    default_dir = f"backups/modem_{time.strftime('%Y%m%d_%H%M%S')}"
    out_str = console.input(f"\nBackup directory [{default_dir}]: ").strip() or default_dir
    rc = cmd_backup(
        argparse.Namespace(
            out=out_str,
            edl_dir=args.edl_dir,
            loader=args.loader,
            include_userdata=False,
        )
    )
    if rc != 0:
        return rc

    if console.input("\nFlash permanent ADB root to `boot` now? [Y/n]: ").strip().lower() in ("", "y", "yes", "s", "sim"):
        return cmd_root(
            argparse.Namespace(
                backup_dir=out_str,
                adbd_from_boot=args.adbd_from_boot,
                edl_dir=args.edl_dir,
                loader=args.loader,
                no_reset=False,
            )
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qcom-lte",
        description="CLI toolkit to inspect, back up, root, and restore Qualcomm MSM8916 4G LTE USB modems.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="Show connected ADB and EDL modems")
    p_info.add_argument("-s", "--serial", help="Filter by ADB serial")
    p_info.set_defaults(func=cmd_info)

    p_prof = sub.add_parser("profiles", help="List supported device profiles")
    p_prof.set_defaults(func=cmd_profiles)

    p_edl = sub.add_parser("edl", help="Reboot or guide a modem into Qualcomm EDL (9008) mode")
    p_edl.add_argument("-s", "--serial", help="ADB serial number")
    p_edl.set_defaults(func=cmd_edl)

    p_bak = sub.add_parser("backup", help="Back up all critical partitions via EDL")
    p_bak.add_argument("-o", "--out", required=True, help="Output backup directory")
    p_bak.add_argument("--edl-dir", help="Path to cloned bkerler/edl directory")
    p_bak.add_argument("--loader", help="Path to Qualcomm firehose loader (.bin/.mbn)")
    p_bak.add_argument("--include-userdata", action="store_true", help="Also dump userdata and cache")
    p_bak.set_defaults(func=cmd_backup)

    p_patch = sub.add_parser("patch-boot", help="Patch a backed-up boot.bin locally (no flashing)")
    p_patch.add_argument("--boot-in", required=True, help="Original boot.bin path")
    p_patch.add_argument("--boot-out", required=True, help="Patched boot_root.bin output path")
    p_patch.add_argument("--adbd-from-boot", help="Optional userdebug boot.bin to extract sbin/adbd from")
    p_patch.set_defaults(func=cmd_patch_boot)

    p_root = sub.add_parser("root", help="Patch boot.bin from backup and flash permanent root via EDL")
    p_root.add_argument("-b", "--backup-dir", required=True, help="Backup directory containing boot.bin")
    p_root.add_argument("--adbd-from-boot", help="Optional userdebug boot.bin to extract sbin/adbd from")
    p_root.add_argument("--edl-dir", help="Path to cloned bkerler/edl directory")
    p_root.add_argument("--loader", help="Path to Qualcomm firehose loader (.bin/.mbn)")
    p_root.add_argument("--no-reset", action="store_true", help="Stay in EDL mode after flashing")
    p_root.set_defaults(func=cmd_root)

    p_res = sub.add_parser("restore", help="Restore a backed-up partition via EDL")
    p_res.add_argument("-b", "--backup-dir", required=True, help="Backup directory")
    p_res.add_argument("-p", "--partition", default="boot", help="Partition name (default: boot)")
    p_res.add_argument("--edl-dir", help="Path to cloned bkerler/edl directory")
    p_res.add_argument("--loader", help="Path to Qualcomm firehose loader (.bin/.mbn)")
    p_res.add_argument("--no-reset", action="store_true", help="Stay in EDL mode after flashing")
    p_res.set_defaults(func=cmd_restore)

    p_wiz = sub.add_parser("wizard", help="Interactive guided flow (inspect -> EDL -> backup -> root)")
    p_wiz.add_argument("--edl-dir", help="Path to cloned bkerler/edl directory")
    p_wiz.add_argument("--loader", help="Path to Qualcomm firehose loader (.bin/.mbn)")
    p_wiz.add_argument("--adbd-from-boot", help="Optional userdebug boot.bin to extract sbin/adbd from")
    p_wiz.set_defaults(func=cmd_wizard)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
