"""smolagents 适配层：工具调用交给 harness 治理，循环仍由 smolagents 负责。

审批调用会抛出 ``ApprovalRequired``，步回调让 ``agent.run`` 在步边界停止。
宿主用 ``harness.decide`` 执行审批决定；调用执行后 workspace 已更新，但
smolagents 的对话内存不跨暂停保留，需要重新创建 agent 继续剩余任务。
"""

from __future__ import annotations

from typing import Any

from .harness import ApprovalRequired, GuardedHarness
from .models import Observation, TaskStatus


def _text(outcome: Observation) -> str:
    if outcome.ok:
        return outcome.output
    return f"{outcome.blocked or 'error'}: {outcome.error}"


def build_guarded_tools(harness: GuardedHarness):
    try:
        from smolagents import tool
    except ImportError as exc:
        raise RuntimeError("smolagents is not installed; install it to use this adapter") from exc

    @tool
    def list_files(directory: str = ".") -> str:
        """List files under a directory inside the workspace.

        Args:
            directory: Relative directory inside the workspace.
        """
        return _text(harness.request_tool("list_files", {"directory": directory}))

    @tool
    def search_code(query: str, directory: str = ".") -> str:
        """Search for a literal string in workspace files.

        Args:
            query: Literal text to search.
            directory: Relative directory to search.
        """
        return _text(harness.request_tool("search_code", {"query": query, "directory": directory}))

    @tool
    def read_file(path: str) -> str:
        """Read a text file inside the workspace.

        Args:
            path: Relative file path.
        """
        return _text(harness.request_tool("read_file", {"path": path}))

    @tool
    def write_file(path: str, content: str, overwrite: bool = False) -> str:
        """Write a file. Source writes may require human approval.

        Args:
            path: Relative file path.
            content: Text to write.
            overwrite: Whether an existing file may be replaced.
        """
        arguments = {"path": path, "content": content, "overwrite": overwrite}
        return _text(harness.request_tool("write_file", arguments))

    @tool
    def apply_patch(path: str, search: str, replace: str) -> str:
        """Apply a unique search/replace patch. Source patches require approval.

        Args:
            path: Relative file path.
            search: Exact unique text to replace.
            replace: Replacement text.
        """
        arguments = {"path": path, "search": search, "replace": replace}
        return _text(harness.request_tool("apply_patch", arguments))

    @tool
    def run_tests(scope: str = "all") -> str:
        """Run pytest and record test evidence for the current source digest.

        Args:
            scope: Pytest -k expression, or "all".
        """
        return _text(harness.request_tool("run_tests", {"scope": scope}))

    @tool
    def run_command(command: str, cwd: str = ".") -> str:
        """Run a whitelisted command; requires human approval.

        Args:
            command: Command line split on whitespace.
            cwd: Relative working directory.
        """
        arguments = {"command": command.split(), "cwd": cwd}
        return _text(harness.request_tool("run_command", arguments))

    return [list_files, search_code, read_file, write_file, apply_patch, run_tests, run_command]


def build_guarded_agent(harness: GuardedHarness, model: Any, **kwargs: Any):
    """构建受治理的 smolagents ToolCallingAgent。

    步回调在工具调用后检查审批状态：需要人工决定时直接抛出
    ``ApprovalRequired``，避免模型继续跑到「完成」而 harness 仍停在等待审批。
    """

    def stop_on_approval(step: Any, agent: Any) -> None:
        state = harness.state
        if state is not None and state.status is TaskStatus.WAITING_APPROVAL:
            raise ApprovalRequired(state.pending_approval_token, state.pending_tool_call)

    callbacks = list(kwargs.pop("step_callbacks", []))
    callbacks.append(stop_on_approval)
    kwargs.setdefault("max_tool_threads", 1)
    try:
        from smolagents import ToolCallingAgent
    except ImportError as exc:
        raise RuntimeError("smolagents is not installed") from exc
    return ToolCallingAgent(
        tools=build_guarded_tools(harness),
        model=model,
        step_callbacks=callbacks,
        **kwargs,
    )
