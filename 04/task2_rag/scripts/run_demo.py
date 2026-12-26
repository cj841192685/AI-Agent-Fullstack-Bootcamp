"""作业四第二题端到端演示：建库、三路对比、真实模型回答、更新后重建。"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HW = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HW / "scripts"))

from src.llm import ask_with_evidence, validate_citations  # noqa: E402
from src.pipeline import (  # noqa: E402
    build_indexes,
    evidence_label,
    load_indexes,
    retrieve_three,
    update_corpus_to_20,
)
from render_terminal import render_terminal  # noqa: E402

QUERY = "登录会话的有效期是多少分钟？"
CORPUS = ROOT / "corpus"
INITIAL = ROOT / "initial_corpus"
STORE = ROOT / "storage"
OUT = HW / "artifacts" / "task2"


def hits_lines(label: str, hits) -> list[str]:
    lines = [f"{label}（前 {len(hits)} 条）"]
    for i, hit in enumerate(hits, 1):
        snippet = " ".join(hit.node.text.split())[:70]
        lines.append(f"  [{i}] score={hit.score:.4f}  {evidence_label(hit)}  {snippet}")
    return lines


def main() -> None:
    for target in (CORPUS, STORE, OUT):
        if target.exists():
            shutil.rmtree(target)
    shutil.copytree(INITIAL, CORPUS)
    OUT.mkdir(parents=True)

    # 1. 建库：同一批节点建立向量索引与 BM25，保存后重新从磁盘加载。
    vector_index, bm25, initial_nodes, manifest = build_indexes(CORPUS, STORE)
    loaded_index, loaded_bm25 = load_indexes(STORE)
    assert len(loaded_bm25.nodes) == manifest["nodes"]
    assert (STORE / "default__vector_store.json").exists() and (STORE / "bm25.pkl").exists()

    initial_text = "\n".join([
        f"$ build_indexes(corpus={CORPUS.name}, store={STORE.name})",
        f"Embedding 模型：{manifest['embedding_model']} · 真实向量维度 = {manifest['embedding_dim']}",
        f"读取文档数 = {manifest['documents']} · 分块节点数 = {manifest['nodes']}",
        f"已保存文件：default__vector_store.json ({(STORE / 'default__vector_store.json').stat().st_size} bytes)、bm25.pkl ({(STORE / 'bm25.pkl').stat().st_size} bytes)",
        f"重新从磁盘 load_indexes 成功：BM25 节点数 = {len(loaded_bm25.nodes)}",
        "",
        "带来源的分块样例：",
        f"  node_id = {manifest['sample']['node_id']}",
        f"  来源 = {manifest['sample']['source']} § {manifest['sample']['heading']}",
        f"  正文 = {manifest['sample']['text']}",
        "",
        "两路索引基于同一批节点：BM25 节点数 = 向量索引节点数 = " + str(manifest["nodes"]),
    ])
    (OUT / "01_build.log.txt").write_text(initial_text, encoding="utf-8")
    render_terminal(OUT / "01_建库结果.png", "作业四 第二题 · 1. 建库结果（真实 BGE Embedding）", initial_text)

    # 2. 三路查询对比与真实模型回答。
    three_before = retrieve_three(loaded_index, loaded_bm25, QUERY, top_k=5)
    answer_before = ask_with_evidence(QUERY, three_before["hybrid"])
    nums_before = validate_citations(answer_before["answer"], len(three_before["hybrid"]))
    assert "30 分钟" in answer_before["answer"], answer_before["answer"]

    text2_parts = [
        f"$ 查询：{QUERY}（每路 top 5）",
        *hits_lines("向量检索", three_before["vector"]),
        "",
        *hits_lines("BM25 关键词检索", three_before["bm25"]),
        "",
        *hits_lines("RRF 混合检索（BGE 权重 0.7 / BM25 权重 0.3）", three_before["hybrid"]),
        "",
        "$ 将 RRF 前 5 条证据交给真实模型生成带来源的回答",
        answer_before["answer"],
        f"模型返回标识：{answer_before.get('model_returned')} · usage = {json.dumps(answer_before['usage'], ensure_ascii=False)}",
        f"引用编号校验通过：{nums_before}",
    ]
    text2 = "\n".join(text2_parts)
    (OUT / "02_compare.log.txt").write_text(text2, encoding="utf-8")
    render_terminal(OUT / "02_查询对比与回答.png", "作业四 第二题 · 2. 三路查询对比与真实模型回答", text2)

    # 3. 更新资料为 20 分钟，重建两路索引并验证旧分块退出。
    old_stale_ids = {node.node_id for node in initial_nodes if "30 分钟" in node.text}
    changed = update_corpus_to_20(CORPUS)
    assert "docs/session-rules.md" in changed

    build_indexes(CORPUS, STORE)
    new_index, new_bm25 = load_indexes(STORE)
    new_nodes = new_bm25.nodes
    new_ids = {node.node_id for node in new_nodes}
    docstore_raw = (STORE / "docstore.json").read_text(encoding="utf-8")
    stale_checks = {
        "old_30min_node_ids_absent": not (old_stale_ids & new_ids),
        "bm25_nodes_have_no_30min": all("30 分钟" not in node.text for node in new_nodes),
        "vector_docstore_has_no_30min": "30 分钟" not in docstore_raw,
        "manifest_matches_new_corpus": False,
    }
    # 重新比较 corpus 文件哈希，证明 manifest 与当前资料一致。
    current_manifest = json.loads((STORE / "manifest.json").read_text(encoding="utf-8"))
    import hashlib

    stale_checks["manifest_matches_new_corpus"] = all(
        hashlib.sha256((CORPUS / rel).read_bytes()).hexdigest() == digest
        for rel, digest in current_manifest["corpus_hashes"].items()
    )
    assert all(stale_checks.values()), stale_checks

    three_after = retrieve_three(new_index, new_bm25, QUERY, top_k=5)
    answer_after = ask_with_evidence(QUERY, three_after["hybrid"])
    nums_after = validate_citations(answer_after["answer"], len(three_after["hybrid"]))
    assert "20 分钟" in answer_after["answer"], answer_after["answer"]
    cited_files = {c["file"] for c in answer_after["citations"]}
    assert cited_files and any("20 分钟" in (CORPUS / rel).read_text(encoding="utf-8") for rel in cited_files)

    text3 = "\n".join([
        "$ 将资料中的 30 分钟改为 20 分钟，重建向量与 BM25 两路索引",
        f"实际修改文件：{json.dumps(changed, ensure_ascii=False)}",
        "旧分块退出当前检索验证（均来自重建后的落盘文件）：",
        *[f"  ✓ {key} = {value}" for key, value in stale_checks.items()],
        "",
        f"$ 重新查询：{QUERY}",
        *hits_lines("更新后 RRF 混合检索前 5 条", three_after["hybrid"]),
        "",
        "更新前回答：",
        answer_before["answer"],
        "",
        "更新后真实模型回答：",
        answer_after["answer"],
        f"新引用来源：{json.dumps(answer_after['citations'], ensure_ascii=False)}",
        f"模型返回标识：{answer_after.get('model_returned')} · usage = {json.dumps(answer_after['usage'], ensure_ascii=False)}",
        f"引用编号校验通过：{nums_after}",
    ])
    (OUT / "03_update.log.txt").write_text(text3, encoding="utf-8")
    render_terminal(OUT / "03_更新后的回答.png", "作业四 第二题 · 3. 更新为 20 分钟后的重建与回答", text3)

    summary = {
        "embedding": {"model": manifest["embedding_model"], "dim": 512, "real_embedding": True},
        "initial": {"manifest": manifest, "three": {k: [evidence_label(h) for h in v] for k, v in three_before.items()}, "llm": answer_before},
        "changed_files": changed,
        "stale_checks": stale_checks,
        "after": {"manifest": current_manifest, "three": {k: [evidence_label(h) for h in v] for k, v in three_after.items()}, "llm": answer_after},
        "screenshots": [
            "artifacts/task2/01_建库结果.png",
            "artifacts/task2/02_查询对比与回答.png",
            "artifacts/task2/03_更新后的回答.png",
        ],
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("task2 demo OK")
    print("answer before:", answer_before["answer"])
    print("answer after:", answer_after["answer"])


if __name__ == "__main__":
    main()
