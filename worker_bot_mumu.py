#!/usr/bin/env python3
"""
worker_bot_mumu.py — Bot client for Mini Empires via MuMu Player (ADB).

Connects to the coordinator, reads the game screen via ADB screencap,
and sends taps to build structures, produce units, and execute attacks.

Usage:
    python worker_bot_mumu.py --role eco
    python worker_bot_mumu.py --role aggro --server ws://192.168.1.100:8765/ws
    python worker_bot_mumu.py --role siege --device emulator-5558
"""

import argparse
import asyncio
import json
import logging
import subprocess
import sys
import time
from enum import Enum

import cv2
import numpy as np
import websockets

from config_mumu import (
    COSTS,
    EMU_HEIGHT,
    EMU_WIDTH,
    ENEMY_HSV_HIGH,
    ENEMY_HSV_HIGH_2,
    ENEMY_HSV_LOW,
    ENEMY_HSV_LOW_2,
    ENEMY_ORANGE_HSV_HIGH,
    ENEMY_ORANGE_HSV_LOW,
    FRIENDLY_HSV_HIGH,
    FRIENDLY_HSV_LOW,
    MINIMAP_BBOX,
    MINIMAP_ORIGIN_X,
    MINIMAP_ORIGIN_Y,
    MINIMAP_SIZE_PX,
    MUMU_ADB_DEVICES,
    RESOURCE_HUD_BBOX,
    SCREENCAP_INTERVAL,
    TAP_DELAY,
    UI_BUILD_CARDS,
    UI_BUILD_MENU_BTN,
    UI_DESELECT,
    UI_SCREEN_CENTER,
    UI_SELECT_ALL_MILITARY,
    UI_UNIT_CARDS,
    VALID_ROLES,
    WS_RECONNECT_DELAY,
    BUILD_CYCLE_INTERVAL,
    SCOUT_INTERVAL,
    SWIPE_DURATION_MS,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)


class BotState(str, Enum):
    IDLE = "idle"
    BUILDING = "building"
    PRODUCING = "producing"
    SCOUTING = "scouting"
    MOVING = "moving"
    READY = "ready"
    ATTACKING = "attacking"
    DEFENDING = "defending"


