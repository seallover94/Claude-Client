#!/usr/bin/env python3
"""
coordinator_ai.py — AI-powered coordinator for Mini Empires bot team.

Drop-in replacement for coordinator.py. Uses ai_brain.py for:
- Adaptive strategy selection (learns from wins/losses)
- Real-time threat assessment and counter-strategies
- Optional Claude API for high-level strategic advice

Start with:
    python coordinator_ai.py
"""

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from enum import Enum
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from ai_brain import AIBrain, GameAnalysis, LLMAdvisor, Strategy, ThreatLevel
from config import (
    COORDINATOR_HOST,
    COORDINATOR_PORT,
    PHASE_EARLY_MAX,
    PHASE_MID_MAX,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [COORD-AI] %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("coordinator_ai")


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


class AIGameState:
    """Game state with AI brain integration."""

    def __init__(self):
        self.bots: dict[str, dict] = {}
        self.enemy_intel: list[dict] = []
        self.attack_dispatched: bool = False
        self.game_phase: GamePhase = GamePhase.EARLY
        self.attack_count: int = 0
        self.lock = asyncio.Lock()

        # AI components
        self.brain = AIBrain(data_dir="ai_data")
        self.llm = LLMAdvisor()
        self.last_analysis: Optional[GameAnalysis] = None
        self.last_threat_level: ThreatLevel = ThreatLevel.NONE
        self.game_started = False

        # Start a new game
        self.brain.new_game()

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

        if len(self.bots) >= 3 and not self.game_started:
            self.game_started = True
            log.info("All 3 bots connected — GAME ON!")
            log.info("Strategy: %s", self.brain.current_strategy.value)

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

    def run_analysis(self) -> GameAnalysis:
        """Run AI analysis on current game state."""
        bot_states = {
            role: {
                "treasury": b["treasury"],
                "unit_count": b["unit_count"],
                "farm_count": b["farm_count"],
                "building_count": b["building_count"],
            }
            for role, b in self.bots.items()
        }

        analysis = self.brain.analyze(bot_states, self.enemy_intel, self.game_phase.value)
        self.last_analysis = analysis
        return analysis

    def get_ai_orders(self) -> dict[str, dict]:
        """Get AI-driven orders for each role."""
        return self.brain.get_role_orders(self.brain.current_strategy, self.game_phase.value)

    def snapshot(self) -> dict:
        ai_stats = self.brain.get_stats()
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
            "ai": ai_stats,
        }


state = AIGameState()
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
    """Send AI-driven orders to each bot."""
    # Run analysis
    analysis = state.run_analysis()

    # Check for threat-based overrides
    if analysis.threat_level in (ThreatLevel.HIGH, ThreatLevel.CRITICAL):
        if state.last_threat_level not in (ThreatLevel.HIGH, ThreatLevel.CRITICAL):
            log.warning("Threat escalation! Adapting orders...")
            orders = state.brain.adapt_to_threat(analysis)
        else:
            orders = state.get_ai_orders()
    else:
        # Check if we should counter the enemy's strategy
        enemy_behavior = state.brain.detect_enemy_behavior(analysis)
        if enemy_behavior != "unknown":
            state.brain.counter_strategy(enemy_behavior)

        orders = state.get_ai_orders()

    state.last_threat_level = analysis.threat_level

    for role, order in orders.items():
        await send_to(role, {
            "type": "PHASE_ORDERS",
            "phase": state.game_phase.value,
            "orders": order,
            "ai_strategy": state.brain.current_strategy.value,
            "threat_level": analysis.threat_level.value,
        })

    log.info("AI orders sent — Strategy: %s | Phase: %s | Threat: %s",
             state.brain.current_strategy.value,
             state.game_phase.value,
             analysis.threat_level.value)

    # Optional LLM advice at key moments
    if analysis.threat_level in (ThreatLevel.HIGH, ThreatLevel.CRITICAL):
        advice = await state.llm.get_advice(analysis, state.brain.current_strategy)
        if advice:
            log.info("Claude advises: %s", advice)


