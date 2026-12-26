import shutil
from pathlib import Path

import pytest
from llama_index.core.schema import NodeWithScore, TextNode

from src.llm import validate_citations
from src.pipeline import BM25Index, chunk_documents, load_documents, rrf_fuse, update_corpus_to_20


def test_chunk_documents_keeps_sources_and_stable_ids():
    corpus = Path(__file__).resolve().parents[1] / "initial_corpus"
    nodes = chunk_documents(load_documents(corpus))
    assert len(nodes) >= 10
    assert all(node.metadata["file_path"] and node.metadata["heading"] for node in nodes)
    assert len({node.node_id for node in nodes}) == len(nodes)


def test_bm25_retrieves_expected_rule_and_persists(tmp_path):
    nodes = [
        TextNode(text="管理后台登录会话有效期为 30 分钟。", metadata={"file_path": "rules.md"}),
        TextNode(text="支付会话有效期为 5 分钟。", metadata={"file_path": "payment.md"}),
        TextNode(text="仓库目录结构与打包配置说明。", metadata={"file_path": "layout.md"}),
        TextNode(text="部署回滚步骤与负责人名单。", metadata={"file_path": "deploy.md"}),
    ]
    bm25 = BM25Index(nodes)
    assert bm25.retrieve("登录会话有效期", top_k=1)[0].node.metadata["file_path"] == "rules.md"
    bm25.save(tmp_path / "bm25.pkl")
    loaded = BM25Index.load(tmp_path / "bm25.pkl")
    assert loaded.retrieve("支付会话有效期", top_k=1)[0].node.metadata["file_path"] == "payment.md"


def test_rrf_fuses_by_rank_and_deduplicates():
    a, b, c = TextNode(text="a", id_="a"), TextNode(text="b", id_="b"), TextNode(text="c", id_="c")
    left = [NodeWithScore(node=a, score=0.9), NodeWithScore(node=b, score=0.8)]
    right = [NodeWithScore(node=b, score=20), NodeWithScore(node=c, score=10)]
    fused = rrf_fuse([left, right], top_k=3)
    assert fused[0].node.node_id == "b"
    assert len(fused) == 3


def test_update_corpus_to_20_changes_login_only_terms(tmp_path):
    corpus = Path(__file__).resolve().parents[1] / "initial_corpus"
    target = tmp_path / "corpus"
    shutil.copytree(corpus, target)
    changed = update_corpus_to_20(target)
    assert "docs/session-rules.md" in changed
    rules = (target / "docs/session-rules.md").read_text(encoding="utf-8")
    assert "20 分钟" in rules and "30 分钟" not in rules
    assert "5 分钟" in (target / "docs/payment-session.md").read_text(encoding="utf-8")


def test_validate_citations_rejects_missing_or_out_of_range():
    assert validate_citations("有效期 20 分钟 [2]。", 3) == [2]
    with pytest.raises(ValueError):
        validate_citations("有效期 20 分钟 [4]。", 3)
    with pytest.raises(ValueError):
        validate_citations("没有引用。", 3)
