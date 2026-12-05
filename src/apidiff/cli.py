"""apidiff compare old.json new.json [--format md|json] [--fail-on breaking]

종료 코드: 0 정상, 1 --fail-on 기준 이상 변경 발견, 2 입력 오류.
"""
from __future__ import annotations
import argparse
import sys

from .differ import RANK, BREAKING, NON_BREAKING, INFO, compare
from .loader import SpecError, load_spec
from .report import to_json, to_markdown

THRESHOLDS = {"breaking": BREAKING, "non_breaking": NON_BREAKING, "info": INFO}


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="apidiff")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare", help="두 OpenAPI JSON 비교")
    c.add_argument("old")
    c.add_argument("new")
    c.add_argument("--format", choices=["md", "json"], default="md")
    c.add_argument("--fail-on", choices=["none", *THRESHOLDS], default="none",
                   help="이 심각도 이상이 있으면 종료 코드 1 (기본: none)")
    args = p.parse_args(argv)
    try:
        old, new = load_spec(args.old), load_spec(args.new)
    except SpecError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    changes = compare(old, new)
    render = to_json if args.format == "json" else to_markdown
    print(render(changes, args.old, args.new))
    # 출력 작성과 종료 코드 판정은 별개다. 보고서를 남긴 후 선택한 기준에 맞는 변경이 있으면 실패 코드로 끝내 CI가 호환성 조건을 판단할 수 있게 한다.
    if args.fail_on != "none":
        limit = RANK[THRESHOLDS[args.fail_on]]
        if any(RANK[ch.severity] >= limit for ch in changes):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