async def handle_status_update(role: str, data: dict):
    old_phase = state.game_phase
    async with state.lock:
        state.update_bot(role, data)
        state.update_game_phase()

    if state.game_phase != old_phase:
        await broadcast_phase_orders()

    log.info("Status [%s]: %s (treasury: %s, units: %s)",
             role, data.get("status", "?"), data.get("treasury", "?"),
             data.get("unit_count", "?"))

    # AI decides whether to attack
    if state.all_ready() and not state.attack_dispatched:
        analysis = state.run_analysis()

        if analysis.should_attack and analysis.best_target:
            target = analysis.best_target
            log.info("AI DECISION: ATTACK at (%s, %s) — Strategy: %s",
                     target["x"], target["y"], state.brain.current_strategy.value)
            async with state.lock:
                state.attack_dispatched = True
                state.attack_count += 1
            state.brain.attack_history.append({
                "time": time.time() - state.brain.game_start_time,
                "target": target,
                "attack_number": state.attack_count,
            })
            await broadcast({
                "type": "EXECUTE_ATTACK",
                "target_x": target["x"],
                "target_y": target["y"],
                "attack_number": state.attack_count,
                "timestamp": time.time(),
                "ai_strategy": state.brain.current_strategy.value,
            })
        elif not analysis.should_attack:
            log.info("AI says: Not ready to attack yet (units: %d, strategy: %s)",
                     analysis.total_units, state.brain.current_strategy.value)


async def handle_intel_report(role: str, data: dict):
    enemies = data.get("enemies", [])
    if not enemies:
        return
    async with state.lock:
        state.add_enemy_intel(enemies)
    log.info("Intel from [%s]: %d positions (total tracked: %d)",
             role, len(enemies), len(state.enemy_intel))

    # Re-analyze with new intel
    analysis = state.run_analysis()

    # Check for sudden threats
    if (analysis.threat_level in (ThreatLevel.HIGH, ThreatLevel.CRITICAL) and
            state.last_threat_level not in (ThreatLevel.HIGH, ThreatLevel.CRITICAL)):
        log.warning("NEW THREAT DETECTED — recalculating orders!")
        await broadcast_phase_orders()

    await broadcast({
        "type": "INTEL_UPDATE",
        "enemy_intel": state.enemy_intel,
        "source": role,
        "threat_level": analysis.threat_level.value,
    })


async def handle_attack_complete(role: str, data: dict):
    result = data.get("result", "?")
    log.info("Attack complete [%s]: %s", role, result)
    async with state.lock:
        state.update_bot(role, {"status": "idle"})
        if all(b["status"] != BotStatus.ATTACKING for b in state.bots.values()):
            state.attack_dispatched = False
            log.info("All attacks concluded — cycle reset.")
    await broadcast_phase_orders()


async def handle_request_orders(role: str, data: dict):
    orders = state.get_ai_orders()
    if role in orders:
        await send_to(role, {
            "type": "PHASE_ORDERS",
            "phase": state.game_phase.value,
            "orders": orders[role],
            "ai_strategy": state.brain.current_strategy.value,
        })


async def handle_game_result(role: str, data: dict):
    """Handle end-of-game result for learning."""
    won = data.get("won", False)
    duration = time.time() - state.brain.game_start_time

    final_stats = {}
    for r, b in state.bots.items():
        final_stats[r] = {
            "treasury": b["treasury"],
            "unit_count": b["unit_count"],
            "farm_count": b["farm_count"],
        }

    state.brain.record_game_result(
        won=won,
        strategy_used=state.brain.current_strategy,
        game_duration=duration,
        final_stats=final_stats,
    )

    log.info("GAME %s — Strategy was: %s | Duration: %.0fs",
             "WON!" if won else "LOST", state.brain.current_strategy.value, duration)

    # Start new game
    state.brain.new_game()
    state.attack_dispatched = False
    state.attack_count = 0
    state.enemy_intel.clear()
    state.game_phase = GamePhase.EARLY

    await broadcast({
        "type": "NEW_GAME",
        "strategy": state.brain.current_strategy.value,
        "games_played": state.brain.games_played,
        "ai_stats": state.brain.get_stats(),
    })
    await broadcast_phase_orders()


