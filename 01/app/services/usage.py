from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from typing import Any

import aiosqlite

from app.config import GatewayConfig

_USAGE_COLUMNS = (
    "request_id",
    "api_key_hash",
    "endpoint",
    "requested_model",
    "provider",
    "upstream_model",
    "stream",
    "status",
    "status_code",
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "reasoning_tokens",
    "cost_usd",
    "latency_ms",
    "first_token_ms",
    "retries",
    "fallbacks",
    "error_type",
    "error_message",
    "prompt_id",
    "prompt_version",
    "metadata_json",
)


class UsageStatus(str, Enum):
    SUCCESS = "success"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int | None
    output_tokens: int | None
    cached_tokens: int | None
    reasoning_tokens: int | None


@dataclass
class UsageEvent:
    request_id: str
    api_key_hash: str
    endpoint: str
    requested_model: str
    provider: str | None = None
    upstream_model: str | None = None
    stream: bool = False
    status: UsageStatus = UsageStatus.SUCCESS
    status_code: int = 200
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    reasoning_tokens: int | None = None
    cost_usd: float | None = None
    latency_ms: float = 0
    first_token_ms: float | None = None
    retries: int = 0
    fallbacks: int = 0
    error_type: str | None = None
    error_message: str | None = None
    prompt_id: str | None = None
    prompt_version: int | None = None
    metadata: dict[str, Any] | None = None


class UsageRepository:
    def __init__(self, database_path: str, config: GatewayConfig) -> None:
        self.database_path = database_path
        self.config = config

    async def initialize(self) -> None:
        async with aiosqlite.connect(self.database_path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS usage_events (
                    request_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    api_key_hash TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    requested_model TEXT NOT NULL,
                    provider TEXT,
                    upstream_model TEXT,
                    stream INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    input_tokens INTEGER,
                    output_tokens INTEGER,
                    cached_tokens INTEGER,
                    reasoning_tokens INTEGER,
                    cost_usd REAL,
                    latency_ms REAL NOT NULL,
                    first_token_ms REAL,
                    retries INTEGER NOT NULL,
                    fallbacks INTEGER NOT NULL,
                    error_type TEXT,
                    error_message TEXT,
                    prompt_id TEXT,
                    prompt_version INTEGER,
                    metadata_json TEXT
                )
                """
            )
            cursor = await db.execute("PRAGMA table_info(usage_events)")
            columns = {row[1] for row in await cursor.fetchall()}
            if "reasoning_tokens" not in columns:
                await db.execute("ALTER TABLE usage_events ADD COLUMN reasoning_tokens INTEGER")
            await db.execute("CREATE INDEX IF NOT EXISTS idx_usage_created ON usage_events(created_at)")
            await db.execute("CREATE INDEX IF NOT EXISTS idx_usage_model ON usage_events(requested_model)")
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS stream_checkpoints (
                    request_id TEXT PRIMARY KEY,
                    api TEXT NOT NULL,
                    model TEXT NOT NULL,
                    status TEXT NOT NULL,
                    content TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await db.commit()

    def calculate_cost(
        self, model: str, input_tokens: int, output_tokens: int, cached_tokens: int | None = None
    ) -> float | None:
        price = self.config.pricing.get(model)
        if price is None:
            return None
        cached = cached_tokens or 0
        fresh_input = max(0, input_tokens - cached)
        cached_rate = price.cached_input_per_million
        cost = fresh_input * price.input_per_million / 1_000_000
        cost += (
            cached * (cached_rate if cached_rate is not None else price.input_per_million) / 1_000_000
        )
        cost += output_tokens * price.output_per_million / 1_000_000
        return round(cost, 10)

    async def record(self, event: UsageEvent) -> None:
        values = asdict(event)
        values["stream"] = int(values["stream"])
        values["status"] = UsageStatus(values["status"]).value
        metadata = values.pop("metadata")
        values["metadata_json"] = json.dumps(metadata, ensure_ascii=False) if metadata else None
        values["created_at"] = datetime.now(timezone.utc).isoformat()
        columns = ("request_id", "created_at", *_USAGE_COLUMNS[1:])
        placeholders = ", ".join("?" for _ in columns)
        sql = f"INSERT OR REPLACE INTO usage_events ({', '.join(columns)}) VALUES ({placeholders})"
        async with aiosqlite.connect(self.database_path) as db:
            await db.execute(sql, tuple(values[col] for col in columns))
            await db.commit()

    async def recent(self, limit: int = 100) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM usage_events ORDER BY created_at DESC LIMIT ?", (min(limit, 1000),)
            )
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def save_checkpoint(
        self,
        request_id: str,
        api: str,
        model: str,
        status: str,
        content: str,
    ) -> None:
        updated_at = datetime.now(timezone.utc).isoformat()
        async with aiosqlite.connect(self.database_path) as db:
            await db.execute(
                """
                INSERT INTO stream_checkpoints(request_id, api, model, status, content, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(request_id) DO UPDATE SET
                    status = excluded.status,
                    content = excluded.content,
                    updated_at = excluded.updated_at
                """,
                (request_id, api, model, status, content, updated_at),
            )
            await db.commit()

    async def get_checkpoint(self, request_id: str) -> dict[str, Any] | None:
        async with aiosqlite.connect(self.database_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT request_id, api, model, status, content, updated_at "
                "FROM stream_checkpoints WHERE request_id = ?",
                (request_id,),
            )
            row = await cursor.fetchone()
        return dict(row) if row else None


def usage_from_payload(payload: dict[str, Any]) -> TokenUsage:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return TokenUsage(None, None, None, None)
    cached = None
    for key in ("prompt_tokens_details", "input_tokens_details"):
        details = usage.get(key)
        if isinstance(details, dict) and details.get("cached_tokens") is not None:
            cached = int(details["cached_tokens"])
            break
    if cached is None and usage.get("prompt_cache_hit_tokens") is not None:
        cached = int(usage["prompt_cache_hit_tokens"])

    reasoning = None
    for key in ("completion_tokens_details", "output_tokens_details"):
        details = usage.get(key)
        if isinstance(details, dict) and details.get("reasoning_tokens") is not None:
            reasoning = int(details["reasoning_tokens"])
            break

    return TokenUsage(
        _first_int(usage, "prompt_tokens", "input_tokens"),
        _first_int(usage, "completion_tokens", "output_tokens"),
        cached,
        reasoning,
    )


def add_token_usage(event: UsageEvent, usage: TokenUsage) -> None:
    for field_name in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"):
        value = getattr(usage, field_name)
        if value is not None:
            current = getattr(event, field_name)
            setattr(event, field_name, value if current is None else current + value)


def set_token_usage(event: UsageEvent, usage: TokenUsage) -> None:
    for field_name in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"):
        value = getattr(usage, field_name)
        if value is not None:
            setattr(event, field_name, value)


def merge_token_usage(base: TokenUsage, newer: TokenUsage) -> TokenUsage:
    values = {
        name: getattr(newer, name) if getattr(newer, name) is not None else getattr(base, name)
        for name in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")
    }
    return replace(base, **values)


def _first_int(mapping: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        if mapping.get(key) is not None:
            return int(mapping[key])
    return None
