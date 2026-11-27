"""
Shared configuration for Mini Empires RTS bot coordination system.

Game: Mini Empires by VIREAL on Roblox (Place ID: 11755449133)
Resolution: 1920x1080 fullscreen per VM
Each bot runs in its own Windows VM with one Roblox instance.
"""

# ── Network ──────────────────────────────────────────────────────────
COORDINATOR_HOST = "0.0.0.0"
COORDINATOR_PORT = 8765
WS_URI = "ws://192.168.1.100:8765/ws"  # Change to your host machine's LAN IP

# ── Resolution ───────────────────────────────────────────────────────
SCREEN_WIDTH = 1920
SCREEN_HEIGHT = 1080

# ── Screen regions (left, top, width, height) for mss capture ────────
# These are estimates for 1920x1080. Run calibrate.py to fine-tune.
# Minimap: bottom-left corner of the screen (added in v0.9.0)
MINIMAP_BBOX = {"left": 15, "top": 795, "width": 270, "height": 270}
# Gold/treasury counter: top-center area of the HUD
RESOURCE_HUD_BBOX = {"left": 860, "top": 10, "width": 200, "height": 45}

# ── Minimap coordinate mapping ───────────────────────────────────────
MINIMAP_ORIGIN_X = 15
MINIMAP_ORIGIN_Y = 795
MINIMAP_SIZE_PX = 270

# ── Color masks (HSV ranges) for minimap blip detection ──────────────
# Player colors in Mini Empires vary by spawn. These cover common ones.
# Friendly: your team color (typically blue/cyan in team modes)
FRIENDLY_HSV_LOW = (90, 80, 80)
FRIENDLY_HSV_HIGH = (130, 255, 255)
# Enemy: red-ish blips
ENEMY_HSV_LOW = (0, 100, 100)
ENEMY_HSV_HIGH = (10, 255, 255)
ENEMY_HSV_LOW_2 = (170, 100, 100)
ENEMY_HSV_HIGH_2 = (180, 255, 255)
# Enemy: orange/yellow (some player slots)
ENEMY_ORANGE_HSV_LOW = (10, 100, 100)
ENEMY_ORANGE_HSV_HIGH = (25, 255, 255)

# ── Game keybinds (from v0.5.2 + v0.9.0 changelogs) ─────────────────
KEY_SELECT_MILITARY = "m"
KEY_BUILD_MENU = "b"
KEY_DESELECT = "z"
KEY_STOP_UNITS = "x"
KEY_RALLY_POINT = "y"
KEY_RESET_CAMERA = "space"
KEY_ROTATE_LEFT = "q"
KEY_ROTATE_RIGHT = "e"
KEY_PICKUP_DROPOFF = "f"
# 1-9 to produce units when a production building is selected

# ── Timing (seconds) ────────────────────────────────────────────────
KEY_DELAY = 0.05           # 50ms between simulated keystrokes
ACTION_DELAY = 0.15        # Delay after menu interactions (build menu, etc.)
BUILD_CYCLE_INTERVAL = 8.0 # Seconds between build-order loop ticks
SCOUT_INTERVAL = 4.0       # Seconds between minimap scans
WS_RECONNECT_DELAY = 3.0   # Seconds before WebSocket reconnect attempt
CLICK_DELAY = 0.1          # Delay after mouse clicks

# ── Game economy reference ───────────────────────────────────────────
# (from the Mini Empires wiki, current as of v0.11.0)
COSTS = {
    # Income structures
    "farm": 800,            # 700 gold/min, placed on farm tiles
    "oil_pump": 2800,       # 2300 gold/min, placed on farm tiles (upgrade)
    "gold_mine": None,      # Placed on gold mine tiles
    "oil_rig": None,        # Placed on water oil tiles
    # Support
    "house": 4000,          # +5 unit cap, limit 6
    # Production
    "training_camp": 2500,  # Infantry production, limit 5
    "vehicle_factory": 7600,# Vehicle production, limit 4
    "hospital": None,       # Heals units, produces Medics
    "harbor": None,         # Naval production
    # Defense
    "wall": 900,            # 1400 HP, limit 100
    "gate": None,           # Passable wall
    "turret": 3500,         # 1200 HP, fires at enemies, limit 16
    "air_defense": None,    # Anti-air (v0.11.0)
    # Units
    "builder": 200,         # 100 HP, builds structures
    "scout": 350,           # 200 HP, unarmed vision (ranked/ambush only)
    "gunner": 700,          # 300 HP, 160 dmg, anti-structure/vehicle
    "rocketeer": 2500,      # 200 HP, 490 dmg AoE, anti-structure
    "sniper": None,         # 200 HP, 300 dmg, long range
    "shotgunner": None,     # Short range AoE
    "humvee": 2800,         # 800 HP, 100 dmg, carries 4 infantry
    "light_tank": 4500,     # 1000 HP, 200 dmg
    "heavy_tank": 7000,     # 2000 HP, 350 dmg AoE, strongest land unit
    "missile_truck": 8000,  # 900 HP, 800 dmg, longest range
}

# ── Roles ────────────────────────────────────────────────────────────
VALID_ROLES = ("eco", "aggro", "siege")

# ── Game phases (treasury thresholds) ────────────────────────────────
PHASE_EARLY_MAX = 5000     # Below this = early game
PHASE_MID_MAX = 20000      # Below this = mid game, above = late game
