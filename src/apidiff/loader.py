"""OpenAPI JSON 로딩과 로컬 $ref(#/components/schemas/*) 해석."""
from __future__ import annotations
import json
from pathlib import Path

SCHEMA_PREFIX = "#/components/schemas/"


class SpecError(Exception):
    """읽을 수 없거나 OpenAPI 문서가 아닌 입력."""


# 파일 열기와 문서 형태 검증을 비교 엔진에서 분리한다. 엔진에 넘기기 전에 최상위 paths가 객체인지 확인하지만, OpenAPI 전체 사양을 검증하는 역할까지 하지는 않는다.
def load_spec(path: str | Path) -> dict:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise SpecError(f"파일을 읽을 수 없습니다: {path} ({e.strerror or e})") from e
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise SpecError(f"JSON 형식 오류: {path} ({e})") from e
    if not isinstance(data, dict) or not isinstance(data.get("paths"), dict):
        raise SpecError(f"OpenAPI 문서가 아닙니다(paths 없음): {path}")
    return data


# 현재 비교 대상은 같은 문서의 components.schemas 참조다. 지원하지 않는 참조는 억지로 추정하지 않고 None으로 돌려보내 호출부가 비교 불가를 표시한다.
def resolve_ref(spec: dict, ref: str) -> dict | None:
    """로컬 스키마 $ref만 해석한다. 그 외(외부 파일, 다른 컴포넌트)는 None."""
    if not isinstance(ref, str) or not ref.startswith(SCHEMA_PREFIX):
        return None
    node = spec.get("components", {}).get("schemas", {}).get(ref[len(SCHEMA_PREFIX):])
    return node if isinstance(node, dict) else None
