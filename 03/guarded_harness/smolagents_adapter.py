"""smolagents 适配：Tool 子类、ToolCallingAgent 子类与 step_callbacks 装配公开扩展点。

依据 smolagents 1.26 源码（agents.py:1336、1361-1414）：
- ToolCallingAgent._step_stream 调用公开的 process_tool_calls，但原实现把 ChatMessageToolCall.id
  丢弃后才调用 execute_tool_call(tool_name, arguments)；
- 此处仅覆盖公开的 process_tool_calls，保留每个 ChatMessageToolCall.id，串行把全部调用
  （含未知工具与 final_answer）交给 GuardedHarness.call_tool，并把结果封装回 ToolOutput。
  主循环仍是未改写的 MultiStepAgent.run / _run_stream 与 ToolCallingAgent._step_stream。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Generator

from smolagents import Tool, ToolCallingAgent
from smolagents.agents import ToolOutput
from smolagents.memory import ActionStep, TaskStep, ToolCall as SmolToolCall
from smolagents.models import ChatMessage, parse_json_if_needed
from smolagents.monitoring import LogLevel, Timing

from .gate import TOOL_SCHEMAS
from .harness import ApprovalRequired, GuardedHarness, RunStopped, format_observation
from .models import RunState

WORKSPACE_TOOL_NAMES = (
    "list_files",
    "search_code",
    "read_file",
    "write_file",
    "apply_patch",
    "run_tests",
    "run_command",
)

TOOL_DESCRIPTIONS = {
    "list_files": "列出工作区内目录的文件（自动忽略敏感文件与内部目录）。",
    "search_code": "在工作区非敏感文本文件中搜索字面量字符串。",
    "read_file": "读取工作区内非敏感文本文件的内容。",
    "write_file": "写入工作区文件；所有写入（含 artifacts 产物目录）都需人工审批后才落盘。",
    "apply_patch": "对指定文件执行唯一文本块的 search/replace 补丁；源码补丁需人工审批，批准后执行一次。",
    "run_tests": "运行 pytest 测试并记录当前源码摘要的测试证据；scope 取 all、target、boundary 或 regression。",
    "run_command": "运行受严格约束的 python -m pytest 命令；必须经人工审批。",
    "final_answer": "在交付物、源码改动与当前版本测试证据齐备后提交最终答案；契约不满足会被拒绝并继续循环。",
}

FIELD_DESCRIPTIONS = {
    "directory": "工作区内相对目录，默认 .",
    "limit": "返回条数上限",
    "query": "要搜索的字面量文本",
    "path": "工作区内相对文件路径",
    "start_line": "起始行号（从 1 开始）",
    "end_line": "结束行号（含）",
    "content": "完整文本内容",
    "overwrite": "目标已存在时是否覆盖",
    "search": "被替换的唯一原文本块",
    "replace": "替换后的文本块",
    "scope": "测试范围：all、target、boundary 或 regression",
    "timeout": "命令超时秒数",
    "command": "参数数组，仅允许 python -m pytest [-q] [tests/ 下目标]",
    "cwd": "工作区内相对工作目录",
    "answer": "最终答案说明",
}


class GuardedTool(Tool):
    skip_forward_signature_validation = True

    def __init__(self, harness: GuardedHarness, name: str):
        schema = TOOL_SCHEMAS[name]
        required = set(schema.get("required", []))
        inputs = {}
        for key, spec in schema["properties"].items():
            item = deepcopy(spec)
            item["description"] = FIELD_DESCRIPTIONS.get(key, key)
            if key not in required:
                item["nullable"] = True
            inputs[key] = item

        self.harness = harness
        self.name = name
        self.description = TOOL_DESCRIPTIONS[name]
        self.inputs = inputs
        self.output_type = "string"
        super().__init__()

    def forward(self, **kwargs: Any) -> str:
        obs = self.harness.call_tool(self.name, kwargs)
        return format_observation(obs)


def build_guarded_tools(harness: GuardedHarness) -> list[Tool]:
    names = (*WORKSPACE_TOOL_NAMES, "final_answer")
    return [GuardedTool(harness, name) for name in names]


class GuardedToolCallingAgent(ToolCallingAgent):
    """保留 smolagents 主循环，串行分发工具并传递原始 ChatMessageToolCall.id。"""

    def __init__(self, harness: GuardedHarness, model: Any, **kwargs: Any):
        self.harness = harness
        kwargs.setdefault("max_tool_threads", 1)
        super().__init__(tools=build_guarded_tools(harness), model=model, **kwargs)

    def process_tool_calls(
        self,
        chat_message: ChatMessage,
        memory_step: ActionStep,
    ) -> Generator[Any, None, None]:
        raw_calls = chat_message.tool_calls or []
        has_final = any(call.function.name == "final_answer" for call in raw_calls)
        mixed_final = has_final and len(raw_calls) > 1

        memory_step.tool_calls = []
        memory_step.observations = ""

        for chat_call in raw_calls:
            arguments = parse_json_if_needed(chat_call.function.arguments)
            smol_call = SmolToolCall(
                name=chat_call.function.name,
                arguments=arguments,
                id=chat_call.id,
            )
            memory_step.tool_calls.append(smol_call)
            yield smol_call

            try:
                if mixed_final and smol_call.name == "final_answer":
                    obs = self.harness.reject_mixed_final(smol_call.id, arguments)
                else:
                    obs = self.harness.call_tool(smol_call.name, arguments, tool_call_id=smol_call.id)
            except (ApprovalRequired, RunStopped) as exc:
                note = f"Run paused/stopped: {exc}"
                memory_step.observations = f"{memory_step.observations}\n{note}".strip()
                raise

            is_final = smol_call.name == "final_answer" and obs.ok
            observation_text = format_observation(obs)
            memory_step.observations = f"{memory_step.observations}\n{observation_text}".strip()
            yield ToolOutput(
                id=smol_call.id,
                output=obs.output if is_final else observation_text,
                is_final_answer=is_final,
                observation=observation_text,
                tool_call=smol_call,
            )


def restore_agent_memory(agent: ToolCallingAgent, state: RunState) -> None:
    """用持久化的 model_history 重建公开 memory.steps，供 agent.run(reset=False) 继续对话。"""
    agent.memory.reset()
    agent.memory.steps.append(TaskStep(task=state.task, task_images=None))
    for index, item in enumerate(state.model_history, start=1):
        tool_calls = [
            SmolToolCall(name=tc["name"], arguments=tc["arguments"], id=tc["id"])
            for tc in (item.get("tool_calls") or [])
        ]
        agent.memory.steps.append(
            ActionStep(
                step_number=index,
                timing=Timing(start_time=state.updated_at),
                tool_calls=tool_calls or None,
                model_output=item.get("model_output"),
                observations=item.get("observations") or "",
                is_final_answer=bool(item.get("is_final_answer", False)),
            )
        )


def build_guarded_agent(harness: GuardedHarness, model: Any, **kwargs: Any) -> ToolCallingAgent:
    """装配公开 ToolCallingAgent 循环、GuardedTool 与 step_callbacks。"""
    kwargs.setdefault("verbosity_level", LogLevel.ERROR)
    return GuardedToolCallingAgent(harness, model, **kwargs)
