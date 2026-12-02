"""Build the ESP32 firmware on the laptop for offline flashing from the Pi."""

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Sequence


DEFAULT_FQBN = "arduino:esp32:nano_nora"


def find_single(directory: Path, pattern: str) -> Path:
    matches = sorted(directory.glob(pattern))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one '{pattern}' file in {directory}, found {len(matches)}.")
    return matches[0]


def arduino_data_dir() -> Path:
    configured = os.environ.get("ARDUINO_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "Arduino15"
    if sys_platform() == "darwin":
        return Path.home() / "Library" / "Arduino15"
    return Path.home() / ".arduino15"


def sys_platform() -> str:
    import sys

    return sys.platform


def find_boot_app0(data_dir: Path) -> Optional[Path]:
    matches = sorted(data_dir.glob("packages/*/hardware/esp32/*/tools/partitions/boot_app0.bin"))
    return matches[-1] if matches else None


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sketch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--arduino-cli", default="arduino-cli")
    parser.add_argument("--fqbn", default=os.environ.get("ESP32_FQBN", DEFAULT_FQBN))
    args = parser.parse_args(argv)

    sketch = args.sketch.resolve()
    if not sketch.is_file():
        raise SystemExit(f"Sketch not found: {sketch}")
    if shutil.which(args.arduino_cli) is None:
        raise SystemExit(f"Arduino CLI not found: {args.arduino_cli}")

    output = args.output.resolve()
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)

    print(f"Compiling {sketch.name} for {args.fqbn}...")
    subprocess.run(
        [
            args.arduino_cli,
            "compile",
            "--fqbn",
            args.fqbn,
            "--output-dir",
            str(output),
            str(sketch.parent),
        ],
        check=True,
    )

    images = [
        {"offset": "0x0", "file": "bootloader.bin", "source": find_single(output, "*.bootloader.bin")},
        {"offset": "0x8000", "file": "partitions.bin", "source": find_single(output, "*.partitions.bin")},
        {"offset": "0x10000", "file": "firmware.bin", "source": find_single(output, "*.ino.bin")},
    ]
    boot_app0 = find_boot_app0(arduino_data_dir())
    if boot_app0 is not None:
        images.insert(2, {"offset": "0xe000", "file": "boot_app0.bin", "source": boot_app0})

    for image in images:
        source = image.pop("source")
        shutil.copy2(source, output / image["file"])

    manifest = {
        "sketch": str(sketch),
        "fqbn": args.fqbn,
        "images": [{"offset": image["offset"], "file": image["file"]} for image in images],
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Prepared offline ESP32 flash bundle in {output}")


if __name__ == "__main__":
    main()
