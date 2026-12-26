"""同一批节点建立向量索引与 BM25 索引、持久化与 RRF 融合。"""

from __future__ import annotations

import hashlib
import json
import pickle
import re
import shutil
from pathlib import Path
from typing import Iterable, List, Sequence

import jieba
from llama_index.core import Document, Settings, StorageContext, VectorStoreIndex, load_index_from_storage
from llama_index.core.node_parser import MarkdownNodeParser, SentenceSplitter
from llama_index.core.schema import NodeWithScore, TextNode
from llama_index.core.vector_stores import SimpleVectorStore
from rank_bm25 import BM25Okapi

from .embeddings import EMBED_MODEL, BGESmallZhEmbedding

BM25_FILE = "bm25.pkl"
MANIFEST_FILE = "manifest.json"
jieba.setLogLevel(60)


def tokenize(text: str) -> List[str]:
    return [token for token in jieba.lcut(text.lower()) if token.strip()]


def _front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
    if end is None:
        return {}, text
    meta = {}
    for line in lines[1:end]:
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    return meta, "\n".join(lines[end + 1 :]).lstrip("\n")


def load_documents(corpus: Path) -> List[Document]:
    docs = []
    for path in sorted(corpus.rglob("*")):
        if not path.is_file() or path.suffix not in {".md", ".py", ".csv"}:
            continue
        raw = path.read_text(encoding="utf-8")
        meta, body = _front_matter(raw) if path.suffix == ".md" else ({}, raw)
        rel = path.relative_to(corpus).as_posix()
        doc_type = "code" if path.suffix == ".py" else ("table" if path.suffix == ".csv" else "doc")
        docs.append(Document(text=body, metadata={"file_path": rel, "doc_type": doc_type, "source": path.suffix[1:], **meta}))
    return docs


def chunk_documents(docs: Sequence[Document], chunk_size: int = 384, overlap: int = 32) -> List[TextNode]:
    md_parser = MarkdownNodeParser()
    splitter = SentenceSplitter(chunk_size=chunk_size, chunk_overlap=overlap)
    nodes: List[TextNode] = []
    for doc in docs:
        parts = [doc] if doc.metadata["doc_type"] == "code" else [
            sub for part in md_parser.get_nodes_from_documents([doc]) for sub in (splitter.get_nodes_from_documents([part]) or [part])
        ]
        for index, part in enumerate(parts):
            text = part.text.strip()
            if not text:
                continue
            first_line = text.splitlines()[0]
            match = re.match(r"^#{1,6}\s+(.*)$", first_line)
            heading = match.group(1).strip() if match else "(正文)" if doc.metadata["doc_type"] != "code" else "(源码文件)"
            digest = hashlib.sha256(f"{doc.metadata['file_path']}:{index}:{text}".encode("utf-8")).hexdigest()[:16]
            nodes.append(TextNode(
                id_=digest,
                text=text,
                metadata={**doc.metadata, "heading": heading, "chunk_index": index},
            ))
    return nodes


class BM25Index:
    def __init__(self, nodes: Sequence[TextNode]):
        self.nodes = list(nodes)
        self.bm25 = BM25Okapi([tokenize(node.text) for node in self.nodes])

    def retrieve(self, query: str, top_k: int = 5) -> List[NodeWithScore]:
        scores = self.bm25.get_scores(tokenize(query))
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]
        return [NodeWithScore(node=self.nodes[i], score=float(scores[i])) for i in order]

    def save(self, path: Path) -> None:
        path.write_bytes(pickle.dumps(self.nodes))

    @classmethod
    def load(cls, path: Path) -> "BM25Index":
        return cls(pickle.loads(path.read_bytes()))


