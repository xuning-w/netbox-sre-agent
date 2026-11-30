"""Tool registry converting Pydantic schemas to OpenAI Function Calling specs."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from netbox_sre_agent.models import ToolRisk
from netbox_sre_agent.safety.policy import SafetyPolicy


@dataclass(slots=True)
class ToolDefinition:
    """Metadata and execution handler for a single agent tool."""

    name: str
    description: str
    args_model: type[BaseModel]
    risk: ToolRisk | Callable[[dict[str, Any]], ToolRisk]
    handler: Callable[[BaseModel], Any]

    def resolve_risk(self, parsed_args: dict[str, Any]) -> ToolRisk:
        if callable(self.risk):
            return self.risk(parsed_args)
        return self.risk

    def to_openai_schema(self) -> dict[str, Any]:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }


@dataclass(slots=True)
class ToolExecutionOutcome:
    """Result of executing a tool call through the registry and safety policy."""

    tool_name: str
    ok: bool
    risk: ToolRisk
    output_json: str
    blocked_by_policy: bool = False
    mutated: bool = False


class ToolRegistry:
    """Holds all registered SRE tools and dispatches validated, policy-checked calls."""

    def __init__(self, policy: SafetyPolicy) -> None:
        self.policy = policy
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Duplicate tool registration: '{tool.name}'")
        self._tools[tool.name] = tool

    def list_tools(self) -> list[ToolDefinition]:
        return list(self._tools.values())

    def openai_tools(self) -> list[dict[str, Any]]:
        return [tool.to_openai_schema() for tool in self._tools.values()]

    def execute(self, name: str, raw_arguments: str | dict[str, Any]) -> ToolExecutionOutcome:
        """Validate arguments, enforce SafetyPolicy, execute handler, and return JSON string."""
        tool = self._tools.get(name)
        if tool is None:
            payload = {"ok": False, "error": f"Unknown tool '{name}'."}
            return ToolExecutionOutcome(
                tool_name=name,
                ok=False,
                risk=ToolRisk.READ_ONLY,
                output_json=json.dumps(payload, ensure_ascii=False),
            )

        try:
            args_dict = (
                json.loads(raw_arguments)
                if isinstance(raw_arguments, str)
                else dict(raw_arguments)
            )
            if not isinstance(args_dict, dict):
                raise ValueError("Tool arguments must decode to a JSON object.")
        except Exception as exc:
            payload = {"ok": False, "error": f"Invalid JSON arguments for '{name}': {exc}"}
            return ToolExecutionOutcome(
                tool_name=name,
                ok=False,
                risk=ToolRisk.READ_ONLY,
                output_json=json.dumps(payload, ensure_ascii=False),
            )

        try:
            validated = tool.args_model.model_validate(args_dict)
        except ValidationError as exc:
            payload = {
                "ok": False,
                "error": f"Argument validation failed for '{name}'",
                "details": exc.errors(),
            }
            return ToolExecutionOutcome(
                tool_name=name,
                ok=False,
                risk=ToolRisk.READ_ONLY,
                output_json=json.dumps(payload, ensure_ascii=False),
            )

        dumped_args = validated.model_dump()
        risk = tool.resolve_risk(dumped_args)
        decision = self.policy.authorize(name, risk, dumped_args)
        if not decision.allowed:
            payload = {
                "ok": False,
                "blocked": True,
                "dry_run": decision.dry_run_blocked,
                "risk": risk.value,
                "reason": decision.reason,
            }
            return ToolExecutionOutcome(
                tool_name=name,
                ok=False,
                risk=risk,
                blocked_by_policy=True,
                output_json=json.dumps(payload, ensure_ascii=False),
            )

        try:
            result = tool.handler(validated)
            if isinstance(result, BaseModel):
                serialized = result.model_dump()
            else:
                serialized = result
            if isinstance(serialized, dict):
                serialized.setdefault("ok", True)
                payload = serialized
            else:
                payload = {"ok": True, "result": serialized}
            return ToolExecutionOutcome(
                tool_name=name,
                ok=True,
                risk=risk,
                mutated=(risk != ToolRisk.READ_ONLY),
                output_json=json.dumps(payload, ensure_ascii=False, default=str),
            )
        except Exception as exc:
            payload = {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
            return ToolExecutionOutcome(
                tool_name=name,
                ok=False,
                risk=risk,
                output_json=json.dumps(payload, ensure_ascii=False),
            )
