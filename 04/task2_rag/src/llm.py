"""把 RRF 混合检索的证据交给真实 DeepSeek 模型回答。"""

from __future__ import annotations

import os
import re
from typing import List, Sequence

from llama_index.core.schema import NodeWithScore
from openai import OpenAI

from .pipeline import evidence_label


def ask_with_evidence(question: str, hits: Sequence[NodeWithScore], model: str = "deepseek-chat") -> dict:
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("DEEPSEEK_API_KEY is required for the real model step")
    if not hits:
        return {"answer": "混合检索没有召回到证据，无法回答。", "citations": [], "usage": None}
    context = "\n\n".join(f"[{i}] {evidence_label(hit)}\n{hit.node.text}" for i, hit in enumerate(hits, 1))
    client = OpenAI(api_key=api_key, base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"), timeout=60)
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        max_tokens=500,
        messages=[
            {
                "role": "system",
                "content": "你只能根据给定证据回答。每个关键事实后用 [n] 引用对应证据编号；证据不足就明确说证据不足，不要编造。回答控制在 200 字以内。",
            },
            {"role": "user", "content": f"问题：{question}\n\n证据：\n{context}"},
        ],
    )
    answer = response.choices[0].message.content or ""
    citations = []
    for i, hit in enumerate(hits, 1):
        if re.search(rf"\[{i}\]", answer):
            citations.append({"index": i, "source": evidence_label(hit), "file": hit.node.metadata["file_path"], "heading": hit.node.metadata["heading"]})
    usage = response.usage.model_dump() if response.usage else None
    return {"answer": answer, "citations": citations, "usage": usage, "model_returned": response.model}


def validate_citations(answer: str, count: int) -> List[int]:
    numbers = [int(value) for value in re.findall(r"\[(\d+)\]", answer)]
    if not numbers or any(n < 1 or n > count for n in numbers):
        raise ValueError(f"invalid citations: {numbers}, evidence_count={count}")
    return sorted(set(numbers))
