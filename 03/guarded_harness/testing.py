"""离线确定性 FakeModel：继承 smolagents.models.Model，返回带固定 id 的 ChatMessageToolCall。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from smolagents.models import (
    ChatMessage,
    ChatMessageToolCall,
    ChatMessageToolCallFunction,
    MessageRole,
    Model,
)
from smolagents.monitoring import TokenUsage


def tool_call_message(
    tool_call_id: str,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    input_tokens: int = 20,
    output_tokens: int = 10,
) -> ChatMessage:
    return ChatMessage(
        role=MessageRole.ASSISTANT,
        content=None,
        tool_calls=[
            ChatMessageToolCall(
                function=ChatMessageToolCallFunction(name=name, arguments=dict(arguments or {})),
                id=tool_call_id,
                type="function",
            )
        ],
        token_usage=TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class FakeModel(Model):
    """按脚本返回工具调用；记录每次输入消息文本以便断言恢复后的模型历史。"""

    def __init__(
        self,
        script: list[ChatMessage],
        *,
        repeat_last: bool = False,
        model_id: str = "fake-model",
    ):
        super().__init__(model_id=model_id)
        self.script = list(script)
        self.repeat_last = repeat_last
        self.index = 0
        self.requests: list[list[str]] = []

    def generate(
        self,
        messages: list[Any],
        stop_sequences: list[str] | None = None,
        response_format: dict[str, str] | None = None,
        tools_to_call_from: Any = None,
        **kwargs: Any,
    ) -> ChatMessage:
        rendered: list[str] = []
        for message in messages:
            content = message.content if hasattr(message, "content") else message.get("content")
            rendered.append(str(content))
        self.requests.append(rendered)

        if self.index < len(self.script):
            item = self.script[self.index]
            self.index += 1
        elif self.repeat_last and self.script:
            item = self.script[-1]
        else:
            raise RuntimeError(f"FakeModel script exhausted after {self.index} calls")
        return deepcopy(item)

    def all_seen_text(self) -> str:
        return "\n".join(text for request in self.requests for text in request)
