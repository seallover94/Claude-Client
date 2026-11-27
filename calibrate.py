#!/usr/bin/env python3
"""
calibrate.py — Screen calibration tool for Mini Empires bots.

Run this with the game open at 1920x1080. It captures your screen and
lets you verify/adjust the minimap and HUD bounding boxes in config.py.

Usage:
    python calibrate.py

It will:
1. Take a full screenshot
2. Draw rectangles showing where the bot thinks the minimap and HUD are
3. Save the annotated image so you can verify the regions
4. Optionally let you click to pick new corners
"""

import cv2
import mss
import numpy as np

from config import MINIMAP_BBOX, RESOURCE_HUD_BBOX, SCREEN_HEIGHT, SCREEN_WIDTH


def draw_bbox(img, bbox, color, label):
    x, y = bbox["left"], bbox["top"]
    w, h = bbox["width"], bbox["height"]
    cv2.rectangle(img, (x, y), (x + w, y + h), color, 2)
    cv2.putText(img, label, (x, y - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)


def main():
    print("Capturing screen...")
    with mss.mss() as sct:
        raw = sct.grab({"left": 0, "top": 0, "width": SCREEN_WIDTH, "height": SCREEN_HEIGHT})
        img = np.array(raw, dtype=np.uint8)
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

    # Draw current bounding boxes
    draw_bbox(img, MINIMAP_BBOX, (0, 255, 0), "MINIMAP")
    draw_bbox(img, RESOURCE_HUD_BBOX, (0, 255, 255), "TREASURY HUD")

    output_path = "calibration_check.png"
    cv2.imwrite(output_path, img)
    print(f"Saved annotated screenshot to: {output_path}")
    print("Open it and verify the green box covers the minimap")
    print("and the yellow box covers the gold/treasury counter.")
    print()
    print("If they're wrong, update MINIMAP_BBOX and RESOURCE_HUD_BBOX in config.py")
    print("with the correct {left, top, width, height} values.")

    # Also crop and save the individual regions for inspection
    minimap_crop = img[
        MINIMAP_BBOX["top"]:MINIMAP_BBOX["top"] + MINIMAP_BBOX["height"],
        MINIMAP_BBOX["left"]:MINIMAP_BBOX["left"] + MINIMAP_BBOX["width"],
    ]
    hud_crop = img[
        RESOURCE_HUD_BBOX["top"]:RESOURCE_HUD_BBOX["top"] + RESOURCE_HUD_BBOX["height"],
        RESOURCE_HUD_BBOX["left"]:RESOURCE_HUD_BBOX["left"] + RESOURCE_HUD_BBOX["width"],
    ]

    cv2.imwrite("calibration_minimap.png", minimap_crop)
    cv2.imwrite("calibration_hud.png", hud_crop)
    print("Saved cropped regions: calibration_minimap.png, calibration_hud.png")


if __name__ == "__main__":
    main()
