"""두 OpenAPI 문서를 비교해 호환성 변경을 BREAKING/NON_BREAKING/INFO로 분류한다.

규칙 ID
  AD001 엔드포인트(path) 삭제          AD002 메서드 삭제         AD003 엔드포인트/메서드 추가
  AD004 파라미터 추가                   AD005 파라미터 삭제       AD006 파라미터 필수 여부 변경
  AD007 타입 변경                       AD008 요청 필드 추가/필수화 AD009 요청 필드 삭제
  AD010 응답 필드 삭제                  AD011 응답 필드 추가      AD012 응답 필드 필수 여부 변경
  AD013 enum 변경                       AD014 응답 상태코드 변경   AD015 요청 본문 필수 여부/존재 변경
  AD016 비교 불가($ref 미해석 등)
"""
from __future__ import annotations
from dataclasses import dataclass, asdict

from .loader import resolve_ref

BREAKING = "BREAKING"
NON_BREAKING = "NON_BREAKING"
INFO = "INFO"
RANK = {INFO: 0, NON_BREAKING: 1, BREAKING: 2}
METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")
MAX_REF_HOPS = 10


@dataclass(frozen=True)
class Change:
    rule: str
    severity: str
    location: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def _json_schema(body: dict | None):
    if not isinstance(body, dict):
        return None
    return body.get("content", {}).get("application/json", {}).get("schema")


