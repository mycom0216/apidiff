"""변경 목록을 마크다운/JSON 리포트로 만든다."""
from __future__ import annotations
import json

from .differ import BREAKING, NON_BREAKING, INFO, Change

ORDER = (BREAKING, NON_BREAKING, INFO)


def summarize(changes: list[Change]) -> dict[str, int]:
    return {sev: sum(1 for c in changes if c.severity == sev) for sev in ORDER}


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def to_markdown(changes: list[Change], old_name: str = "old", new_name: str = "new") -> str:
    s = summarize(changes)
    lines = ["# ApiDiff 리포트", "", f"- 이전: `{old_name}`", f"- 이후: `{new_name}`", "",
             "| 심각도 | 건수 |", "|---|---|"]
    lines += [f"| {sev} | {s[sev]} |" for sev in ORDER]
    if not changes:
        return "\n".join(lines + ["", "변경 사항이 없습니다.", ""])
    for sev in ORDER:
        group = [c for c in changes if c.severity == sev]
        if not group:
            continue
        lines += ["", f"## {sev} ({len(group)})", "", "| 규칙 | 위치 | 내용 |", "|---|---|---|"]
        lines += [f"| {c.rule} | {_cell(c.location)} | {_cell(c.message)} |" for c in group]
    return "\n".join(lines + [""])


def to_json(changes: list[Change], old_name: str = "old", new_name: str = "new") -> str:
    return json.dumps({
        "old": old_name,
        "new": new_name,
        "summary": summarize(changes),
        "changes": [c.to_dict() for c in changes],
    }, ensure_ascii=False, indent=2)
