"""Configurable travel-mode-specific mobility risk profiles (SafeRoute AI v2.0 Phase 3).

Supports three modes:
  - drive        (Car)
  - two_wheeler  (Motorcycle / Scooter)
  - walk         (Pedestrian)

IMPORTANT TRANSPARENCY NOTE:
  All factor weights, hazard sensitivity multipliers, and access constraints below are
  DOCUMENTED HEURISTIC DEFAULTS — NOT empirically calibrated crash probabilities or ML outputs.
  Every profile explicitly reports `is_calibrated = False` and its `assumption_note`.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, replace
from typing import Any, Literal

MobilityMode = Literal["drive", "two_wheeler", "walk"]

VALID_FACTORS: tuple[str, ...] = (
    "accident_history",
    "road_surface",
    "lighting",
    "weather",
)


@dataclass(frozen=True)
class MobilityProfile:
    """Risk weighting, hazard sensitivity, speed, and access rules for a travel mode."""

    mode: MobilityMode
    label: str
    short_label: str
    description: str
    factor_weights: dict[str, float]
    surface_penalty_multiplier: float
    lighting_night_multiplier: float
    weather_penalty_multiplier: float
    speed_multiplier_on_drive_graph: float
    forbidden_highways: frozenset[str]
    requires_motor_vehicle_override_for: frozenset[str]
    default_alpha_balanced: float
    default_beta_balanced: float
    default_alpha_lower_risk: float
    default_beta_lower_risk: float
    assumption_note: str
    is_calibrated: bool = False

    def __post_init__(self) -> None:
        w_sum = sum(self.factor_weights.values())
        if set(self.factor_weights.keys()) != set(VALID_FACTORS):
            raise ValueError(
                f"factor_weights for '{self.mode}' must contain exact keys {VALID_FACTORS}."
            )
        if abs(w_sum - 1.0) > 1e-3:
            raise ValueError(
                f"factor_weights for '{self.mode}' must sum to 1.0 (got {w_sum:.4f})."
            )
        for name in (
            "surface_penalty_multiplier",
            "lighting_night_multiplier",
            "weather_penalty_multiplier",
            "speed_multiplier_on_drive_graph",
            "default_alpha_balanced",
            "default_beta_balanced",
            "default_alpha_lower_risk",
            "default_beta_lower_risk",
        ):
            val = float(getattr(self, name))
            if not math.isfinite(val) or val < 0.0:
                raise ValueError(f"{name} for '{self.mode}' must be finite and >= 0 (got {val!r}).")

    def factor_multipliers(self, *, nighttime: bool) -> dict[str, float]:
        """Return effective per-factor hazard sensitivity multipliers (always >= 0)."""
        return {
            "accident_history": 1.0,
            "road_surface": self.surface_penalty_multiplier,
            "lighting": self.lighting_night_multiplier if nighttime else 1.0,
            "weather": self.weather_penalty_multiplier,
        }

    def top_factor(self) -> str:
        return max(self.factor_weights.items(), key=lambda kv: kv[1])[0]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "label": self.label,
            "short_label": self.short_label,
            "description": self.description,
            "factor_weights": dict(self.factor_weights),
            "top_weighted_factor": self.top_factor(),
            "multipliers": {
                "surface_penalty_multiplier": self.surface_penalty_multiplier,
                "lighting_night_multiplier": self.lighting_night_multiplier,
                "weather_penalty_multiplier": self.weather_penalty_multiplier,
            },
            "speed_multiplier_on_drive_graph": self.speed_multiplier_on_drive_graph,
            "forbidden_highways": sorted(self.forbidden_highways),
            "default_cost_weights": {
                "alpha_balanced": self.default_alpha_balanced,
                "beta_balanced": self.default_beta_balanced,
                "alpha_lower_risk": self.default_alpha_lower_risk,
                "beta_lower_risk": self.default_beta_lower_risk,
            },
            "is_calibrated": self.is_calibrated,
            "assumption_note": self.assumption_note,
        }


DEFAULT_MOBILITY_PROFILES: dict[MobilityMode, MobilityProfile] = {
    "drive": MobilityProfile(
        mode="drive",
        label="Car (Drive)",
        short_label="Car",
        description="Emphasizes historical crash exposure on drivable roads; excludes footways and cycleways.",
        factor_weights={
            "accident_history": 0.38,
            "road_surface": 0.22,
            "lighting": 0.20,
            "weather": 0.20,
        },
        surface_penalty_multiplier=1.00,
        lighting_night_multiplier=1.00,
        weather_penalty_multiplier=1.00,
        speed_multiplier_on_drive_graph=1.00,
        forbidden_highways=frozenset({"footway", "pedestrian", "steps", "bridleway", "cycleway"}),
        requires_motor_vehicle_override_for=frozenset({"footway", "pedestrian", "steps", "bridleway", "cycleway"}),
        default_alpha_balanced=1.5,
        default_beta_balanced=0.4,
        default_alpha_lower_risk=4.5,
        default_beta_lower_risk=0.8,
        assumption_note=(
            "Unvalidated heuristic default: assumes car occupants face highest relative sensitivity "
            "to recorded crash corridors and moderate sensitivity to potholes/weather."
        ),
    ),
    "two_wheeler": MobilityProfile(
        mode="two_wheeler",
        label="Motorcycle (Two-Wheeler)",
        short_label="Motorcycle",
        description="Higher sensitivity to potholes, loose gravel, wet surfaces, and night glare/visibility.",
        factor_weights={
            "accident_history": 0.24,
            "road_surface": 0.34,
            "lighting": 0.20,
            "weather": 0.22,
        },
        surface_penalty_multiplier=1.35,
        lighting_night_multiplier=1.15,
        weather_penalty_multiplier=1.25,
        speed_multiplier_on_drive_graph=0.94,
        forbidden_highways=frozenset({"footway", "pedestrian", "steps", "bridleway"}),
        requires_motor_vehicle_override_for=frozenset({"footway", "pedestrian", "steps", "bridleway"}),
        default_alpha_balanced=1.8,
        default_beta_balanced=0.5,
        default_alpha_lower_risk=5.0,
        default_beta_lower_risk=0.9,
        assumption_note=(
            "Unvalidated heuristic default: penalizes poor road surface (1.35x) and wet weather (1.25x) "
            "more steeply than cars because two-wheelers have lower stability on damaged/slippery roads."
        ),
    ),
    "walk": MobilityProfile(
        mode="walk",
        label="Pedestrian (Walk)",
        short_label="Pedestrian",
        description="Prioritizes nighttime lighting and avoids high-speed motorways; uses pedestrian paths when available.",
        factor_weights={
            "accident_history": 0.25,
            "road_surface": 0.18,
            "lighting": 0.37,
            "weather": 0.20,
        },
        surface_penalty_multiplier=1.10,
        lighting_night_multiplier=1.30,
        weather_penalty_multiplier=1.15,
        speed_multiplier_on_drive_graph=6.20,
        forbidden_highways=frozenset({"motorway", "motorway_link", "trunk"}),
        requires_motor_vehicle_override_for=frozenset(),
        default_alpha_balanced=1.6,
        default_beta_balanced=0.5,
        default_alpha_lower_risk=5.2,
        default_beta_lower_risk=1.0,
        assumption_note=(
            "Unvalidated heuristic default: places highest weight on lighting (0.37) and 1.30x night "
            "penalty; excludes motorways/trunk roads. Must be validated on pedestrian-audit datasets."
        ),
    ),
}


def get_mobility_profile(
    mode: str,
    *,
    factor_weights_override: dict[str, float] | None = None,
) -> MobilityProfile:
    """Return the configured MobilityProfile for mode (falling back to env overrides if present)."""
    key: MobilityMode = mode if mode in DEFAULT_MOBILITY_PROFILES else "drive"  # type: ignore[assignment]
    profile = DEFAULT_MOBILITY_PROFILES[key]

    raw_env = os.getenv("MOBILITY_PROFILES_OVERRIDES_JSON", "").strip()
    if raw_env:
        parsed = json.loads(raw_env)
        if isinstance(parsed, dict) and key in parsed and isinstance(parsed[key], dict):
            ov = parsed[key]
            updates: dict[str, Any] = {}
            if "factor_weights" in ov and isinstance(ov["factor_weights"], dict):
                updates["factor_weights"] = {str(k): float(v) for k, v in ov["factor_weights"].items()}
            for field_name in (
                "surface_penalty_multiplier",
                "lighting_night_multiplier",
                "weather_penalty_multiplier",
                "default_alpha_balanced",
                "default_beta_balanced",
                "default_alpha_lower_risk",
                "default_beta_lower_risk",
            ):
                if field_name in ov:
                    updates[field_name] = float(ov[field_name])
            if updates:
                profile = replace(profile, **updates)

    if factor_weights_override is not None:
        cleaned = {str(k): float(v) for k, v in factor_weights_override.items()}
        profile = replace(profile, factor_weights=cleaned)

    return profile


def list_mobility_profiles() -> list[dict[str, Any]]:
    return [get_mobility_profile(m).to_dict() for m in ("drive", "two_wheeler", "walk")]