class Differ:
    def __init__(self, old: dict, new: dict):
        self.old, self.new = old, new
        self.changes: list[Change] = []
        self._noted: set[tuple[str, str]] = set()

    # ---- 공통 --------------------------------------------------------
    def add(self, rule: str, severity: str, location: str, message: str) -> None:
        self.changes.append(Change(rule, severity, location, message))

    def _note(self, location: str, message: str) -> None:
        if (location, message) not in self._noted:
            self._noted.add((location, message))
            self.add("AD016", INFO, location, message)

    # 이전·이후 경로의 합집합을 순회해야 어느 쪽에서만 나타난 경로도 놓치지 않는다. 마지막에 심각도·규칙·위치 순으로 정렬해 입력 객체의 키 순서와 무관하게 리포트를 비교할 수 있다.
    def run(self) -> list[Change]:
        o_paths, n_paths = self.old["paths"], self.new["paths"]
        for path in sorted(set(o_paths) | set(n_paths)):
            if path not in n_paths:
                self.add("AD001", BREAKING, path, "엔드포인트 삭제")
            elif path not in o_paths:
                for m in METHODS:
                    if m in n_paths[path]:
                        self.add("AD003", NON_BREAKING, f"{m.upper()} {path}", "엔드포인트 추가")
            else:
                self._path_item(path, o_paths[path], n_paths[path])
        return sorted(self.changes, key=lambda c: (-RANK[c.severity], c.rule, c.location, c.message))

    # ---- path / operation -------------------------------------------
    def _path_item(self, path: str, o_item: dict, n_item: dict) -> None:
        for m in METHODS:
            loc = f"{m.upper()} {path}"
            if m in o_item and m not in n_item:
                self.add("AD002", BREAKING, loc, "메서드 삭제")
            elif m in n_item and m not in o_item:
                self.add("AD003", NON_BREAKING, loc, "메서드 추가")
            elif m in o_item and m in n_item:
                self._operation(loc, o_item, n_item, o_item[m], n_item[m])

    # OpenAPI의 공통 경로 파라미터를 먼저 담고, 같은 (위치, 이름)의 메서드 파라미터가 있으면 뒤에서 덮어쓴다. 이름만으로 비교하면 같은 이름의 query와 path 파라미터를 구분하지 못한다.
    def _params(self, loc: str, item: dict, op: dict) -> dict:
        out: dict[tuple[str, str], dict] = {}
        for src in (item.get("parameters", []), op.get("parameters", [])):
            for p in src:
                if not isinstance(p, dict):
                    continue
                if "$ref" in p:
                    self._note(loc, "파라미터 $ref는 비교하지 않음")
                    continue
                out[(p.get("in", "?"), p.get("name", "?"))] = p
        return out

    @staticmethod
    # 요청에 필수 항목을 추가하면 예전 클라이언트가 그 값을 보내지 않아 실패할 수 있습니다.
    # 반대로 응답에서는 클라이언트가 기대하던 필드의 제거를 확인해야 하므로, 요청과 응답의 변경 방향을 구분해 읽으세요.
    def _required(p: dict) -> bool:
        return bool(p.get("required", p.get("in") == "path"))

    def _operation(self, loc: str, o_item: dict, n_item: dict, o_op: dict, n_op: dict) -> None:
        o_params = self._params(loc, o_item, o_op)
        n_params = self._params(loc, n_item, n_op)
        for key in sorted(set(o_params) | set(n_params)):
            where = f"{loc} · 파라미터 {key[0]}:{key[1]}"
            o, n = o_params.get(key), n_params.get(key)
            if o is None:
                if self._required(n):
                    self.add("AD004", BREAKING, where, "필수 파라미터 추가")
                else:
                    self.add("AD004", NON_BREAKING, where, "선택 파라미터 추가")
            elif n is None:
                self.add("AD005", INFO, where, "파라미터 삭제(서버가 무시하는지 확인 필요)")
            else:
                o_req, n_req = self._required(o), self._required(n)
                if o_req != n_req:
                    if n_req:
                        self.add("AD006", BREAKING, where, "선택 → 필수로 변경")
                    else:
                        self.add("AD006", NON_BREAKING, where, "필수 → 선택으로 변경")
                self._schema(where, o.get("schema", {}), n.get("schema", {}), "request", "", frozenset())
        self._request_body(loc, o_op.get("requestBody"), n_op.get("requestBody"))
        self._responses(loc, o_op.get("responses", {}), n_op.get("responses", {}))

    def _request_body(self, loc: str, o_body, n_body) -> None:
        where = f"{loc} · 요청 본문"
        if o_body is None and n_body is None:
            return
        if o_body is None:
            if n_body.get("required"):
                self.add("AD015", BREAKING, where, "필수 요청 본문 추가")
            else:
                self.add("AD015", NON_BREAKING, where, "선택 요청 본문 추가")
            return
        if n_body is None:
            self.add("AD015", INFO, where, "요청 본문 삭제")
            return
        o_req, n_req = bool(o_body.get("required")), bool(n_body.get("required"))
        if o_req != n_req:
            if n_req:
                self.add("AD015", BREAKING, where, "선택 → 필수로 변경")
            else:
                self.add("AD015", NON_BREAKING, where, "필수 → 선택으로 변경")
        o_s, n_s = _json_schema(o_body), _json_schema(n_body)
        if o_s is not None and n_s is not None:
            self._schema(where, o_s, n_s, "request", "", frozenset())

    def _responses(self, loc: str, o_resp: dict, n_resp: dict) -> None:
        for code in sorted(set(o_resp) | set(n_resp)):
            where = f"{loc} · 응답 {code}"
            if code not in n_resp:
                if str(code).startswith("2"):
                    self.add("AD014", BREAKING, where, "성공 응답 상태코드 삭제")
                else:
                    self.add("AD014", INFO, where, "오류 응답 상태코드 삭제")
            elif code not in o_resp:
                self.add("AD014", NON_BREAKING, where, "응답 상태코드 추가")
            else:
                o_s, n_s = _json_schema(o_resp[code]), _json_schema(n_resp[code])
                if o_s is not None and n_s is not None:
                    self._schema(where, o_s, n_s, "response", "", frozenset())

    # ---- schema -----------------------------------------------------
    @staticmethod
    def _deref(spec: dict, schema):
        """($ref 체인을 따라간) 스키마와 마지막 ref 이름. 해석 불가면 (None, ref)."""
        ref = None
        for _ in range(MAX_REF_HOPS):
            if isinstance(schema, dict) and "$ref" in schema:
                ref = schema["$ref"]
                schema = resolve_ref(spec, ref)
            else:
                break
        else:
            return None, ref
        return (schema if isinstance(schema, dict) else None), ref

    # 각 문서의 $ref는 그 문서 안에서 각각 해석한다. 이전·이후 참조 쌍을 현재 재귀 경로에만 추가하므로 순환을 멈추면서도 같은 스키마를 다른 필드 위치에서 다시 비교할 수 있다.
    def _schema(self, loc: str, o, n, where: str, path: str, visiting: frozenset) -> None:
        o_d, o_ref = self._deref(self.old, o)
        n_d, n_ref = self._deref(self.new, n)
        label = path or "(root)"
        if o_d is None or n_d is None:
            self._note(loc, f"{label}: $ref를 해석할 수 없어 비교하지 않음")
            return
        if o_ref or n_ref:  # 순환 참조 방어: 같은 (이전ref, 이후ref) 쌍은 한 번만 내려간다
            key = (o_ref, n_ref)
            if key in visiting:
                return
            visiting = visiting | {key}
        where_loc = f"{loc} · {path}" if path else loc

        o_t, n_t = o_d.get("type"), n_d.get("type")
        if o_t and n_t and o_t != n_t:
            if where == "request" and (o_t, n_t) == ("integer", "number"):
                self.add("AD007", NON_BREAKING, where_loc, "타입 확장: integer → number (요청)")
            else:
                self.add("AD007", BREAKING, where_loc, f"타입 변경: {o_t} → {n_t}")
            return
        if "enum" in o_d or "enum" in n_d:
            self._enum(where_loc, o_d.get("enum"), n_d.get("enum"), where)
        t = n_t or o_t
        if t == "object" or "properties" in o_d or "properties" in n_d:
            self._properties(loc, o_d, n_d, where, path, visiting)
        o_i, n_i = o_d.get("items"), n_d.get("items")
        if o_i is not None and n_i is not None:
            self._schema(loc, o_i, n_i, where, path + "[]", visiting)

    # 요청 값은 서버가 받아들일 수 있는 범위다. 예전 요청 값이 새 문서에서 금지되면 기존 호출이 실패하지만, 허용 값을 더하면 예전 호출 자체는 계속 유효하다. 응답 값이 늘어날 경우에는 호출자가 새 값을 처리할 수 있는지 따로 확인한다.
    def _enum(self, where_loc: str, o_enum, n_enum, where: str) -> None:
        req = where == "request"
        if o_enum is None:
            self.add("AD013", BREAKING if req else INFO, where_loc, "enum 제약 추가")
            return
        if n_enum is None:
            self.add("AD013", NON_BREAKING if req else INFO, where_loc, "enum 제약 제거")
            return
        removed = [v for v in o_enum if v not in n_enum]
        added = [v for v in n_enum if v not in o_enum]
        if removed:
            self.add("AD013", BREAKING if req else NON_BREAKING, where_loc,
                     "enum 값 삭제: " + ", ".join(map(str, removed)))
        if added:
            self.add("AD013", NON_BREAKING if req else INFO, where_loc,
                     "enum 값 추가: " + ", ".join(map(str, added))
                     + ("" if req else " (클라이언트가 새 값을 처리해야 함)"))

    # 요청에서 선택 → 필수로 바뀌면 예전 요청이 거절될 수 있다. 응답에서는 필수 → 선택이 더 위험하다. 이전에 항상 온다고 가정했던 필드가 누락될 수 있기 때문이다.
    def _properties(self, loc: str, o_d: dict, n_d: dict, where: str, path: str, visiting: frozenset) -> None:
        o_props, n_props = o_d.get("properties", {}), n_d.get("properties", {})
        o_req, n_req = set(o_d.get("required", [])), set(n_d.get("required", []))
        req = where == "request"
        for name in sorted(set(o_props) | set(n_props)):
            p = f"{path}.{name}" if path else name
            wl = f"{loc} · {p}"
            if name not in n_props:
                if req:
                    self.add("AD009", INFO, wl, "요청 필드 삭제(서버가 무시하는지 확인 필요)")
                else:
                    self.add("AD010", BREAKING, wl, "응답 필드 삭제")
            elif name not in o_props:
                if req:
                    if name in n_req:
                        self.add("AD008", BREAKING, wl, "필수 요청 필드 추가")
                    else:
                        self.add("AD008", NON_BREAKING, wl, "선택 요청 필드 추가")
                else:
                    self.add("AD011", NON_BREAKING, wl, "응답 필드 추가")
            else:
                was, now = name in o_req, name in n_req
                if was != now:
                    if req:
                        if now:
                            self.add("AD008", BREAKING, wl, "요청 필드가 선택 → 필수로 변경")
                        else:
                            self.add("AD008", NON_BREAKING, wl, "요청 필드가 필수 → 선택으로 변경")
                    else:
                        if was:
                            self.add("AD012", BREAKING, wl, "응답 필드가 필수 → 선택으로 변경(항상 존재 보장 상실)")
                        else:
                            self.add("AD012", NON_BREAKING, wl, "응답 필드가 선택 → 필수로 변경")
                self._schema(loc, o_props[name], n_props[name], where, p, visiting)


def compare(old: dict, new: dict) -> list[Change]:
    return Differ(old, new).run()