MESSAGE_HANDLERS = {
    "STATUS_UPDATE": handle_status_update,
    "INTEL_REPORT": handle_intel_report,
    "ATTACK_COMPLETE": handle_attack_complete,
    "REQUEST_ORDERS": handle_request_orders,
    "GAME_RESULT": handle_game_result,
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("Mini Empires AI Coordinator starting on %s:%d",
             COORDINATOR_HOST, COORDINATOR_PORT)
    log.info("Strategy: %s | Games played: %d",
             state.brain.current_strategy.value, state.brain.games_played)
    yield
    log.info("AI Coordinator shutting down.")


app = FastAPI(title="Mini Empires AI Coordinator", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/status")
async def get_status():
    return state.snapshot()


@app.get("/ai")
async def get_ai_stats():
    """Get detailed AI stats."""
    return {
        "ai": state.brain.get_stats(),
        "last_analysis": {
            "threat_level": state.last_analysis.threat_level.value if state.last_analysis else "none",
            "should_attack": state.last_analysis.should_attack if state.last_analysis else False,
            "total_units": state.last_analysis.total_units if state.last_analysis else 0,
            "total_treasury": state.last_analysis.total_treasury if state.last_analysis else 0,
            "enemy_count": state.last_analysis.enemy_count if state.last_analysis else 0,
        } if state.last_analysis else None,
        "llm_enabled": state.llm.enabled,
        "llm_calls": state.llm.call_count,
    }


@app.get("/reset")
async def reset_attack_cycle():
    async with state.lock:
        state.attack_dispatched = False
    log.info("Attack cycle manually reset via /reset")
    return {"ok": True}


@app.get("/phase/{phase_name}")
async def force_phase(phase_name: str):
    try:
        new_phase = GamePhase(phase_name)
    except ValueError:
        return {"error": f"Invalid phase: {phase_name}. Use early/mid/late."}
    async with state.lock:
        state.game_phase = new_phase
    await broadcast_phase_orders()
    return {"ok": True, "phase": new_phase.value}


@app.get("/strategy/{strategy_name}")
async def force_strategy(strategy_name: str):
    """Manually override the AI strategy."""
    try:
        new_strategy = Strategy(strategy_name)
    except ValueError:
        valid = [s.value for s in Strategy]
        return {"error": f"Invalid strategy: {strategy_name}. Use: {valid}"}
    state.brain.current_strategy = new_strategy
    await broadcast_phase_orders()
    return {"ok": True, "strategy": new_strategy.value}


@app.get("/win")
async def report_win():
    """Manually report a win for learning."""
    await handle_game_result("manual", {"won": True})
    return {"ok": True, "message": "Win recorded — new game started"}


@app.get("/loss")
async def report_loss():
    """Manually report a loss for learning."""
    await handle_game_result("manual", {"won": False})
    return {"ok": True, "message": "Loss recorded — new game started"}


@app.get("/newgame")
async def new_game():
    """Start a new game cycle."""
    state.brain.new_game()
    state.attack_dispatched = False
    state.attack_count = 0
    state.enemy_intel.clear()
    state.game_phase = GamePhase.EARLY
    await broadcast_phase_orders()
    return {
        "ok": True,
        "strategy": state.brain.current_strategy.value,
        "games_played": state.brain.games_played,
    }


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

        orders = state.get_ai_orders()
        await ws.send_text(json.dumps({
            "type": "WELCOME",
            "your_role": role,
            "state": state.snapshot(),
            "orders": orders.get(role, {}),
            "ai_strategy": state.brain.current_strategy.value,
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
        "coordinator_ai:app",
        host=COORDINATOR_HOST,
        port=COORDINATOR_PORT,
        log_level="info",
    )
