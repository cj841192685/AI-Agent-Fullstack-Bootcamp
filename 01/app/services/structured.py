from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

from jsonschema import SchemaError, ValidationError, validate
from jsonschema.validators import validator_for
from referencing.exceptions import Unresolvable

from app.core.errors import GatewayError, StructuredOutputError
from app.services.adapters import ApiProtocol, extract_text

_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


class StructuredKind(str, Enum):
    JSON_OBJECT = "json_object"
    JSON_SCHEMA = "json_schema"


@dataclass(frozen=True)
class StructuredSpec:
    kind: StructuredKind
    schema: dict[str, Any] | None = None


def spec_from_request(api: str, body: dict[str, Any]) -> StructuredSpec | None:
    if api == ApiProtocol.CHAT.value:
        response_format = body.get("response_format") or {}
        kind = response_format.get("type")
        if kind == StructuredKind.JSON_OBJECT.value:
            return StructuredSpec(StructuredKind.JSON_OBJECT)
        if kind == StructuredKind.JSON_SCHEMA.value:
            schema = (response_format.get("json_schema") or {}).get("schema")
            return StructuredSpec(StructuredKind.JSON_SCHEMA, schema)
        return None
    text_format = (body.get("text") or {}).get("format") or {}
    kind = text_format.get("type")
    if kind == StructuredKind.JSON_OBJECT.value:
        return StructuredSpec(StructuredKind.JSON_OBJECT)
    if kind == StructuredKind.JSON_SCHEMA.value:
        return StructuredSpec(StructuredKind.JSON_SCHEMA, text_format.get("schema"))
    return None


def check_schema_valid(spec: StructuredSpec | None) -> None:
    if spec is None or spec.kind is not StructuredKind.JSON_SCHEMA:
        return
    if not isinstance(spec.schema, dict):
        raise GatewayError(
            "json_schema response format requires a schema object",
            status_code=422,
            error_type="invalid_request_error",
            code="invalid_json_schema",
            param="response_format",
        )
    try:
        validator_for(spec.schema).check_schema(spec.schema)
    except SchemaError as exc:
        raise GatewayError(
            f"Invalid JSON Schema: {exc.message}",
            status_code=422,
            error_type="invalid_request_error",
            code="invalid_json_schema",
            param="response_format",
        ) from exc


def content_from_response(api: str, payload: dict[str, Any]) -> str:
    text = extract_text(ApiProtocol(api), payload)
    if not text:
        raise StructuredOutputError("Could not find textual model output to validate")
    return text


def validate_response(api: str, payload: dict[str, Any], spec: StructuredSpec) -> str:
    content = content_from_response(api, payload)
    fenced = _FENCE.match(content)
    stripped = (fenced.group(1) if fenced else content).strip()
    if not stripped:
        raise StructuredOutputError("Model output is empty")
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise StructuredOutputError(
            "Model output is not valid JSON",
            details={"line": exc.lineno, "column": exc.colno, "message": exc.msg},
        ) from exc
    if parsed is None:
        raise StructuredOutputError("Model output must not be JSON null")
    if spec.kind is StructuredKind.JSON_SCHEMA:
        try:
            validate(instance=parsed, schema=spec.schema)
        except ValidationError as exc:
            raise StructuredOutputError(
                "Model output does not match the requested JSON Schema",
                details={"path": list(exc.absolute_path), "message": exc.message},
            ) from exc
        except (SchemaError, Unresolvable) as exc:
            raise GatewayError(
                f"JSON Schema reference or schema error: {exc}",
                status_code=422,
                error_type="invalid_request_error",
                code="invalid_json_schema",
                param="response_format",
            ) from exc
    return json.dumps(parsed, ensure_ascii=False)


def write_validated_content(api: str, payload: dict[str, Any], normalized: str) -> None:
    if api == ApiProtocol.CHAT.value:
        payload["choices"][0]["message"]["content"] = normalized
        return
    payload["output_text"] = normalized
    for item in payload.get("output") or []:
        for piece in item.get("content") or []:
            if piece.get("type") in ("output_text", "text"):
                piece["text"] = normalized


def repair_instruction(error: StructuredOutputError, schema: dict[str, Any] | None) -> str:
    base = (
        "Your previous response failed JSON Schema validation. Return only corrected JSON, "
        "with no Markdown fences or explanation.\n"
        f"Validation error: {error.message}; details={json.dumps(error.details, ensure_ascii=False)}\n"
    )
    if schema is None:
        return base + "Required format: a valid non-null JSON value."
    return base + f"Required schema: {json.dumps(schema, ensure_ascii=False)}"