def rrf_fuse(lists: Iterable[Sequence[NodeWithScore]], top_k: int = 5, k: int = 60, weights: Sequence[float] | None = None) -> List[NodeWithScore]:
    sequences = list(lists)
    weights = list(weights) if weights is not None else [1.0] * len(sequences)
    scores: dict[str, float] = {}
    nodes: dict[str, TextNode] = {}
    for weight, items in zip(weights, sequences):
        for rank, item in enumerate(items, 1):
            key = item.node.node_id
            scores[key] = scores.get(key, 0.0) + weight / (k + rank)
            nodes.setdefault(key, item.node)
    best = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))[:top_k]
    return [NodeWithScore(node=nodes[key], score=value) for key, value in best]


def build_indexes(corpus: Path, store: Path) -> tuple[VectorStoreIndex, BM25Index, List[TextNode], dict]:
    docs = load_documents(corpus)
    nodes = chunk_documents(docs)
    embed = BGESmallZhEmbedding()
    Settings.embed_model = embed
    if store.exists():
        shutil.rmtree(store)
    store.mkdir(parents=True, exist_ok=True)
    vector_store = SimpleVectorStore()
    index = VectorStoreIndex(
        nodes,
        storage_context=StorageContext.from_defaults(vector_store=vector_store),
        embed_model=embed,
        show_progress=False,
    )
    index.storage_context.persist(str(store))
    bm25 = BM25Index(nodes)
    bm25.save(store / BM25_FILE)

    corpus_hashes = {
        p.relative_to(corpus).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(corpus.rglob("*")) if p.is_file()
    }
    manifest = {
        "embedding_model": EMBED_MODEL,
        "embedding_dim": 512,
        "documents": len(docs),
        "nodes": len(nodes),
        "corpus_hashes": corpus_hashes,
        "node_ids": [node.node_id for node in nodes],
        "sample": {
            "text": nodes[0].text[:240],
            "source": nodes[0].metadata["file_path"],
            "heading": nodes[0].metadata["heading"],
            "node_id": nodes[0].node_id,
        },
    }
    (store / MANIFEST_FILE).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return index, bm25, nodes, manifest


def load_indexes(store: Path) -> tuple[VectorStoreIndex, BM25Index]:
    embed = BGESmallZhEmbedding()
    Settings.embed_model = embed
    ctx = StorageContext.from_defaults(persist_dir=str(store))
    index = load_index_from_storage(ctx, embed_model=embed)
    return index, BM25Index.load(store / BM25_FILE)


def retrieve_three(index: VectorStoreIndex, bm25: BM25Index, query: str, top_k: int = 5) -> dict[str, List[NodeWithScore]]:
    vector_hits = index.as_retriever(similarity_top_k=top_k).retrieve(query)
    bm25_hits = bm25.retrieve(query, top_k=top_k)
    candidate_vector = index.as_retriever(similarity_top_k=20).retrieve(query)
    candidate_bm25 = bm25.retrieve(query, top_k=20)
    hybrid_hits = rrf_fuse([candidate_vector, candidate_bm25], top_k=top_k, weights=[0.7, 0.3])
    return {"vector": vector_hits, "bm25": bm25_hits, "hybrid": hybrid_hits}


def evidence_label(hit: NodeWithScore) -> str:
    return f"{hit.node.metadata['file_path']} § {hit.node.metadata['heading']}"


def format_evidence(hits: Sequence[NodeWithScore]) -> str:
    return "\n\n".join(f"[{i}] {evidence_label(hit)}\n{hit.node.text}" for i, hit in enumerate(hits, 1))


def update_corpus_to_20(corpus: Path) -> List[str]:
    changed = []
    for path in sorted(corpus.rglob("*")):
        if not path.is_file() or path.suffix not in {".md", ".py", ".csv"}:
            continue
        before = path.read_text(encoding="utf-8")
        after = before.replace("30 分钟", "20 分钟").replace("30分钟", "20分钟").replace("30 * 60", "20 * 60")
        if after != before:
            path.write_text(after, encoding="utf-8")
            changed.append(path.relative_to(corpus).as_posix())
    return changed
