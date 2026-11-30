"""LLM client abstractions."""

from netbox_sre_agent.llm.client import (
    LLMClient,
    LLMResponse,
    OpenAICompatibleClient,
    ToolCallRequest,
)
from netbox_sre_agent.llm.demo_llm import DemoSimulatedLLM

__all__ = [
    "DemoSimulatedLLM",
    "LLMClient",
    "LLMResponse",
    "OpenAICompatibleClient",
    "ToolCallRequest",
]
