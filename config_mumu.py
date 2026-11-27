"""
MuMu Player configuration for Mini Empires bot coordination system.

Game: Mini Empires by VIREAL on Roblox (Place ID: 11755449133)
Platform: Android via MuMu Player emulator
Input: ADB (Android Debug Bridge)
Screen capture: ADB screencap or mss window capture

Each bot runs in its own MuMu instance with a separate Roblox account.
"""

# ── Network ──────────────────────────────────────────────────────────
COORDINATOR_HOST = "0.0.0.0"
COORDINATOR_PORT = 8765
WS_URI = "ws://192.168.1.100:8765/ws"  # Change to your host IP

# ── MuMu ADB ports ──────────────────────────────────────────────────
# Each MuMu instance gets a different ADB port.
# Default first instance is 7555, additional instances increment by 2.
# Map role -> ADB device address
MUMU_ADB_DEVICES = {
    "eco":   "127.0.0.1:7555",
    "aggro": "127.0.0.1:7557",
    "siege": "127.0.0.1:7559",
}

# ── Emulator resolution ─────────────────────────────────────────────
# Set MuMu to tablet mode 1920x1080 or 1280x720 for best results.
EMU_WIDTH = 1280
EMU_HEIGHT = 720

# ── Screen regions for capture (emulator coordinates) ────────────────
# These are INSIDE the emulator's Android screen, not Windows coords.
# Mini Empires mobile: minimap is bottom-left, treasury is top-center.
# Calibrate with calibrate_mumu.py.
MINIMAP_BBOX = {"left": 10, "top": 480, "width": 220, "height": 220}
RESOURCE_HUD_BBOX = {"left": 540, "top": 5, "width": 200, "height": 40}

MINIMAP_ORIGIN_X = 10
MINIMAP_ORIGIN_Y = 480
MINIMAP_SIZE_PX = 220

# ── Color masks (HSV) for minimap detection ──────────────────────────
FRIENDLY_HSV_LOW = (90, 80, 80)
FRIENDLY_HSV_HIGH = (130, 255, 255)
ENEMY_HSV_LOW = (0, 100, 100)
ENEMY_HSV_HIGH = (10, 255, 255)
ENEMY_HSV_LOW_2 = (170, 100, 100)
ENEMY_HSV_HIGH_2 = (180, 255, 255)
ENEMY_ORANGE_HSV_LOW = (10, 100, 100)
ENEMY_ORANGE_HSV_HIGH = (25, 255, 255)

# ── Mobile UI button positions (emulator coords) ────────────────────
# These are approximate tap targets for the mobile Roblox UI.
# Run calibrate_mumu.py and adjust per your emulator resolution.

# Build menu button (usually bottom-right area on mobile)
UI_BUILD_MENU_BTN = (1200, 650)

# Build menu structure buttons (positions inside the opened build menu)
# These appear as cards in a horizontal scroll. Order may vary.
UI_BUILD_CARDS = {
    "farm":             (400, 500),
    "oil_pump":         (550, 500),
    "gold_mine":        (700, 500),
    "house":            (400, 500),   # May need to scroll
    "training_camp":    (550, 500),
    "vehicle_factory":  (700, 500),
    "wall":             (400, 600),
    "turret":           (550, 600),
    "hospital":         (700, 600),
    "harbor":           (850, 600),
}

# Unit production buttons (when a production building is tapped/selected)
# These appear as cards at the bottom of the screen.
UI_UNIT_CARDS = {
    # Training Camp units
    "builder":      (300, 650),
    "scout":        (420, 650),
    "gunner":       (540, 650),
    "sniper":       (660, 650),
    "rocketeer":    (780, 650),
    "shotgunner":   (900, 650),
    # Vehicle Factory units
    "humvee":       (300, 650),
    "light_tank":   (420, 650),
    "heavy_tank":   (540, 650),
    "missile_truck":(660, 650),
}

# Select-all-military button (mobile equivalent of M key)
# On mobile this is typically a button in the bottom HUD
UI_SELECT_ALL_MILITARY = (1230, 400)

# Deselect / cancel button
UI_DESELECT = (1250, 100)

# Center of screen (for tapping Core at start)
UI_SCREEN_CENTER = (EMU_WIDTH // 2, EMU_HEIGHT // 2)

# ── Timing (seconds) ────────────────────────────────────────────────
TAP_DELAY = 0.15          # Delay after each ADB tap
SWIPE_DURATION_MS = 300   # Milliseconds for ADB swipe actions
BUILD_CYCLE_INTERVAL = 10.0
SCOUT_INTERVAL = 5.0
WS_RECONNECT_DELAY = 3.0
SCREENCAP_INTERVAL = 0.5  # Min seconds between screencaps (ADB is slow)

# ── Game economy (same as Windows version) ───────────────────────────
COSTS = {
    "farm": 800,
    "oil_pump": 2800,
    "house": 4000,
    "training_camp": 2500,
    "vehicle_factory": 7600,
    "wall": 900,
    "turret": 3500,
    "builder": 200,
    "scout": 350,
    "gunner": 700,
    "rocketeer": 2500,
    "humvee": 2800,
    "light_tank": 4500,
    "heavy_tank": 7000,
    "missile_truck": 8000,
}

VALID_ROLES = ("eco", "aggro", "siege")
PHASE_EARLY_MAX = 5000
PHASE_MID_MAX = 20000