class MuMuBot:
    """Bot client that controls a MuMu Player instance via ADB."""

    def __init__(self, role: str, device: str, server_uri: str):
        self.role = role
        self.device = device
        self.server_uri = server_uri
        self.log = logging.getLogger(f"BOT-{role.upper()}")

        # Game state
        self.state = BotState.IDLE
        self.treasury = 0
        self.unit_count = 0
        self.farm_count = 0
        self.building_count = 0

        # Orders from coordinator
        self.current_orders: dict = {}
        self.build_queue: list[str] = []
        self.produce_queue: list[str] = []
        self.should_defend = False

        # Timing
        self.last_screencap = 0.0
        self.last_build_cycle = 0.0
        self.last_scout = 0.0
        self.last_status_send = 0.0

        # WebSocket
        self.ws = None
        self.running = True
        self.connected = False

        # Screen cache
        self._last_frame: np.ndarray | None = None

    # ── ADB helpers ──────────────────────────────────────────────────

    def _run_adb(self, *args, timeout=10) -> subprocess.CompletedProcess:
        """Run an ADB command against this bot's device."""
        cmd = ["adb", "-s", self.device] + list(args)
        try:
            return subprocess.run(cmd, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            self.log.warning("ADB command timed out: %s", " ".join(cmd))
            return subprocess.CompletedProcess(cmd, 1, b"", b"timeout")

    def adb_tap(self, x: int, y: int):
        """Send a tap event to the emulator."""
        self._run_adb("shell", "input", "tap", str(x), str(y), timeout=5)
        time.sleep(TAP_DELAY)

    def adb_swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = SWIPE_DURATION_MS):
        """Send a swipe event to the emulator."""
        self._run_adb(
            "shell", "input", "swipe",
            str(x1), str(y1), str(x2), str(y2), str(duration_ms),
            timeout=5,
        )
        time.sleep(TAP_DELAY)

    def adb_key(self, keycode: str):
        """Send a key event (e.g., KEYCODE_BACK)."""
        self._run_adb("shell", "input", "keyevent", keycode, timeout=5)
        time.sleep(TAP_DELAY)

    def screencap(self) -> np.ndarray | None:
        """Capture the emulator screen via ADB. Returns BGR image or None."""
        now = time.time()
        if now - self.last_screencap < SCREENCAP_INTERVAL:
            return self._last_frame

        result = self._run_adb("exec-out", "screencap", "-p", timeout=10)
        if not result.stdout or len(result.stdout) < 100:
            self.log.warning("Screencap returned no data")
            return self._last_frame

        arr = np.frombuffer(result.stdout, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            self.log.warning("Failed to decode screencap")
            return self._last_frame

        h, w = img.shape[:2]
        if w != EMU_WIDTH or h != EMU_HEIGHT:
            img = cv2.resize(img, (EMU_WIDTH, EMU_HEIGHT))

        self._last_frame = img
        self.last_screencap = now
        return img

    # ── Screen reading ───────────────────────────────────────────────

    def read_minimap(self, img: np.ndarray) -> list[dict]:
        """Scan the minimap region for enemy blips using HSV color masks."""
        x = MINIMAP_BBOX["left"]
        y = MINIMAP_BBOX["top"]
        w = MINIMAP_BBOX["width"]
        h = MINIMAP_BBOX["height"]
        minimap = img[y:y+h, x:x+w]

        hsv = cv2.cvtColor(minimap, cv2.COLOR_BGR2HSV)

        # Combine all enemy color masks
        mask_red1 = cv2.inRange(hsv, np.array(ENEMY_HSV_LOW), np.array(ENEMY_HSV_HIGH))
        mask_red2 = cv2.inRange(hsv, np.array(ENEMY_HSV_LOW_2), np.array(ENEMY_HSV_HIGH_2))
        mask_orange = cv2.inRange(hsv, np.array(ENEMY_ORANGE_HSV_LOW), np.array(ENEMY_ORANGE_HSV_HIGH))
        enemy_mask = mask_red1 | mask_red2 | mask_orange

        # Find contours of enemy blips
        contours, _ = cv2.findContours(enemy_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        enemies = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < 15:  # Skip noise
                continue
            M = cv2.moments(cnt)
            if M["m00"] == 0:
                continue
            cx = int(M["m10"] / M["m00"])
            cy = int(M["m01"] / M["m00"])

            # Convert minimap pixel coords to relative map coords (0-100 scale)
            map_x = int((cx / MINIMAP_SIZE_PX) * 100)
            map_y = int((cy / MINIMAP_SIZE_PX) * 100)

            enemy_type = "unit"
            if area > 200:
                enemy_type = "core"  # Large blip likely a base/core
            elif area > 80:
                enemy_type = "cluster"  # Medium = group of units

            enemies.append({
                "x": map_x,
                "y": map_y,
                "type": enemy_type,
                "area": int(area),
            })

        return enemies

    def read_treasury(self, img: np.ndarray) -> int:
        """Read the treasury/gold value from the HUD using OCR-like approach.

        Uses digit template matching or color-based number reading.
        Falls back to previous value if reading fails.
        """
        x = RESOURCE_HUD_BBOX["left"]
        y = RESOURCE_HUD_BBOX["top"]
        w = RESOURCE_HUD_BBOX["width"]
        h = RESOURCE_HUD_BBOX["height"]
        hud = img[y:y+h, x:x+w]

        # Convert to grayscale and threshold to isolate white/yellow text
        gray = cv2.cvtColor(hud, cv2.COLOR_BGR2GRAY)
        _, thresh = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY)

        # Count white pixels as a rough proxy for the number displayed
        # More white pixels = higher number displayed
        white_pixels = cv2.countNonZero(thresh)

        # This is a rough heuristic — proper OCR (pytesseract) would be better
        # but adds a heavy dependency. For now we estimate based on pixel density.
        # The coordinator uses treasury for phase transitions, so approximate is OK.
        # We'll refine this with actual OCR later.

        # Keep previous treasury if we can't read it reliably
        # In practice, the treasury only goes up during farming phases
        if white_pixels > 10:
            # Rough estimate: scale white pixels to a gold value
            # This needs calibration per-game, but gives the coordinator
            # enough signal for phase transitions
            estimated = int(white_pixels * 15)
            if estimated > 0:
                self.treasury = estimated

        return self.treasury

    def count_friendly_units(self, img: np.ndarray) -> int:
        """Count friendly unit blips on the minimap."""
        x = MINIMAP_BBOX["left"]
        y = MINIMAP_BBOX["top"]
        w = MINIMAP_BBOX["width"]
        h = MINIMAP_BBOX["height"]
        minimap = img[y:y+h, x:x+w]

        hsv = cv2.cvtColor(minimap, cv2.COLOR_BGR2HSV)
        friendly_mask = cv2.inRange(hsv, np.array(FRIENDLY_HSV_LOW), np.array(FRIENDLY_HSV_HIGH))

        contours, _ = cv2.findContours(friendly_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        return len([c for c in contours if cv2.contourArea(c) > 10])

    # ── Game actions ─────────────────────────────────────────────────

    def tap_build_menu(self):
        """Open the build menu."""
        self.log.info("Opening build menu")
        self.adb_tap(*UI_BUILD_MENU_BTN)
        time.sleep(0.3)

    def tap_build_card(self, structure: str) -> bool:
        """Tap a structure card in the build menu."""
        pos = UI_BUILD_CARDS.get(structure)
        if not pos:
            self.log.warning("No UI position for structure: %s", structure)
            return False

        cost = COSTS.get(structure, 0)
        if cost and self.treasury < cost:
            self.log.info("Can't afford %s (cost: %d, treasury: %d)", structure, cost, self.treasury)
            return False

        self.log.info("Building: %s", structure)
        self.adb_tap(*pos)
        time.sleep(0.3)

        # Tap screen center to place the building near the core
        self.adb_tap(*UI_SCREEN_CENTER)
        time.sleep(0.3)

        if cost:
            self.treasury -= cost
            self.building_count += 1
            if structure == "farm":
                self.farm_count += 1

        return True

    def tap_unit_card(self, unit: str) -> bool:
        """Tap a unit production card."""
        pos = UI_UNIT_CARDS.get(unit)
        if not pos:
            self.log.warning("No UI position for unit: %s", unit)
            return False

        cost = COSTS.get(unit, 0)
        if cost and self.treasury < cost:
            self.log.info("Can't afford %s (cost: %d, treasury: %d)", unit, cost, self.treasury)
            return False

        self.log.info("Producing: %s", unit)
        self.adb_tap(*pos)
        time.sleep(0.2)

        if cost:
            self.treasury -= cost
            self.unit_count += 1

        return True

    def select_all_military(self):
        """Tap the select-all-military button."""
        self.log.info("Selecting all military units")
        self.adb_tap(*UI_SELECT_ALL_MILITARY)
        time.sleep(0.2)

    def deselect(self):
        """Tap the deselect/cancel button."""
        self.adb_tap(*UI_DESELECT)
        time.sleep(0.1)

    def tap_minimap(self, map_x: int, map_y: int):
        """Tap a position on the minimap to move selected units there."""
        # Convert map coords (0-100) to minimap pixel coords
        px = MINIMAP_ORIGIN_X + int((map_x / 100) * MINIMAP_SIZE_PX)
        py = MINIMAP_ORIGIN_Y + int((map_y / 100) * MINIMAP_SIZE_PX)
        self.log.info("Tapping minimap at (%d, %d) -> pixel (%d, %d)", map_x, map_y, px, py)
        self.adb_tap(px, py)
        time.sleep(0.2)

    # ── Build & produce cycles ───────────────────────────────────────

    def execute_build_order(self):
        """Execute the current build queue from coordinator orders."""
        if not self.build_queue:
            return

        self.state = BotState.BUILDING
        self.tap_build_menu()
        time.sleep(0.5)

        built = []
        for structure in list(self.build_queue):
            if self.tap_build_card(structure):
                built.append(structure)
                time.sleep(0.5)
                # Reopen build menu for next structure
                self.tap_build_menu()
                time.sleep(0.3)
            else:
                break  # Can't afford, stop building

        # Close build menu
        self.deselect()

        for s in built:
            if s in self.build_queue:
                self.build_queue.remove(s)

        if built:
            self.log.info("Built: %s", ", ".join(built))

    def execute_produce_order(self):
        """Execute the current unit production queue."""
        if not self.produce_queue:
            return

        self.state = BotState.PRODUCING

        produced = []
        for unit in list(self.produce_queue):
            if self.tap_unit_card(unit):
                produced.append(unit)
                time.sleep(0.3)
            else:
                break  # Can't afford

        for u in produced:
            if u in self.produce_queue:
                self.produce_queue.remove(u)

        if produced:
            self.log.info("Produced: %s", ", ".join(produced))

    # ── Main bot loops ───────────────────────────────────────────────

    async def build_loop(self):
        """Periodically execute build and produce orders."""
        while self.running:
            try:
                now = time.time()
                if now - self.last_build_cycle >= BUILD_CYCLE_INTERVAL:
                    self.last_build_cycle = now

                    # Capture screen and read treasury
                    img = self.screencap()
                    if img is not None:
                        self.read_treasury(img)
                        self.unit_count = self.count_friendly_units(img)

                    # Execute build orders
                    if self.build_queue:
                        self.execute_build_order()

                    # Execute produce orders
                    if self.produce_queue:
                        self.execute_produce_order()

                    # If nothing to build/produce, mark as ready
                    if not self.build_queue and not self.produce_queue:
                        if self.state in (BotState.BUILDING, BotState.PRODUCING, BotState.IDLE):
                            self.state = BotState.READY

                    # Send status update
                    await self.send_status()

                await asyncio.sleep(1.0)
            except Exception as e:
                self.log.error("Build loop error: %s", e)
                await asyncio.sleep(2.0)

    async def scout_loop(self):
        """Periodically scan the minimap for enemy positions."""
        while self.running:
            try:
                now = time.time()
                if now - self.last_scout >= SCOUT_INTERVAL:
                    self.last_scout = now

                    img = self.screencap()
                    if img is not None:
                        enemies = self.read_minimap(img)
                        if enemies:
                            self.log.info("Spotted %d enemy positions", len(enemies))
                            await self.send_intel(enemies)

                await asyncio.sleep(1.0)
            except Exception as e:
                self.log.error("Scout loop error: %s", e)
                await asyncio.sleep(2.0)

    # ── WebSocket communication ──────────────────────────────────────

    async def send_json(self, data: dict):
        """Send JSON message to coordinator."""
        if self.ws:
            try:
                await self.ws.send(json.dumps(data))
            except Exception as e:
                self.log.error("Send failed: %s", e)
                self.connected = False

    async def send_status(self):
        """Send current status to coordinator."""
        await self.send_json({
            "type": "STATUS_UPDATE",
            "status": self.state.value,
            "treasury": self.treasury,
            "unit_count": self.unit_count,
            "farm_count": self.farm_count,
            "building_count": self.building_count,
        })

    async def send_intel(self, enemies: list[dict]):
        """Send enemy intel to coordinator."""
        await self.send_json({
            "type": "INTEL_REPORT",
            "enemies": enemies,
        })

    async def send_attack_complete(self, result: str = "done"):
        """Notify coordinator that attack is complete."""
        await self.send_json({
            "type": "ATTACK_COMPLETE",
            "result": result,
        })

    async def request_orders(self):
        """Ask coordinator for current orders."""
        await self.send_json({"type": "REQUEST_ORDERS"})

    # ── Message handlers ─────────────────────────────────────────────

    async def handle_message(self, raw: str):
        """Handle incoming message from coordinator."""
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            self.log.warning("Bad JSON from server: %s", raw[:100])
            return

        msg_type = msg.get("type", "")

        if msg_type == "WELCOME":
            self.log.info("Connected as %s — phase: %s",
                         msg.get("your_role"), msg.get("state", {}).get("game_phase"))
            orders = msg.get("orders", {})
            self._apply_orders(orders)

        elif msg_type == "PHASE_ORDERS":
            phase = msg.get("phase", "?")
            orders = msg.get("orders", {})
            self.log.info("New orders for %s phase: %s", phase, orders.get("priority", "?"))
            self._apply_orders(orders)

        elif msg_type == "EXECUTE_ATTACK":
            tx = msg.get("target_x", 50)
            ty = msg.get("target_y", 50)
            attack_num = msg.get("attack_number", 0)
            self.log.info("ATTACK #%d — target (%d, %d)", attack_num, tx, ty)
            await self._execute_attack(tx, ty)

        elif msg_type == "INTEL_UPDATE":
            # Just log it — we could use this for defensive positioning
            intel = msg.get("enemy_intel", [])
            self.log.debug("Intel update: %d tracked enemies", len(intel))

        elif msg_type == "BOT_JOINED":
            self.log.info("Bot joined: %s (total: %d/3)",
                         msg.get("role"), msg.get("total"))

        elif msg_type == "BOT_LEFT":
            self.log.info("Bot left: %s (total: %d/3)",
                         msg.get("role"), msg.get("total"))

        elif msg_type == "ERROR":
            self.log.error("Server error: %s", msg.get("message"))

    def _apply_orders(self, orders: dict):
        """Apply orders from coordinator to build/produce queues."""
        if not orders:
            return

        build_list = orders.get("build", [])
        produce_list = orders.get("produce", [])
        self.should_defend = orders.get("defend", False)

        # Only refill queues if they're empty (don't interrupt ongoing work)
        if not self.build_queue and build_list:
            self.build_queue = list(build_list)
            self.log.info("Build queue: %s", self.build_queue)

        if not self.produce_queue and produce_list:
            self.produce_queue = list(produce_list)
            self.log.info("Produce queue: %s", self.produce_queue)

        self.current_orders = orders

    async def _execute_attack(self, target_x: int, target_y: int):
        """Execute a coordinated attack on the target position."""
        self.state = BotState.ATTACKING

        # Select all military units
        self.select_all_military()
        time.sleep(0.5)

        # Tap the target on the minimap to send units there
        self.tap_minimap(target_x, target_y)
        time.sleep(0.5)

        # Send status update
        await self.send_status()

        # Wait for units to reach target (rough estimate)
        self.log.info("Units moving to target (%d, %d)...", target_x, target_y)
        await asyncio.sleep(15.0)

        # Attack complete
        self.state = BotState.IDLE
        await self.send_attack_complete("arrived")
        self.log.info("Attack movement complete")

        # Request new orders
        await self.request_orders()

    # ── Main connection loop ─────────────────────────────────────────

    async def connect_and_run(self):
        """Main loop: connect to coordinator and run bot logic."""
        while self.running:
            try:
                self.log.info("Connecting to %s...", self.server_uri)
                async with websockets.connect(self.server_uri) as ws:
                    self.ws = ws
                    self.connected = True
                    self.log.info("Connected! Sending handshake...")

                    # Send handshake
                    await ws.send(json.dumps({"role": self.role}))

                    # Start background loops
                    build_task = asyncio.create_task(self.build_loop())
                    scout_task = asyncio.create_task(self.scout_loop())

                    try:
                        async for raw in ws:
                            await self.handle_message(raw)
                    finally:
                        build_task.cancel()
                        scout_task.cancel()
                        try:
                            await build_task
                        except asyncio.CancelledError:
                            pass
                        try:
                            await scout_task
                        except asyncio.CancelledError:
                            pass

            except (websockets.exceptions.ConnectionClosed,
                    ConnectionRefusedError,
                    OSError) as e:
                self.log.warning("Connection lost: %s", e)
            except Exception as e:
                self.log.error("Unexpected error: %s", e)

            self.connected = False
            self.ws = None

            if self.running:
                self.log.info("Reconnecting in %.0fs...", WS_RECONNECT_DELAY)
                await asyncio.sleep(WS_RECONNECT_DELAY)

    async def run(self):
        """Entry point — verify ADB connection then start."""
        # Verify device is reachable
        self.log.info("Verifying ADB connection to %s...", self.device)
        result = self._run_adb("shell", "echo", "ok", timeout=5)
        if b"ok" not in result.stdout:
            self.log.error("Cannot reach device %s. Is MuMu running?", self.device)
            self.log.error("Try: adb connect %s", self.device)
            sys.exit(1)

        self.log.info("Device %s is reachable", self.device)

        # Test screencap
        img = self.screencap()
        if img is not None:
            self.log.info("Screencap OK: %dx%d", img.shape[1], img.shape[0])
        else:
            self.log.warning("Screencap failed — will retry during operation")

        # Connect and run
        await self.connect_and_run()


def main():
    parser = argparse.ArgumentParser(
        description="Mini Empires bot client for MuMu Player",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python worker_bot_mumu.py --role eco
  python worker_bot_mumu.py --role aggro --server ws://192.168.1.100:8765/ws
  python worker_bot_mumu.py --role siege --device emulator-5558
        """,
    )
    parser.add_argument(
        "--role", required=True, choices=VALID_ROLES,
        help="Bot role: eco (economy), aggro (rush/army), siege (heavy vehicles)",
    )
    parser.add_argument(
        "--server", default="ws://localhost:8765/ws",
        help="Coordinator WebSocket URI (default: ws://localhost:8765/ws)",
    )
    parser.add_argument(
        "--device", default=None,
        help="ADB device address (default: from config based on role)",
    )
    args = parser.parse_args()

    device = args.device or MUMU_ADB_DEVICES.get(args.role)
    if not device:
        print(f"ERROR: No device configured for role '{args.role}'")
        sys.exit(1)

    bot = MuMuBot(role=args.role, device=device, server_uri=args.server)

    try:
        asyncio.run(bot.run())
    except KeyboardInterrupt:
        bot.running = False
        print(f"\n[{args.role.upper()}] Bot stopped.")


if __name__ == "__main__":
    main()
