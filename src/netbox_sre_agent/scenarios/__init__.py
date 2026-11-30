"""Fault injection scenarios for netbox-docker."""

from netbox_sre_agent.scenarios.fault_injector import (
    SCENARIOS,
    ScenarioSpec,
    inject_scenario,
    upsert_env_key,
)

__all__ = ["SCENARIOS", "ScenarioSpec", "inject_scenario", "upsert_env_key"]
