"""Agent 基类：load prompt -> （可选）调工具 -> structured call -> validate -> AgentMessage。

Hybrid function calling：LLM 决定"调哪个工具"，但 as_of / code 由代码绑定注入，
工具结果里的证据 metadata 由代码组装（LLM 编不出来）。
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod

from pydantic import BaseModel

from contracts.argdoc import Claim, Evidence
from contracts.message import AgentMessage
from contracts.tool import ToolSpec
from llm.client import complete_with_tools, prompt_hash, render
from llm.structured import StructuredOutputError, complete_json, extract_json


class BoundTool:
    """绑定 as_of 的工具：LLM 只见 schema（不含 as_of），执行时代码注入固定参数。

    fn 是闭包，把 ctx 里的 as_of / code 等固定参数包进去；LLM 只能传 schema 里列出的参数。
    to_evidence(data) 从工具返回值里提取 Evidence（供代码组装证据，LLM 编不出来）。
    """

    def __init__(self, name: str, description: str, params_schema: dict,
                 returns: str, fn, to_evidence=None):
        self.spec = ToolSpec(name=name, description=description,
                             params_schema=params_schema, returns=returns)
        self.fn = fn
        self.to_evidence = to_evidence

    def call(self, args: dict):
        return self.fn(**args)

    def evidence(self, data) -> list[Evidence]:
        if self.to_evidence is None:
            return []
        return list(self.to_evidence(data) or [])


class BaseAgent(ABC):
    name: str = "base"
    prompt_name: str = "base"
    schema: type[BaseModel] = BaseModel       # 子类必须覆盖
    MAX_TOOL_ROUNDS: int = 4                  # 最多几轮工具调用

    @abstractmethod
    def build_vars(self, ctx: dict) -> dict:
        """把上下文变成 prompt 变量。"""

    @abstractmethod
    def parse(self, payload: BaseModel, ctx: dict) -> list[Claim]:
        """把结构化输出变成 claim 列表。"""

    def tools(self, ctx: dict) -> list[BoundTool]:
        """返回该分析师可调用的工具（as_of 已由代码绑定）。默认无工具。"""
        return []

    def _exec_tool(self, tc: dict, tools: list[BoundTool]) -> dict:
        name = tc["function"]["name"]
        try:
            args = json.loads(tc["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            return {"ok": False, "error": "工具参数不是合法 JSON"}
        for t in tools:
            if t.spec.name == name:
                try:
                    return {"ok": True, "data": t.call(args)}
                except Exception as e:               # noqa: BLE001
                    return {"ok": False, "error": f"{type(e).__name__}: {e}"}
        return {"ok": False, "error": f"未知工具：{name}"}

    def _run_with_tools(self, ctx: dict, tools: list[BoundTool]) -> tuple[BaseModel, list[Evidence]]:
        """工具调用循环：reason → call → result → ... → 最终结构化 JSON。

        返回 (payload, 证据列表)。证据由代码从工具返回值里提取，LLM 编不出来。
        """
        by_name = {t.spec.name: t for t in tools}
        messages = [{"role": "user",
                     "content": render(self.prompt_name, **self.build_vars(ctx))}]
        collected: list[Evidence] = []
        raw = ""
        for _ in range(self.MAX_TOOL_ROUNDS):
            msg = complete_with_tools(self.prompt_name, messages, [t.spec for t in tools])
            tcs = msg.get("tool_calls") or []
            if not tcs:
                raw = msg.get("content") or ""
                break
            messages.append({"role": "assistant", "content": msg.get("content"),
                             "tool_calls": tcs})
            for tc in tcs:
                result = self._exec_tool(tc, tools)
                if result.get("ok"):
                    tool = by_name.get(tc["function"]["name"])
                    if tool is not None:
                        collected.extend(tool.evidence(result.get("data")))
                messages.append({"role": "tool", "tool_call_id": tc["id"],
                                 "content": json.dumps(result, ensure_ascii=False,
                                                       default=str)})
        if not raw:
            raise StructuredOutputError(
                f"{self.prompt_name} 工具轮次用尽仍未产出最终 JSON")
        try:
            return self.schema.model_validate(extract_json(raw)), collected
        except Exception as e:                       # noqa: BLE001
            raise StructuredOutputError(f"{self.prompt_name} 最终输出解析失败：{e}")

    def run(self, ctx: dict) -> AgentMessage:
        tools = self.tools(ctx)
        collected: list[Evidence] = []
        if tools:
            payload, collected = self._run_with_tools(ctx, tools)
        else:
            payload = complete_json(self.prompt_name, self.schema, **self.build_vars(ctx))

        # 工具结果里收集到的证据 id 就是 claim 可引用的范围（证据由代码注入）
        evidence_used = [e.id for e in collected] or ctx.get("evidence_ids", [])

        msg = AgentMessage(
            sender=self.name, role="analyst",
            task=ctx.get("task", "stock_outlook"),
            code=ctx.get("code"), as_of=ctx["as_of"],
            claims=self.parse(payload, ctx),
            evidence_used=evidence_used,
            evidence=collected,
            meta={"prompt_hash": prompt_hash(self.prompt_name)},
        )
        msg.drop_hallucinated()
        return msg
