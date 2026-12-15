# qcom-lte-toolkit

A beginner-friendly, extensible CLI toolkit to **inspect, back up, root, and restore** Qualcomm `MSM8916` 4G LTE USB modems (UFI / OpenStick / generic Android LTE dongles).

> [!CAUTION]
> **Always back up before modifying any partition.** Your backup contains unique radio calibration and IMEI partitions (`modemst1`, `modemst2`, `fsg`, `fsc`, `persist`). Never share your backup files publicly.

---

## Features

- **Auto-detects connected modems** (ADB & Qualcomm EDL `05c6:9008`) and matches them to a device profile.
- **Safe EDL Backup (`qcom-lte backup`)**: dumps all critical partitions, GPT tables, and `rawprogram0.xml`, and verifies no file is empty.
- **Pure-Python Boot Patcher (`qcom-lte root`)**: patches `ro.secure=0` and `ro.debuggable=1` directly inside `boot.bin` (with optional `sbin/adbd` swap for `user` builds) — **no third-party root APKs needed**.
- **One-command Restore (`qcom-lte restore`)**: revert `boot` or any partition back to stock anytime.
- **Interactive Wizard (`qcom-lte wizard`)**: step-by-step guided workflow for beginners.
- **Extensible Device Profiles**: add new modems cleanly in `src/qcom_lte/devices/profiles.py`.

---

## Supported Devices

| Profile ID | Model / Firmware | EDL Entry Method | `sbin/adbd` Swap Needed? |
| :--- | :--- | :--- | :--- |
| `himi-ufi` | HiMI UFI (`U01`, `userdebug`) | Hold hardware `RESET` while plugging USB | No |
| `une3022` | Generic MSM8916 (`UNE3022` / `MD8610`, `user`) | `adb reboot edl` | Yes (from a `userdebug` `boot.bin`) |
| `generic-msm8916` | Other Qualcomm MSM8916 LTE sticks | `adb reboot edl` (fallback: `RESET`) | No |

---

## Requirements

1. **Python 3.10+**
2. **Android Platform Tools (`adb`)**:
   - Windows: `winget install Google.PlatformTools`
   - Linux/macOS: install `android-tools-adb` / `android-platform-tools`
3. **`bkerler/edl`** (Qualcomm Sahara/Firehose client) + your chipset loader (e.g. `msm8916`):
   ```bash
   git clone https://github.com/bkerler/edl.git
   pip install -r edl/requirements.txt
   ```
4. **Windows USB Driver for EDL (`05c6:9008`)**:
   - Download **Zadig** (<https://zadig.akeo.ie/>).
   - When the modem is in EDL mode (`QHSUSB__BULK` / `05c6:9008`), open Zadig → **Options → List All Devices** → select **`QHSUSB__BULK` (`05C6 9008`)** → install **WinUSB**.

---

## Installation

```bash
git clone https://github.com/MadalyImbate/qcom-lte-toolkit.git
cd qcom-lte-toolkit
pip install -e .
```

*(Optional)* Set the path to your cloned `bkerler/edl` folder once so you don't need `--edl-dir` every time:
```powershell
$env:QCOM_LTE_EDL_DIR = "C:\path\to\edl"
```

---

## Quick Start (Beginner Guide)

> **Tip:** Plug in **only one modem** at a time while backing up or flashing in EDL mode.

### Option A — Guided Wizard (easiest)
```bash
qcom-lte wizard
```

### Option B — Step-by-Step Commands

1. **Inspect your connected modem:**
   ```bash
   qcom-lte info
   ```
2. **Enter Qualcomm EDL (`9008`) mode:**
   ```bash
   qcom-lte edl
   ```
3. **Create a full backup (always do this first!):**
   ```bash
   qcom-lte backup -o backups/my_modem
   ```
4. **Enable permanent ADB root:**
   - Standard (`userdebug` builds like `HiMI UFI`):
     ```bash
     qcom-lte root -b backups/my_modem
     ```
   - `user` builds whose stock `adbd` refuses `uid=0` (like `UNE3022`):
     ```bash
     qcom-lte root -b backups/my_modem --adbd-from-boot path/to/userdebug_boot.bin
     ```
5. **Verify root after reboot (~20 seconds):**
   ```bash
   qcom-lte info
   ```
   You should see `Root: YES (uid=0)`.

6. **Restore stock `boot` anytime:**
   ```bash
   qcom-lte edl
   qcom-lte restore -b backups/my_modem -p boot
   ```

---

## Project Structure

```text
qcom-lte-toolkit/
├── pyproject.toml
├── README.md
├── .gitignore
├── src/qcom_lte/
│   ├── cli.py                 # CLI commands & beginner wizard
│   ├── core/
│   │   ├── adb.py             # ADB discovery, properties, reboot helpers
│   │   ├── edl.py             # Qualcomm 9008 USB detection & edl.py wrapper
│   │   └── bootimg.py         # Pure-Python ANDROID! boot.img parser & patcher
│   └── devices/
│       └── profiles.py        # Extensible device profiles & auto-detection
└── tests/
    └── test_bootimg_and_profiles.py
```

### Adding a New Device Profile

Open `src/qcom_lte/devices/profiles.py`, add a new `DeviceProfile` entry to `PROFILES`, and add a matching rule in `detect_profile()`.

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```

---

## License

MIT License
