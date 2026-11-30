"""OpenAI-compatible LLM client with tool calling and retry handling."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError

from netbox_sre_agent.config import LLMConfig


@dataclass(slots=True)
class ToolCallRequest:
    """Normalized function tool call returned by an LLM."""

    id: str
    name: str
    arguments: str


@dataclass(slots=True)
class LLMResponse:
    """Normalized assistant turn response from an LLM."""

    content: str
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    finish_reason: str = "stop"

    def to_assistant_message(self) -> dict[str, Any]:
        """Serialize into an OpenAI-compatible assistant message dict."""
        msg: dict[str, Any] = {
            "role": "assistant",
            "content": self.content or "",
        }
        if self.tool_calls:
            msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": tc.arguments},
                }
                for tc in self.tool_calls
            ]
        return msg


class LLMClient(Protocol):
    """Protocol implemented by real and mock LLM clients."""

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        ...


class OpenAICompatibleClient:
    """OpenAI SDK client compatible with DeepSeek, DashScope Qwen, and OpenAI."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self._client = OpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=config.timeout_seconds,
        )

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        last_error: Exception | None = None
        for attempt in range(self.config.max_retries):
            try:
                kwargs: dict[str, Any] = {
                    "model": self.config.model,
                    "messages": messages,
                    "temperature": self.config.temperature,
                }
                if tools:
                    kwargs["tools"] = tools
                    kwargs["tool_choice"] = "auto"

                completion = self._client.chat.completions.create(**kwargs)
                choice = completion.choices[0]
                message = choice.message

                tool_calls: list[ToolCallRequest] = []
                for tc in message.tool_calls or []:
                    tool_calls.append(
                        ToolCallRequest(
                            id=tc.id,
                            name=tc.function.name,
                            arguments=tc.function.arguments or "{}",
                        )
                    )

                usage = completion.usage
                return LLMResponse(
                    content=message.content or "",
                    tool_calls=tool_calls,
                    prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                    completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                    total_tokens=getattr(usage, "total_tokens", 0) or 0,
                    finish_reason=choice.finish_reason or "stop",
                )
            except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
                last_error = exc
                if attempt + 1 >= self.config.max_retries:
                    break
                time.sleep(1.5 * (2**attempt))

        raise RuntimeError(
            f"LLM request failed after {self.config.max_retries} attempts "
            f"(provider={self.config.provider}, model={self.config.model}): {last_error}"
        ) from last_error
