# Mini Empires Bot — MuMu Player Setup Guide

A step-by-step guide to running the 3-bot Mini Empires coordination system on MuMu Player 12.

---

## Prerequisites

- **Windows 10/11** with virtualization enabled (Intel VT-x or AMD-V in BIOS)
- **3 separate Roblox accounts** (one per bot instance)
- **Python 3.10+** installed and on your PATH
- At least **8 GB RAM** free (each emulator instance uses ~2 GB)

---

## Part 1 — Install MuMu Player

1. Download **MuMu Player 12** from [mumuplayer.com](https://www.mumuplayer.com/).
2. Run the installer **as Administrator**.
3. Install to a simple path with no spaces, like `C:\MuMu`.
4. If it won't start, you likely need to disable Hyper-V:
   - Open an **Admin Command Prompt** and run:
     ```
     bcdedit /set hypervisorlaunchtype off
     ```
   - Reboot your PC.

---

## Part 2 — Create 3 Emulator Instances

1. Open MuMu Player and click the **Multi-Instance Manager** (icon in the top-right toolbar, or find it in Start Menu → MuMu).
2. Click **Create Instance** twice so you have **3 instances total** (the original + 2 clones).
3. Name them something clear: `Eco`, `Aggro`, `Siege`.

### Configure each instance

Right-click each instance → **Settings**, then set:

| Setting | Value |
|---|---|
| Resolution | **1280 × 720** (tablet mode) |
| CPU cores | **2** (minimum) |
| RAM | **2 GB** (minimum) |
| Rendering | DirectX or OpenGL (whichever is stable) |
| Root permission | **On** (optional, helps with ADB) |

> **Important:** All 3 instances must use the same 1280×720 resolution. The bot's screen coordinates depend on it.

---

## Part 3 — Install Roblox on Each Instance

1. Launch all 3 instances from the Multi-Instance Manager.
2. On **each** instance:
   - Open the Play Store and sign into a Google account.
   - Search for **Roblox** and install it.
   - Open Roblox and log into a **different Roblox account** on each instance.
3. Leave all 3 instances running.

---

## Part 4 — Install ADB (Android Debug Bridge)

ADB is how the bot sends taps and captures screenshots from each emulator.

1. Download **Android SDK Platform Tools** from Google:
   [https://developer.android.com/tools/releases/platform-tools](https://developer.android.com/tools/releases/platform-tools)
2. Extract the zip to a folder like `C:\platform-tools`.
3. Add that folder to your system PATH:
   - Search "Environment Variables" in Start Menu.
   - Edit `Path` under System Variables → Add `C:\platform-tools`.
4. Open a **new** Command Prompt and verify:
   ```
   adb version
   ```
   You should see something like `Android Debug Bridge version 1.0.41`.

---

## Part 5 — Connect ADB to All 3 Instances

Each MuMu instance listens on a different port. The defaults are:

| Instance | Role | ADB Address |
|---|---|---|
| Instance 1 | Eco | `127.0.0.1:7555` |
| Instance 2 | Aggro | `127.0.0.1:7557` |
| Instance 3 | Siege | `127.0.0.1:7559` |

Connect to all three:

```
adb connect 127.0.0.1:7555
adb connect 127.0.0.1:7557
adb connect 127.0.0.1:7559
```

Then verify they all show up:

```
adb devices
```

You should see output like:

```
List of devices attached
127.0.0.1:7555    device
127.0.0.1:7557    device
127.0.0.1:7559    device
```

> **If a port doesn't connect:** Check the Multi-Instance Manager — each instance shows its ADB port. If the ports are different from the defaults, update `MUMU_ADB_DEVICES` in `config_mumu.py` to match.

---

## Part 6 — Install Python Dependencies

From the project folder, run:

```
pip install -r requirements_mumu.txt
```

This installs OpenCV, NumPy, FastAPI, uvicorn, and websockets.

---

## Part 7 — Party Up and Start a Match

1. On all 3 Roblox instances, open **Mini Empires** (search "Mini Empires" by VIREAL, or use Place ID `11755449133`).
2. **Friend all 3 accounts** with each other (if not already).
3. From one account, **create a party** and invite the other two.
4. Once all 3 are in the party, **queue for Casual** (6-player match).
5. Wait until all 3 are loaded into the game and you can see the map.

---

## Part 8 — Calibrate Screen Regions

With the game running on all instances, test that the bot can "see" the right parts of the screen:

```
python calibrate_mumu.py --role eco
```

This saves `calibration_mumu_check.png`. Open it and verify:

- 🟩 **Green box** covers the minimap (bottom-left)
- 🟨 **Yellow box** covers the gold/treasury counter (top-center)
- 🟪 **Magenta crosshair** sits on the build menu button (bottom-right)
- 🔴 **Red crosshair** sits on the select-all-military button

**If anything is off**, edit the coordinates in `config_mumu.py`:
- `MINIMAP_BBOX` — minimap bounding box
- `RESOURCE_HUD_BBOX` — treasury counter bounding box
- `UI_BUILD_MENU_BTN` — build menu button position
- `UI_SELECT_ALL_MILITARY` — select-all-military button position

Repeat for the other roles if needed:

```
python calibrate_mumu.py --role aggro
python calibrate_mumu.py --role siege
```

---

## Part 9 — Start the Coordinator

The coordinator is the central server that all 3 bots talk to.

```
python coordinator.py
```

It starts on `http://localhost:8765`. Leave this terminal open.

---

## Part 10 — Start the Bots

Open **3 separate terminals** and start one bot in each:

**Terminal 1 — Eco bot:**
```
python worker_bot_mumu.py --role eco --server ws://localhost:8765/ws
```

**Terminal 2 — Aggro bot:**
```
python worker_bot_mumu.py --role aggro --server ws://localhost:8765/ws
```

**Terminal 3 — Siege bot:**
```
python worker_bot_mumu.py --role siege --server ws://localhost:8765/ws
```

---

## Part 11 — Monitor and Control

### Live status dashboard

Open in your browser:

```
http://localhost:8765/status
```

This shows all bot states, treasury levels, enemy intel, game phase, and attack status as JSON.

### Manual controls

| URL | What it does |
|---|---|
| `http://localhost:8765/status` | View full game state |
| `http://localhost:8765/reset` | Reset the attack cycle |
| `http://localhost:8765/phase/early` | Force early-game orders |
| `http://localhost:8765/phase/mid` | Force mid-game orders |
| `http://localhost:8765/phase/late` | Force late-game orders |

### Stop a bot

Press **Ctrl+C** in that bot's terminal. The coordinator will detect the disconnect and continue with the remaining bots.

### Stop everything

1. Ctrl+C each bot terminal.
2. Ctrl+C the coordinator terminal.
3. Close MuMu instances (or leave them running for next time).

---

## Troubleshooting

| Problem | Fix |
|---|---|
| MuMu won't start | Disable Hyper-V: `bcdedit /set hypervisorlaunchtype off` then reboot |
| `adb connect` fails | Make sure MuMu instances are running. Check the ADB port in Multi-Instance Manager. |
| `adb devices` shows "offline" | Run `adb kill-server` then `adb start-server`, then reconnect. |
| Calibration boxes are wrong | Edit the coordinates in `config_mumu.py` and re-run calibration. |
| Bot can't read treasury | The OCR region is off. Re-calibrate the `RESOURCE_HUD_BBOX`. |
| Coordinator won't start | Make sure port 8765 isn't in use: `netstat -ano | findstr 8765` |
| Bots won't connect | Check `WS_URI` in `config_mumu.py` matches the coordinator address. For local use, `ws://localhost:8765/ws` works. |
