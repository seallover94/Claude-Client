#!/usr/bin/env python3
"""
ai_brain.py — AI decision engine for Mini Empires bots.

Replaces the hardcoded strategy in coordinator.py with adaptive,
learning-based decision making. The brain:

1. Analyzes game state (economy, military strength, enemy positions)
2. Picks the best strategy based on learned weights
3. Adapts in real-time to enemy behavior
4. Learns from wins/losses over multiple games

Optional: Can use Claude API for high-level strategic analysis.
"""

import json
import logging
import math
import os
import random
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

log = logging.getLogger("AI_BRAIN")


# ── Strategy definitions ─────────────────────────────────────────────

class Strategy(str, Enum):
    """High-level team strategies the AI can choose from."""
    RUSH = "rush"              # Early aggression — gunner spam
    BOOM = "boom"              # Economy first — farms then army
    TURTLE = "turtle"          # Defensive — walls, turrets, then push
    TIMING_ATTACK = "timing"   # Build up to a specific unit comp then all-in
    HARASS = "harass"          # Constant small attacks to slow enemy economy
    BALANCED = "balanced"      # Mix of everything — the default


class ThreatLevel(str, Enum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class EnemyProfile:
    """What we know about an enemy player."""
    player_id: int = 0
    estimated_army_size: int = 0
    estimated_buildings: int = 0
    last_seen_positions: list = field(default_factory=list)
    is_aggressive: bool = False
    is_booming: bool = False
    core_position: Optional[dict] = None
    threat_level: ThreatLevel = ThreatLevel.LOW
    last_attack_time: float = 0.0
    attack_count: int = 0


@dataclass
class GameAnalysis:
    """Snapshot of the current game state analysis."""
    timestamp: float = 0.0
    game_time_seconds: float = 0.0

    # Our team
    total_treasury: int = 0
    total_units: int = 0
    total_farms: int = 0
    total_buildings: int = 0
    income_rate: float = 0.0  # Estimated gold per minute

    # Enemy
    enemy_count: int = 0
    enemy_positions: list = field(default_factory=list)
    enemy_clusters: list = field(default_factory=list)
    enemy_cores: list = field(default_factory=list)
    threat_level: ThreatLevel = ThreatLevel.LOW

    # Decisions
    should_attack: bool = False
    should_defend: bool = False
    best_target: Optional[dict] = None
    recommended_strategy: Strategy = Strategy.BALANCED


class AIBrain:
    """
    The AI decision engine. Analyzes game state and picks strategies.

    Learning works by tracking strategy outcomes across games:
    - After each game, record which strategy was used and whether we won
    - Strategies that win more get higher weights
    - Exploration rate decreases over time (epsilon-greedy)
    """

    def __init__(self, data_dir: str = "ai_data"):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(exist_ok=True)

        # Strategy weights — learned over time
        self.strategy_weights: dict[str, float] = {
            Strategy.RUSH.value: 1.0,
            Strategy.BOOM.value: 1.0,
            Strategy.TURTLE.value: 1.0,
            Strategy.TIMING_ATTACK.value: 1.0,
            Strategy.HARASS.value: 1.0,
            Strategy.BALANCED.value: 1.2,  # Slight initial bias toward balanced
        }

        # Learning parameters
        self.learning_rate = 0.15
        self.exploration_rate = 0.3  # Start with 30% random exploration
        self.min_exploration = 0.05  # Never go below 5%
        self.exploration_decay = 0.95  # Decay per game
        self.games_played = 0

        # Current game state
        self.current_strategy = Strategy.BALANCED
        self.game_start_time = time.time()
        self.enemy_profiles: dict[int, EnemyProfile] = {}
        self.attack_history: list[dict] = []
        self.economy_history: list[dict] = []
        self.decision_log: list[dict] = []

        # Timing thresholds (learned)
        self.rush_timing = 60.0  # Seconds into game to rush
        self.timing_attack_threshold = 15000  # Treasury to trigger timing attack
        self.defend_threshold = 3  # Enemy clusters near base to trigger defense

        # Load saved weights
        self._load_weights()

        log.info("AI Brain initialized — strategy weights: %s",
                 {k: f"{v:.2f}" for k, v in self.strategy_weights.items()})
        log.info("Games played: %d | Exploration rate: %.1f%%",
                 self.games_played, self.exploration_rate * 100)

    # ── Core analysis ────────────────────────────────────────────────

    def analyze(self, bot_states: dict, enemy_intel: list, game_phase: str) -> GameAnalysis:
        """
        Analyze the full game state and produce recommendations.

        Args:
            bot_states: Dict of role -> {status, treasury, unit_count, farm_count, building_count}
            enemy_intel: List of {x, y, type, timestamp} enemy positions
            game_phase: Current phase string (early/mid/late)

        Returns:
            GameAnalysis with recommendations
        """
        analysis = GameAnalysis(timestamp=time.time())
        analysis.game_time_seconds = time.time() - self.game_start_time

        # Aggregate our team's stats
        for role, bot in bot_states.items():
            analysis.total_treasury += bot.get("treasury", 0)
            analysis.total_units += bot.get("unit_count", 0)
            analysis.total_farms += bot.get("farm_count", 0)
            analysis.total_buildings += bot.get("building_count", 0)

        # Estimate income rate (farms * ~700 gold/min)
        analysis.income_rate = analysis.total_farms * 700

        # Analyze enemy intel
        analysis.enemy_positions = enemy_intel
        analysis.enemy_count = len(enemy_intel)

        # Classify enemy positions
        for pos in enemy_intel:
            if pos.get("type") == "core":
                analysis.enemy_cores.append(pos)
            elif pos.get("type") == "cluster":
                analysis.enemy_clusters.append(pos)

        # Assess threat level
        analysis.threat_level = self._assess_threat(analysis)

        # Decide: attack, defend, or keep building?
        analysis.should_attack = self._should_attack(analysis, game_phase)
        analysis.should_defend = self._should_defend(analysis)
        analysis.best_target = self._pick_target(analysis)
        analysis.recommended_strategy = self.current_strategy

        # Log for learning
        self.economy_history.append({
            "time": analysis.game_time_seconds,
            "treasury": analysis.total_treasury,
            "units": analysis.total_units,
            "farms": analysis.total_farms,
            "enemy_count": analysis.enemy_count,
            "threat": analysis.threat_level.value,
        })

        return analysis

    def _assess_threat(self, analysis: GameAnalysis) -> ThreatLevel:
        """Determine how threatened we are based on enemy activity."""
        # Count enemies near our base (minimap coords 0-30 range = near our side)
        near_base = sum(1 for e in analysis.enemy_positions
                       if e.get("x", 50) < 30 and e.get("y", 50) > 70)

        cluster_count = len(analysis.enemy_clusters)
        total_enemy = analysis.enemy_count

        if near_base >= 5 or (cluster_count >= 3 and near_base >= 2):
            return ThreatLevel.CRITICAL
        elif near_base >= 3 or cluster_count >= 3:
            return ThreatLevel.HIGH
        elif near_base >= 1 or cluster_count >= 2 or total_enemy >= 8:
            return ThreatLevel.MEDIUM
        elif total_enemy >= 3:
            return ThreatLevel.LOW
        else:
            return ThreatLevel.NONE

    def _should_attack(self, analysis: GameAnalysis, game_phase: str) -> bool:
        """Decide if now is a good time to attack."""
        strategy = self.current_strategy

        if strategy == Strategy.RUSH:
            # Rush attacks as soon as we have a small army
            return (analysis.total_units >= 6 and
                    analysis.game_time_seconds > self.rush_timing)

        elif strategy == Strategy.TIMING_ATTACK:
            # Wait for critical mass
            return analysis.total_treasury >= self.timing_attack_threshold

        elif strategy == Strategy.HARASS:
            # Attack whenever we have any units
            return analysis.total_units >= 3

        elif strategy == Strategy.TURTLE:
            # Only attack late game with overwhelming force
            return (game_phase == "late" and analysis.total_units >= 15)

        elif strategy == Strategy.BOOM:
            # Attack mid-game once economy is strong
            return (game_phase in ("mid", "late") and
                    analysis.total_units >= 10 and
                    analysis.total_farms >= 4)

        else:  # BALANCED
            # Standard timing
            if game_phase == "early":
                return analysis.total_units >= 8
            elif game_phase == "mid":
                return analysis.total_units >= 12
            else:
                return analysis.total_units >= 8  # Late game, always push

    def _should_defend(self, analysis: GameAnalysis) -> bool:
        """Decide if we need to pull back and defend."""
        return analysis.threat_level in (ThreatLevel.HIGH, ThreatLevel.CRITICAL)

    def _pick_target(self, analysis: GameAnalysis) -> Optional[dict]:
        """Pick the best attack target from enemy intel."""
        # Priority: enemy cores > clusters > recent sightings
        if analysis.enemy_cores:
            return max(analysis.enemy_cores, key=lambda e: e.get("timestamp", 0))
        elif analysis.enemy_clusters:
            return max(analysis.enemy_clusters, key=lambda e: e.get("area", 0))
        elif analysis.enemy_positions:
            return max(analysis.enemy_positions, key=lambda e: e.get("timestamp", 0))
        return None

    # ── Strategy selection ───────────────────────────────────────────

    def pick_strategy(self) -> Strategy:
        """
        Pick a strategy for the current game using epsilon-greedy selection.

        With probability (1 - exploration_rate), pick the highest-weighted strategy.
        With probability exploration_rate, pick randomly (explore).
        """
        if random.random() < self.exploration_rate:
            # Explore — pick a random strategy
            choice = random.choice(list(Strategy))
            log.info("EXPLORING: Trying strategy %s", choice.value)
        else:
            # Exploit — pick the best known strategy (weighted random)
            strategies = list(self.strategy_weights.keys())
            weights = [self.strategy_weights[s] for s in strategies]
            total = sum(weights)
            probs = [w / total for w in weights]

            choice = Strategy(random.choices(strategies, weights=probs, k=1)[0])
            log.info("EXPLOITING: Picked strategy %s (weight: %.2f)",
                     choice.value, self.strategy_weights[choice.value])

        self.current_strategy = choice
        return choice

    def get_role_orders(self, strategy: Strategy, phase: str) -> dict[str, dict]:
        """
        Generate role-specific orders based on the chosen strategy and phase.

        This replaces the hardcoded orders in coordinator.py.
        """
        orders = {
            "eco": {"priority": "", "build": [], "produce": [], "defend": False},
            "aggro": {"priority": "", "build": [], "produce": [], "defend": False},
            "siege": {"priority": "", "build": [], "produce": [], "defend": False},
        }

        if strategy == Strategy.RUSH:
            orders = self._orders_rush(phase)
        elif strategy == Strategy.BOOM:
            orders = self._orders_boom(phase)
        elif strategy == Strategy.TURTLE:
            orders = self._orders_turtle(phase)
        elif strategy == Strategy.TIMING_ATTACK:
            orders = self._orders_timing(phase)
        elif strategy == Strategy.HARASS:
            orders = self._orders_harass(phase)
        else:
            orders = self._orders_balanced(phase)

        return orders

    def _orders_rush(self, phase: str) -> dict:
        if phase == "early":
            return {
                "eco": {"priority": "fast_farm", "build": ["farm", "farm"],
                        "produce": ["builder"], "defend": False},
                "aggro": {"priority": "rush", "build": ["training_camp", "training_camp"],
                          "produce": ["gunner", "gunner", "gunner", "gunner"], "defend": False},
                "siege": {"priority": "support_rush", "build": ["farm", "training_camp"],
                          "produce": ["gunner", "gunner", "rocketeer"], "defend": False},
            }
        elif phase == "mid":
            return {
                "eco": {"priority": "sustain", "build": ["farm", "oil_pump"],
                        "produce": ["gunner", "gunner"], "defend": False},
                "aggro": {"priority": "all_in", "build": [],
                          "produce": ["gunner", "rocketeer", "gunner", "rocketeer"], "defend": False},
                "siege": {"priority": "vehicles", "build": ["vehicle_factory"],
                          "produce": ["humvee", "humvee"], "defend": False},
            }
        else:
            return {
                "eco": {"priority": "army", "build": [],
                        "produce": ["rocketeer", "gunner"], "defend": False},
                "aggro": {"priority": "destroy", "build": [],
                          "produce": ["gunner", "rocketeer", "gunner"], "defend": False},
                "siege": {"priority": "armor", "build": [],
                          "produce": ["heavy_tank", "missile_truck"], "defend": False},
            }

    def _orders_boom(self, phase: str) -> dict:
        if phase == "early":
            return {
                "eco": {"priority": "max_farms", "build": ["farm", "farm", "farm", "farm"],
                        "produce": ["builder", "builder"], "defend": False},
                "aggro": {"priority": "farm_first", "build": ["farm", "farm"],
                          "produce": ["builder"], "defend": True},
                "siege": {"priority": "farm_first", "build": ["farm", "farm"],
                          "produce": ["builder"], "defend": True},
            }
        elif phase == "mid":
            return {
                "eco": {"priority": "upgrade", "build": ["oil_pump", "oil_pump", "house", "house"],
                        "produce": ["builder"], "defend": True},
                "aggro": {"priority": "army_up", "build": ["training_camp", "training_camp", "vehicle_factory"],
                          "produce": ["gunner", "rocketeer", "humvee"], "defend": False},
                "siege": {"priority": "heavy_army", "build": ["vehicle_factory", "vehicle_factory", "house"],
                          "produce": ["heavy_tank", "heavy_tank", "missile_truck"], "defend": True},
            }
        else:
            return {
                "eco": {"priority": "sustain_army", "build": ["oil_pump"],
                        "produce": ["rocketeer", "rocketeer"], "defend": True},
                "aggro": {"priority": "overwhelm", "build": [],
                          "produce": ["humvee", "gunner", "rocketeer", "gunner"], "defend": False},
                "siege": {"priority": "destroy", "build": [],
                          "produce": ["heavy_tank", "heavy_tank", "missile_truck", "missile_truck"], "defend": False},
            }

    def _orders_turtle(self, phase: str) -> dict:
        if phase == "early":
            return {
                "eco": {"priority": "farm_and_wall", "build": ["farm", "farm", "wall", "wall"],
                        "produce": ["builder", "builder"], "defend": True},
                "aggro": {"priority": "defend", "build": ["farm", "turret", "turret"],
                          "produce": ["gunner", "gunner"], "defend": True},
                "siege": {"priority": "fortify", "build": ["farm", "wall", "wall", "turret"],
                          "produce": ["builder"], "defend": True},
            }
        elif phase == "mid":
            return {
                "eco": {"priority": "upgrade_defense", "build": ["oil_pump", "turret", "turret", "house"],
                        "produce": ["builder"], "defend": True},
                "aggro": {"priority": "army_behind_walls", "build": ["training_camp", "vehicle_factory"],
                          "produce": ["gunner", "rocketeer", "sniper"], "defend": True},
                "siege": {"priority": "heavy_defense", "build": ["vehicle_factory", "turret", "turret"],
                          "produce": ["heavy_tank", "missile_truck"], "defend": True},
            }
        else:
            return {
                "eco": {"priority": "final_push", "build": [],
                        "produce": ["rocketeer", "rocketeer"], "defend": False},
                "aggro": {"priority": "break_out", "build": [],
                          "produce": ["humvee", "gunner", "rocketeer", "gunner"], "defend": False},
                "siege": {"priority": "steamroll", "build": [],
                          "produce": ["heavy_tank", "heavy_tank", "heavy_tank", "missile_truck"], "defend": False},
            }

    def _orders_timing(self, phase: str) -> dict:
        if phase == "early":
            return {
                "eco": {"priority": "fast_eco", "build": ["farm", "farm", "farm"],
                        "produce": ["builder", "builder"], "defend": False},
                "aggro": {"priority": "save_up", "build": ["farm", "training_camp"],
                          "produce": ["gunner"], "defend": True},
                "siege": {"priority": "tech_up", "build": ["farm", "farm"],
                          "produce": ["builder"], "defend": True},
            }
        elif phase == "mid":
            return {
                "eco": {"priority": "fund_army", "build": ["oil_pump", "house", "house"],
                        "produce": [], "defend": True},
                "aggro": {"priority": "mass_army", "build": ["training_camp", "training_camp", "vehicle_factory"],
                          "produce": ["gunner", "gunner", "rocketeer", "humvee"], "defend": False},
                "siege": {"priority": "mass_vehicles", "build": ["vehicle_factory", "vehicle_factory"],
                          "produce": ["heavy_tank", "heavy_tank", "missile_truck", "missile_truck"], "defend": False},
            }
        else:
            return {
                "eco": {"priority": "all_in", "build": [],
                        "produce": ["rocketeer", "gunner", "rocketeer"], "defend": False},
                "aggro": {"priority": "all_in", "build": [],
                          "produce": ["humvee", "rocketeer", "gunner", "rocketeer"], "defend": False},
                "siege": {"priority": "all_in", "build": [],
                          "produce": ["heavy_tank", "heavy_tank", "missile_truck"], "defend": False},
            }

    def _orders_harass(self, phase: str) -> dict:
        if phase == "early":
            return {
                "eco": {"priority": "farm", "build": ["farm", "farm", "farm"],
                        "produce": ["builder"], "defend": False},
                "aggro": {"priority": "harass", "build": ["training_camp"],
                          "produce": ["gunner", "gunner", "gunner"], "defend": False},
                "siege": {"priority": "farm_harass", "build": ["farm", "training_camp"],
                          "produce": ["gunner", "gunner"], "defend": False},
            }
        elif phase == "mid":
            return {
                "eco": {"priority": "upgrade", "build": ["oil_pump", "house"],
                        "produce": ["builder"], "defend": True},
                "aggro": {"priority": "constant_pressure", "build": ["training_camp"],
                          "produce": ["humvee", "gunner", "gunner"], "defend": False},
                "siege": {"priority": "raid", "build": ["vehicle_factory"],
                          "produce": ["humvee", "humvee", "gunner"], "defend": False},
            }
        else:
            return {
                "eco": {"priority": "sustain", "build": [],
                        "produce": ["rocketeer", "gunner"], "defend": True},
                "aggro": {"priority": "swarm", "build": [],
                          "produce": ["humvee", "gunner", "rocketeer", "gunner"], "defend": False},
                "siege": {"priority": "armor_raid", "build": [],
                          "produce": ["heavy_tank", "humvee", "missile_truck"], "defend": False},
            }

    def _orders_balanced(self, phase: str) -> dict:
        """The default balanced strategy — same as the original hardcoded one."""
        if phase == "early":
            return {
                "eco": {"priority": "farms", "build": ["farm", "farm", "farm"],
                        "produce": ["builder", "builder"], "defend": False},
                "aggro": {"priority": "rush", "build": ["farm", "training_camp"],
                          "produce": ["gunner", "gunner", "gunner"], "defend": False},
                "siege": {"priority": "economy", "build": ["farm", "farm"],
                          "produce": ["builder"], "defend": True},
            }
        elif phase == "mid":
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

    # ── Reactive adaptation ──────────────────────────────────────────

    def adapt_to_threat(self, analysis: GameAnalysis) -> dict[str, dict]:
        """
        Override current orders based on immediate threats.
        Called when the threat level changes significantly.
        """
        if analysis.threat_level == ThreatLevel.CRITICAL:
            log.warning("CRITICAL THREAT — switching all bots to defense!")
            return {
                "eco": {"priority": "emergency_defense", "build": ["turret", "wall"],
                        "produce": ["gunner", "gunner"], "defend": True},
                "aggro": {"priority": "emergency_defense", "build": [],
                          "produce": ["gunner", "gunner", "rocketeer"], "defend": True},
                "siege": {"priority": "emergency_defense", "build": [],
                          "produce": ["heavy_tank"], "defend": True},
            }
        elif analysis.threat_level == ThreatLevel.HIGH:
            log.warning("HIGH THREAT — aggro defends, siege counters")
            # Keep eco doing eco things, pull aggro back, siege counter-attacks
            current = self.get_role_orders(self.current_strategy, "mid")
            current["aggro"]["defend"] = True
            current["aggro"]["priority"] = "counter"
            return current

        return self.get_role_orders(self.current_strategy, "mid")

    def counter_strategy(self, enemy_behavior: str) -> Strategy:
        """
        Pick a counter-strategy based on observed enemy behavior.

        enemy_behavior: 'rushing', 'booming', 'turtling', 'harassing'
        """
        counters = {
            "rushing": Strategy.TURTLE,       # Walls and turrets stop rushes
            "booming": Strategy.RUSH,          # Punish greedy economy
            "turtling": Strategy.BOOM,         # Out-economy them
            "harassing": Strategy.TIMING_ATTACK,  # Build up and hit hard once
        }
        counter = counters.get(enemy_behavior, Strategy.BALANCED)
        log.info("Enemy is %s — countering with %s", enemy_behavior, counter.value)
        self.current_strategy = counter
        return counter

    def detect_enemy_behavior(self, analysis: GameAnalysis) -> str:
        """Detect what the enemy is doing based on their movements."""
        game_time = analysis.game_time_seconds

        # Early clusters near our base = rushing
        if game_time < 120 and analysis.threat_level in (ThreatLevel.MEDIUM, ThreatLevel.HIGH):
            return "rushing"

        # Lots of enemy units spread out = harassing
        if analysis.enemy_count > 5 and len(analysis.enemy_clusters) <= 1:
            return "harassing"

        # Few enemies visible in mid/late game = either booming or turtling
        if game_time > 180 and analysis.enemy_count < 3:
            # If we've been attacked before, they're probably turtling
            if len(self.attack_history) > 0:
                return "turtling"
            else:
                return "booming"

        return "unknown"

    # ── Learning ─────────────────────────────────────────────────────

    def record_game_result(self, won: bool, strategy_used: Strategy,
                           game_duration: float, final_stats: dict):
        """
        Record the outcome of a game for learning.

        Updates strategy weights based on win/loss.
        """
        self.games_played += 1
        strat = strategy_used.value

        # Update weight
        if won:
            self.strategy_weights[strat] += self.learning_rate
            log.info("WIN with %s — weight increased to %.2f",
                     strat, self.strategy_weights[strat])
        else:
            self.strategy_weights[strat] -= self.learning_rate * 0.5
            # Don't let weights go below 0.1
            self.strategy_weights[strat] = max(0.1, self.strategy_weights[strat])
            log.info("LOSS with %s — weight decreased to %.2f",
                     strat, self.strategy_weights[strat])

        # Decay exploration rate
        self.exploration_rate = max(
            self.min_exploration,
            self.exploration_rate * self.exploration_decay,
        )

        # Save game record
        record = {
            "game_number": self.games_played,
            "strategy": strat,
            "won": won,
            "duration_seconds": game_duration,
            "final_stats": final_stats,
            "timestamp": time.time(),
            "weights_after": dict(self.strategy_weights),
            "exploration_rate": self.exploration_rate,
        }

        # Append to game log
        log_path = self.data_dir / "game_log.jsonl"
        with open(log_path, "a") as f:
            f.write(json.dumps(record) + "\n")

        # Save updated weights
        self._save_weights()

        log.info("Game #%d recorded. Exploration rate: %.1f%%",
                 self.games_played, self.exploration_rate * 100)

    def new_game(self):
        """Reset state for a new game."""
        self.game_start_time = time.time()
        self.enemy_profiles.clear()
        self.attack_history.clear()
        self.economy_history.clear()
        self.decision_log.clear()

        # Pick strategy for this game
        self.pick_strategy()
        log.info("NEW GAME — Strategy: %s", self.current_strategy.value)

    def _save_weights(self):
        """Save strategy weights to disk."""
        path = self.data_dir / "weights.json"
        data = {
            "weights": self.strategy_weights,
            "games_played": self.games_played,
            "exploration_rate": self.exploration_rate,
        }
        with open(path, "w") as f:
            json.dump(data, f, indent=2)

    def _load_weights(self):
        """Load strategy weights from disk."""
        path = self.data_dir / "weights.json"
        if path.exists():
            try:
                with open(path) as f:
                    data = json.load(f)
                self.strategy_weights = data.get("weights", self.strategy_weights)
                self.games_played = data.get("games_played", 0)
                self.exploration_rate = data.get("exploration_rate", self.exploration_rate)
                log.info("Loaded weights from %d previous games", self.games_played)
            except (json.JSONDecodeError, KeyError) as e:
                log.warning("Failed to load weights: %s — using defaults", e)

    def get_stats(self) -> dict:
        """Get current AI stats for display."""
        return {
            "strategy": self.current_strategy.value,
            "games_played": self.games_played,
            "exploration_rate": round(self.exploration_rate, 3),
            "weights": {k: round(v, 3) for k, v in self.strategy_weights.items()},
            "game_time": round(time.time() - self.game_start_time, 1),
        }


# ── LLM Integration (Optional) ──────────────────────────────────────

class LLMAdvisor:
    """
    Optional Claude API integration for high-level strategic advice.

    Sends game state summaries to Claude and gets strategic recommendations.
    Only called at key decision points (not every tick) to manage costs.

    Requires ANTHROPIC_API_KEY environment variable.
    """

    def __init__(self):
        self.api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        self.enabled = bool(self.api_key)
        self.last_call_time = 0.0
        self.min_call_interval = 30.0  # Don't call more than once per 30 seconds
        self.call_count = 0

        if self.enabled:
            log.info("LLM Advisor enabled — Claude will provide strategic analysis")
        else:
            log.info("LLM Advisor disabled — set ANTHROPIC_API_KEY to enable")

    async def get_advice(self, analysis: GameAnalysis, current_strategy: Strategy) -> Optional[str]:
        """
        Ask Claude for strategic advice based on current game state.

        Returns advice string or None if disabled/rate-limited.
        """
        if not self.enabled:
            return None

        now = time.time()
        if now - self.last_call_time < self.min_call_interval:
            return None

        try:
            import anthropic

            client = anthropic.Anthropic(api_key=self.api_key)

            prompt = f"""You are an AI advisor for a Mini Empires RTS game bot team.
Analyze this game state and give ONE short strategic recommendation (1-2 sentences max).

Game time: {analysis.game_time_seconds:.0f}s
Our treasury: {analysis.total_treasury}
Our units: {analysis.total_units}
Our farms: {analysis.total_farms}
Income rate: ~{analysis.income_rate:.0f} gold/min
Enemy positions spotted: {analysis.enemy_count}
Enemy clusters: {len(analysis.enemy_clusters)}
Enemy cores found: {len(analysis.enemy_cores)}
Threat level: {analysis.threat_level.value}
Current strategy: {current_strategy.value}

What should we do right now?"""

            message = client.messages.create(
                model="claude-sonnet-5-5",
                max_tokens=100,
                messages=[{"role": "user", "content": prompt}],
            )

            self.last_call_time = now
            self.call_count += 1
            advice = message.content[0].text
            log.info("LLM advice (#%d): %s", self.call_count, advice)
            return advice

        except ImportError:
            log.warning("anthropic package not installed — pip install anthropic")
            self.enabled = False
            return None
        except Exception as e:
            log.error("LLM call failed: %s", e)
            return None
