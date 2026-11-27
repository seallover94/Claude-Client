#!/usr/bin/env python3
"""
calibrate_mumu.py — Screen calibration tool for MuMu Player bots.

Captures the emulator screen via ADB screencap and draws bounding boxes
so you can verify the minimap and HUD regions in config_mumu.py.

Usage:
    python calibrate_mumu.py                    # Uses first device (eco / 7555)
    python calibrate_mumu.py --role aggro       # Uses aggro device (7557)
    python calibrate_mumu.py --device 127.0.0.1:7555
"""

import argparse
import subprocess
import sys

import cv2
import numpy as np

from config_mumu import (
    EMU_HEIGHT,
    EMU_WIDTH,
    MINIMAP_BBOX,
    MUMU_ADB_DEVICES,
    RESOURCE_HUD_BBOX,
    UI_BUILD_MENU_BTN,
    UI_SELECT_ALL_MILITARY,
    VALID_ROLES,
)


def adb_screencap(device: str) -> np.ndarray | None:
    subprocess.run(["adb", "connect", device], capture_output=True, timeout=5)
    result = subprocess.run(
        ["adb", "-s", device, "exec-out", "screencap", "-p"],
        capture_output=True, timeout=10,
    )
    if not result.stdout or len(result.stdout) < 100:
        return None
    arr = np.frombuffer(result.stdout, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is not None:
        h, w = img.shape[:2]
        if w != EMU_WIDTH or h != EMU_HEIGHT:
            img = cv2.resize(img, (EMU_WIDTH, EMU_HEIGHT))
    return img


def draw_bbox(img, bbox, color, label):
    x, y = bbox["left"], bbox["top"]
    w, h = bbox["width"], bbox["height"]
    cv2.rectangle(img, (x, y), (x + w, y + h), color, 2)
    cv2.putText(img, label, (x, y - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)


def draw_crosshair(img, pos, color, label):
    x, y = pos
    cv2.drawMarker(img, (x, y), color, cv2.MARKER_CROSS, 20, 2)
    cv2.putText(img, label, (x + 12, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1)


def main():
    parser = argparse.ArgumentParser(description="MuMu calibration tool")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--role", choices=VALID_ROLES, default="eco")
    group.add_argument("--device", type=str)
    args = parser.parse_args()

    device = args.device or MUMU_ADB_DEVICES[args.role]
    print(f"Capturing from {device}...")

    img = adb_screencap(device)
    if img is None:
        print("ERROR: Could not capture screen. Is MuMu running and ADB connected?")
        print(f"  Try: adb connect {device}")
        sys.exit(1)

    print(f"Captured {img.shape[1]}x{img.shape[0]} image.")

    draw_bbox(img, MINIMAP_BBOX, (0, 255, 0), "MINIMAP")
    draw_bbox(img, RESOURCE_HUD_BBOX, (0, 255, 255), "TREASURY HUD")
    draw_crosshair(img, UI_BUILD_MENU_BTN, (255, 0, 255), "Build Menu")
    draw_crosshair(img, UI_SELECT_ALL_MILITARY, (0, 0, 255), "Select Military")

    out = "calibration_mumu_check.png"
    cv2.imwrite(out, img)
    print(f"Saved: {out}")

    minimap = img[
        MINIMAP_BBOX["top"]:MINIMAP_BBOX["top"] + MINIMAP_BBOX["height"],
        MINIMAP_BBOX["left"]:MINIMAP_BBOX["left"] + MINIMAP_BBOX["width"],
    ]
    hud = img[
        RESOURCE_HUD_BBOX["top"]:RESOURCE_HUD_BBOX["top"] + RESOURCE_HUD_BBOX["height"],
        RESOURCE_HUD_BBOX["left"]:RESOURCE_HUD_BBOX["left"] + RESOURCE_HUD_BBOX["width"],
    ]
    cv2.imwrite("calibration_mumu_minimap.png", minimap)
    cv2.imwrite("calibration_mumu_hud.png", hud)
    print("Saved: calibration_mumu_minimap.png, calibration_mumu_hud.png")
    print()
    print("Open calibration_mumu_check.png and verify:")
    print("  - Green box covers the minimap")
    print("  - Yellow box covers the treasury/gold counter")
    print("  - Magenta cross is on the build menu button")
    print("  - Red cross is on the select-all-military button")
    print()
    print("If wrong, update the positions in config_mumu.py")


if __name__ == "__main__":
    main()
