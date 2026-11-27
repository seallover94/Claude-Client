#!/usr/bin/env python3
"""
coordinator.py — Central command server for Mini Empires bot team.

Runs on the host machine. Accepts WebSocket connections from 3 bot
instances (eco, aggro, siege), maintains shared game state, and
orchestrates synchronized attacks.

The 3 bots party up in Mini Empires (max party size = 3 as of v0.11.0)
and play on the same team in Casual 6-player matches.

Start with:
    uvicorn coordinator:app --host 0.0.0.0 --port 8765
    OR
    python coordinator.py
"""

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from enum import Enum
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from config import (
    COORDINATOR_HOST,
    COORDINATOR_PORT,
    PHASE_EARLY_MAX,
    PHASE_MID_MAX,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [COORD] %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("coordinator")


class BotStatus(str, Enum):
    IDLE = "idle"
    BUILDING = "building"
    PRODUCING = "producing"
    SCOUTING = "scouting"
    MOVING = "moving"
    READY = "ready"
    ATTACKING = "attacking"
    DEFENDING = "defending"
    DEAD = "dead"


class GamePhase(str, Enum):
    EARLY = "early"
    MID = "mid"
    LATE = "late"


class GameState:
    def __init__(self):
        self.bots: dict[str, dict] = {}
        self.enemy_intel: list[dict] = []
        self.attack_dispatched: bool = False
        self.game_phase: GamePhase = GamePhase.EARLY
        self.attack_count: int = 0
        self.lock = asyncio.Lock()

    def register_bot(self, role: str, ws: WebSocket):
        self.bots[role] = {
            "ws": ws,
            "status": BotStatus.IDLE,
            "treasury": 0,
            "unit_count": 0,
            "farm_count": 0,
            "building_count": 0,
            "connected_at": time.time(),
        }
        log.info("Bot registered: %s (total: %d/3)", role, len(self.bots))

    def remove_bot(self, role: str):
        self.bots.pop(role, None)
        log.info("Bot removed: %s (total: %d/3)", role, len(self.bots))

    def update_bot(self, role: str, data: dict):
        if role not in self.bots:
            return
        bot = self.bots[role]
        for key in ("status", "treasury", "unit_count", "farm_count", "building_count"):
            if key in data:
                if key == "status":
                    bot[key] = BotStatus(data[key])
                else:
                    bot[key] = data[key]

    def update_game_phase(self):
        """Determine game phase from average treasury across bots."""
        if not self.bots:
            return
        avg_treasury = sum(b["treasury"] for b in self.bots.values()) / len(self.bots)
        old_phase = self.game_phase
        if avg_treasury < PHASE_EARLY_MAX:
            self.game_phase = GamePhase.EARLY
        elif avg_treasury < PHASE_MID_MAX:
            self.game_phase = GamePhase.MID
        else:
            self.game_phase = GamePhase.LATE
        if self.game_phase != old_phase:
            log.info("PHASE CHANGE: %s -> %s (avg treasury: %d)",
                     old_phase.value, self.game_phase.value, avg_treasury)

    def add_enemy_intel(self, entries: list[dict]):
        for entry in entries:
            ex, ey = entry.get("x", 0), entry.get("y", 0)
            duplicate = False
            for existing in self.enemy_intel:
                if abs(existing["x"] - ex) < 20 and abs(existing["y"] - ey) < 20:
                    existing["timestamp"] = time.time()
                    existing["type"] = entry.get("type", existing.get("type", "unknown"))
                    duplicate = True
                    break
            if not duplicate:
                entry["timestamp"] = time.time()
                self.enemy_intel.append(entry)
        cutoff = time.time() - 90
        self.enemy_intel = [e for e in self.enemy_intel if e["timestamp"] > cutoff]

    def all_ready(self) -> bool:
        if len(self.bots) < 3:
            return False
        return all(b["status"] == BotStatus.READY for b in self.bots.values())

    def best_attack_target(self) -> Optional[dict]:
        if not self.enemy_intel:
            return None
        cores = [e for e in self.enemy_intel if e.get("type") == "core"]
        if cores:
            return max(cores, key=lambda e: e["timestamp"])
        return max(self.enemy_intel, key=lambda e: e["timestamp"])

    def get_role_orders(self, phase: GamePhase) -> dict[str, dict]:
        """Generate phase-specific orders for each role."""
        if phase == GamePhase.EARLY:
            return {
                "eco": {"priority": "farms", "build": ["farm", "farm", "farm"],
                         "produce": ["builder", "builder"], "defend": False},
                "aggro": {"priority": "rush", "build": ["farm", "training_camp"],
                           "produce": ["gunner", "gunner", "gunner"], "defend": False},
                "siege": {"priority": "economy", "build": ["farm", "farm"],
                           "produce": ["builder"], "defend": True},
            }
        elif phase == GamePhase.MID:
            return {
                "eco": {"priority": "upgrade", "build": ["oil_pump", "house", "house"],
                         "produce": ["builder"], "defend": True},
                "aggro": {"priority": "army", "build": ["training_camp", "vehicle_factory"],
                           "produce": ["gunner", "rocketeer", "humvee"], "defend": False},
                "siege": {"priority": "vehicles", "build": ["vehicle_factory", "house"],
                           "produce": ["heavy_tank", "missile_truck"], "defend": True},
            }
        else:
            return {
                "eco": {"priority": "sustain", "build": ["oil_pump", "turret"],
                         "produce": ["gunner", "rocketeer"], "defend": True},
                "aggro": {"priority": "assault", "build": [],
                           "produce": ["humvee", "gunner", "rocketeer"], "defend": False},
                "siege": {"priority": "destroy", "build": [],
                           "produce": ["heavy_tank", "heavy_tank", "missile_truck"], "defend": False},
            }

    def snapshot(self) -> dict:
        return {
            "bots": {
                role: {
                    "status": b["status"].value,
                    "treasury": b["treasury"],
                    "unit_count": b["unit_count"],
                    "farm_count": b["farm_count"],
                }
                for role, b in self.bots.items()
            },
            "enemy_intel": self.enemy_intel,
            "game_phase": self.game_phase.value,
            "attack_dispatched": self.attack_dispatched,
            "attack_count": self.attack_count,
        }


state = GameState()
connections: dict[str, WebSocket] = {}


async def broadcast(message: dict, exclude: Optional[str] = None):
    payload = json.dumps(message)
    disconnected = []
    for role, ws in connections.items():
        if role == exclude:
            continue
        try:
            await ws.send_text(payload)
        except Exception:
            disconnected.append(role)
    for role in disconnected:
        connections.pop(role, None)
        state.remove_bot(role)


async def send_to(role: str, message: dict):
    ws = connections.get(role)
    if ws:
        try:
            await ws.send_text(json.dumps(message))
        except Exception:
            connections.pop(role, None)
            state.remove_bot(role)


async def broadcast_phase_orders():
    """Send role-specific orders based on current game phase."""
    orders = state.get_role_orders(state.game_phase)
    for role, order in orders.items():
        await send_to(role, {
            "type": "PHASE_ORDERS",
            "phase": state.game_phase.value,
            "orders": order,
        })
    log.info("Broadcast phase orders for %s phase", state.game_phase.value)


async def handle_status_update(role: str, data: dict):
    old_phase = state.game_phase
    async with state.lock:
        state.update_bot(role, data)
        state.update_game_phase()

    if state.game_phase != old_phase:
        await broadcast_phase_orders()

    log.info("Status [%s]: %s (treasury: %s)",
             role, data.get("status", "?"), data.get("treasury", "?"))

    if state.all_ready() and not state.attack_dispatched:
        target = state.best_attack_target()
        if target:
            log.info("ALL BOTS READY — EXECUTE_ATTACK at (%s, %s)",
                     target["x"], target["y"])
            async with state.lock:
                state.attack_dispatched = True
                state.attack_count += 1
            await broadcast({
                "type": "EXECUTE_ATTACK",
                "target_x": target["x"],
                "target_y": target["y"],
                "attack_number": state.attack_count,
                "timestamp": time.time(),
            })


async def handle_intel_report(role: str, data: dict):
    enemies = data.get("enemies", [])
    if not enemies:
        return
    async with state.lock:
        state.add_enemy_intel(enemies)
    log.info("Intel from [%s]: %d positions (total tracked: %d)",
             role, len(enemies), len(state.enemy_intel))
    await broadcast({
        "type": "INTEL_UPDATE",
        "enemy_intel": state.enemy_intel,
        "source": role,
    })


async def handle_attack_complete(role: str, data: dict):
    log.info("Attack complete [%s]: %s", role, data.get("result", "?"))
    async with state.lock:
        state.update_bot(role, {"status": "idle"})
        if all(b["status"] != BotStatus.ATTACKING for b in state.bots.values()):
            state.attack_dispatched = False
            log.info("All attacks concluded — cycle reset.")
    await broadcast_phase_orders()


async def handle_request_orders(role: str, data: dict):
    """Bot is asking for its current orders."""
    orders = state.get_role_orders(state.game_phase)
    if role in orders:
        await send_to(role, {
            "type": "PHASE_ORDERS",
            "phase": state.game_phase.value,
            "orders": orders[role],
        })


MESSAGE_HANDLERS = {
    "STATUS_UPDATE": handle_status_update,
    "INTEL_REPORT": handle_intel_report,
    "ATTACK_COMPLETE": handle_attack_complete,
    "REQUEST_ORDERS": handle_request_orders,
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("Mini Empires Coordinator starting on %s:%d",
             COORDINATOR_HOST, COORDINATOR_PORT)
    yield
    log.info("Coordinator shutting down.")


app = FastAPI(title="Mini Empires Coordinator", lifespan=lifespan)


@app.get("/status")
async def get_status():
    return state.snapshot()


@app.get("/reset")
async def reset_attack_cycle():
    async with state.lock:
        state.attack_dispatched = False
    log.info("Attack cycle manually reset via /reset")
    return {"ok": True}


@app.get("/phase/{phase_name}")
async def force_phase(phase_name: str):
    """Manually override game phase for testing."""
    try:
        new_phase = GamePhase(phase_name)
    except ValueError:
        return {"error": f"Invalid phase: {phase_name}. Use early/mid/late."}
    async with state.lock:
        state.game_phase = new_phase
    await broadcast_phase_orders()
    return {"ok": True, "phase": new_phase.value}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    role: Optional[str] = None

    try:
        raw = await asyncio.wait_for(ws.receive_text(), timeout=10)
        handshake = json.loads(raw)
        role = handshake.get("role", "").lower()

        if role not in ("eco", "aggro", "siege"):
            await ws.send_text(json.dumps({
                "type": "ERROR",
                "message": f"Invalid role: {role!r}. Must be eco/aggro/siege.",
            }))
            await ws.close()
            return

        if role in connections:
            await ws.send_text(json.dumps({
                "type": "ERROR",
                "message": f"Role {role!r} is already connected.",
            }))
            await ws.close()
            return

        connections[role] = ws
        state.register_bot(role, ws)

        # Send welcome + initial orders
        orders = state.get_role_orders(state.game_phase)
        await ws.send_text(json.dumps({
            "type": "WELCOME",
            "your_role": role,
            "state": state.snapshot(),
            "orders": orders.get(role, {}),
        }))

        await broadcast(
            {"type": "BOT_JOINED", "role": role, "total": len(connections)},
            exclude=role,
        )

        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                log.warning("Bad JSON from [%s]: %s", role, raw[:100])
                continue

            msg_type = msg.get("type", "")
            handler = MESSAGE_HANDLERS.get(msg_type)
            if handler:
                await handler(role, msg)
            else:
                log.warning("Unknown message type from [%s]: %s", role, msg_type)

    except WebSocketDisconnect:
        log.info("Bot [%s] disconnected.", role)
    except asyncio.TimeoutError:
        log.warning("Handshake timeout.")
    except Exception as exc:
        log.exception("Error for bot [%s]: %s", role, exc)
    finally:
        if role:
            connections.pop(role, None)
            state.remove_bot(role)
            await broadcast(
                {"type": "BOT_LEFT", "role": role, "total": len(connections)}
            )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "coordinator:app",
        host=COORDINATOR_HOST,
        port=COORDINATOR_PORT,
        log_level="info",
    )
