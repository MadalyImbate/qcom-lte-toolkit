"""Extensible device profile definitions for Qualcomm 4G LTE modems."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DeviceProfile:
    """Hardware and firmware behavior profile for a supported modem family."""

    id: str
    name: str
    chipset: str
    edl_entry: str  # "adb_reboot_edl" | "hardware_reset"
    needs_adbd_swap: bool
    notes: str


PROFILES: dict[str, DeviceProfile] = {
    "himi-ufi": DeviceProfile(
        id="himi-ufi",
        name="HiMI UFI (U01)",
        chipset="msm8916",
        edl_entry="hardware_reset",
        needs_adbd_swap=False,
        notes="Uses hardware RESET button during USB plug-in to enter EDL (9008). Patching ro.secure=0 enables root.",
    ),
    "une3022": DeviceProfile(
        id="une3022",
        name="Generic MSM8916 (UNE3022 / MD8610)",
        chipset="msm8916",
        edl_entry="adb_reboot_edl",
        needs_adbd_swap=True,
        notes="Supports `adb reboot edl` directly. User-build adbd refuses uid=0 unless swapped with a userdebug adbd.",
    ),
    "generic-msm8916": DeviceProfile(
        id="generic-msm8916",
        name="Generic Qualcomm MSM8916 4G Stick",
        chipset="msm8916",
        edl_entry="adb_reboot_edl",
        needs_adbd_swap=False,
        notes="Fallback profile for unlisted MSM8916 LTE sticks; falls back to hardware RESET if `adb reboot edl` reboots normally.",
    ),
}


def detect_profile(props: dict[str, str]) -> DeviceProfile:
    """Match connected device properties to the best-known DeviceProfile."""
    model = props.get("ro.product.model", "").lower()
    manufacturer = props.get("ro.product.manufacturer", "").lower()
    display_id = props.get("ro.build.display.id", "").lower()
    build_type = props.get("ro.build.type", "").lower()

    if "himi" in manufacturer or model == "ufi":
        return PROFILES["himi-ufi"]
    if "une3022" in display_id or (build_type == "user" and "msm8916" in model):
        return PROFILES["une3022"]
    return PROFILES["generic-msm8916"]


def list_profiles() -> list[DeviceProfile]:
    """Return all registered device profiles."""
    return list(PROFILES.values())
