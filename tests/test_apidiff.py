import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from apidiff.cli import main
from apidiff.differ import BREAKING, INFO, NON_BREAKING, compare
from apidiff.loader import SpecError, load_spec
from apidiff.report import to_json, to_markdown, summarize

SAMPLES = ROOT / "samples"


def spec(paths, schemas=None):
    s = {"openapi": "3.0.3", "paths": paths}
    if schemas:
        s["components"] = {"schemas": schemas}
    return s


def op(params=None, body=None, responses=None):
    o = {"responses": responses if responses is not None else {"200": {"description": "ok"}}}
    if params is not None:
        o["parameters"] = params
    if body is not None:
        o["requestBody"] = body
    return o


def jbody(schema, required=True):
    return {"required": required, "content": {"application/json": {"schema": schema}}}


def jresp(schema):
    return {"200": {"content": {"application/json": {"schema": schema}}}}


def find(changes, rule, severity=None, contains=""):
    return [c for c in changes
            if c.rule == rule and (severity is None or c.severity == severity)
            and contains in (c.location + " " + c.message)]


class TestStructure(unittest.TestCase):
    def test_identical_specs_have_no_changes(self):
        s = spec({"/a": {"get": op()}})
        self.assertEqual(compare(s, copy.deepcopy(s)), [])

    def test_endpoint_removed_is_breaking(self):
        c = compare(spec({"/a": {"get": op()}, "/b": {"get": op()}}), spec({"/a": {"get": op()}}))
        self.assertEqual(len(find(c, "AD001", BREAKING, "/b")), 1)

    def test_method_removed_is_breaking(self):
        c = compare(spec({"/a": {"get": op(), "delete": op()}}), spec({"/a": {"get": op()}}))
        self.assertEqual(len(find(c, "AD002", BREAKING, "DELETE /a")), 1)

    def test_additions_are_non_breaking(self):
        c = compare(spec({"/a": {"get": op()}}), spec({"/a": {"get": op(), "post": op()}, "/b": {"get": op()}}))
        self.assertEqual(len(find(c, "AD003", NON_BREAKING)), 2)


class TestParameters(unittest.TestCase):
    def q(self, name="x", required=False, type_="string", **extra):
        p = {"name": name, "in": "query", "schema": {"type": type_, **extra}}
        if required:
            p["required"] = True
        return p

    def test_required_param_added_breaking_optional_non_breaking(self):
        old = spec({"/a": {"get": op([])}})
        c1 = compare(old, spec({"/a": {"get": op([self.q("r", required=True)])}}))
        c2 = compare(old, spec({"/a": {"get": op([self.q("o")])}}))
        self.assertEqual(len(find(c1, "AD004", BREAKING)), 1)
        self.assertEqual(len(find(c2, "AD004", NON_BREAKING)), 1)

    def test_param_removed_is_info(self):
        c = compare(spec({"/a": {"get": op([self.q()])}}), spec({"/a": {"get": op([])}}))
        self.assertEqual(len(find(c, "AD005", INFO)), 1)

    def test_optional_to_required_is_breaking(self):
        c = compare(spec({"/a": {"get": op([self.q()])}}),
                    spec({"/a": {"get": op([self.q(required=True)])}}))
        self.assertEqual(len(find(c, "AD006", BREAKING)), 1)

    def test_required_to_optional_is_non_breaking(self):
        c = compare(spec({"/a": {"get": op([self.q(required=True)])}}),
                    spec({"/a": {"get": op([self.q()])}}))
        self.assertEqual(len(find(c, "AD006", NON_BREAKING)), 1)

    def test_param_type_change_is_breaking(self):
        c = compare(spec({"/a": {"get": op([self.q(type_="integer")])}}),
                    spec({"/a": {"get": op([self.q(type_="string")])}}))
        self.assertEqual(len(find(c, "AD007", BREAKING, "integer → string")), 1)

    def test_path_level_parameters_are_merged(self):
        pl = {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}
        old = spec({"/a/{id}": {"parameters": [pl], "get": op()}})
        new = spec({"/a/{id}": {"parameters": [dict(pl, schema={"type": "integer"})], "get": op()}})
        self.assertEqual(len(find(compare(old, new), "AD007", BREAKING)), 1)

    def test_path_param_is_implicitly_required(self):
        old = spec({"/a": {"get": op([])}})
        new = spec({"/a": {"get": op([{"name": "id", "in": "path", "schema": {"type": "string"}}])}})
        self.assertEqual(len(find(compare(old, new), "AD004", BREAKING)), 1)

    def test_param_enum_value_removed_is_breaking(self):
        c = compare(spec({"/a": {"get": op([self.q(enum=["A", "B"])])}}),
                    spec({"/a": {"get": op([self.q(enum=["A"])])}}))
        self.assertEqual(len(find(c, "AD013", BREAKING, "B")), 1)


class TestBodiesAndResponses(unittest.TestCase):
    OBJ = {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}, "b": {"type": "integer"}}}

    def test_new_required_request_field_is_breaking(self):
        new_schema = copy.deepcopy(self.OBJ)
        new_schema["properties"]["c"] = {"type": "string"}
        new_schema["required"].append("c")
        c = compare(spec({"/a": {"post": op(body=jbody(self.OBJ))}}),
                    spec({"/a": {"post": op(body=jbody(new_schema))}}))
        self.assertEqual(len(find(c, "AD008", BREAKING, "c")), 1)

    def test_new_optional_request_field_is_non_breaking(self):
        new_schema = copy.deepcopy(self.OBJ)
        new_schema["properties"]["c"] = {"type": "string"}
        c = compare(spec({"/a": {"post": op(body=jbody(self.OBJ))}}),
                    spec({"/a": {"post": op(body=jbody(new_schema))}}))
        self.assertEqual(len(find(c, "AD008", NON_BREAKING, "c")), 1)

    def test_request_field_removed_is_info(self):
        new_schema = copy.deepcopy(self.OBJ)
        del new_schema["properties"]["b"]
        c = compare(spec({"/a": {"post": op(body=jbody(self.OBJ))}}),
                    spec({"/a": {"post": op(body=jbody(new_schema))}}))
        self.assertEqual(len(find(c, "AD009", INFO, "b")), 1)

    def test_request_field_optional_to_required_is_breaking(self):
        new_schema = copy.deepcopy(self.OBJ)
        new_schema["required"] = ["a", "b"]
        c = compare(spec({"/a": {"post": op(body=jbody(self.OBJ))}}),
                    spec({"/a": {"post": op(body=jbody(new_schema))}}))
        self.assertEqual(len(find(c, "AD008", BREAKING, "선택 → 필수")), 1)

    def test_request_body_became_required(self):
        c = compare(spec({"/a": {"post": op(body=jbody(self.OBJ, required=False))}}),
                    spec({"/a": {"post": op(body=jbody(self.OBJ, required=True))}}))
        self.assertEqual(len(find(c, "AD015", BREAKING)), 1)

    # 같은 자료형 확장이라도 요청은 서버가 더 받는 변화, 응답은 소비자가 새 범위를 처리해야 하는 변화다.
    def test_integer_to_number_request_ok_response_breaking(self):
        old_s = {"type": "object", "properties": {"n": {"type": "integer"}}}
        new_s = {"type": "object", "properties": {"n": {"type": "number"}}}
        req = compare(spec({"/a": {"post": op(body=jbody(old_s))}}), spec({"/a": {"post": op(body=jbody(new_s))}}))
        res = compare(spec({"/a": {"get": op(responses=jresp(old_s))}}),
                      spec({"/a": {"get": op(responses=jresp(new_s))}}))
        self.assertEqual(len(find(req, "AD007", NON_BREAKING)), 1)
        self.assertEqual(len(find(res, "AD007", BREAKING)), 1)

    def test_response_field_removed_and_type_changed(self):
        new_schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer"}}}
        c = compare(spec({"/a": {"get": op(responses=jresp(self.OBJ))}}),
                    spec({"/a": {"get": op(responses=jresp(new_schema))}}))
        self.assertEqual(len(find(c, "AD010", BREAKING, "b")), 1)
        self.assertEqual(len(find(c, "AD007", BREAKING, "string → integer")), 1)

    def test_response_field_added_non_breaking(self):
        new_schema = copy.deepcopy(self.OBJ)
        new_schema["properties"]["z"] = {"type": "string"}
        c = compare(spec({"/a": {"get": op(responses=jresp(self.OBJ))}}),
                    spec({"/a": {"get": op(responses=jresp(new_schema))}}))
        self.assertEqual(len(find(c, "AD011", NON_BREAKING, "z")), 1)

    def test_response_required_to_optional_is_breaking(self):
        new_schema = copy.deepcopy(self.OBJ)
        new_schema["required"] = []
        c = compare(spec({"/a": {"get": op(responses=jresp(self.OBJ))}}),
                    spec({"/a": {"get": op(responses=jresp(new_schema))}}))
        self.assertEqual(len(find(c, "AD012", BREAKING, "a")), 1)

    def test_response_enum_added_is_info_removed_is_non_breaking(self):
        mk = lambda vals: {"type": "object", "properties": {"s": {"type": "string", "enum": vals}}}
        added = compare(spec({"/a": {"get": op(responses=jresp(mk(["A"])))}}),
                        spec({"/a": {"get": op(responses=jresp(mk(["A", "B"])))}}))
        removed = compare(spec({"/a": {"get": op(responses=jresp(mk(["A", "B"])))}}),
                          spec({"/a": {"get": op(responses=jresp(mk(["A"])))}}))
        self.assertEqual(len(find(added, "AD013", INFO, "B")), 1)
        self.assertEqual(len(find(removed, "AD013", NON_BREAKING, "B")), 1)

    def test_array_items_are_compared(self):
        old_s = {"type": "array", "items": {"type": "object", "properties": {"x": {"type": "string"}}}}
        new_s = {"type": "array", "items": {"type": "object", "properties": {}}}
        c = compare(spec({"/a": {"get": op(responses=jresp(old_s))}}),
                    spec({"/a": {"get": op(responses=jresp(new_s))}}))
        self.assertEqual(len(find(c, "AD010", BREAKING, "[].x")), 1)

    def test_status_codes(self):
        old = spec({"/a": {"get": op(responses={"200": {"description": "ok"}, "404": {"description": "x"}})}})
        new = spec({"/a": {"get": op(responses={"201": {"description": "ok"}})}})
        c = compare(old, new)
        self.assertEqual(len(find(c, "AD014", BREAKING, "200")), 1)
        self.assertEqual(len(find(c, "AD014", INFO, "404")), 1)
        self.assertEqual(len(find(c, "AD014", NON_BREAKING, "201")), 1)


class TestRefs(unittest.TestCase):
    def test_ref_is_resolved_for_nested_change(self):
        old = spec({"/a": {"get": op(responses=jresp({"$ref": "#/components/schemas/A"}))}},
                   {"A": {"type": "object", "properties": {"b": {"$ref": "#/components/schemas/B"}}},
                    "B": {"type": "object", "properties": {"n": {"type": "string"}}}})
        new = copy.deepcopy(old)
        new["components"]["schemas"]["B"]["properties"] = {}
        c = compare(old, new)
        self.assertEqual(len(find(c, "AD010", BREAKING, "b.n")), 1)

    # 재귀 참조는 정상적으로 존재할 수 있다. 비교가 끝나는 것과 경고가 중복되지 않는 것을 함께 확인한다.
    def test_circular_ref_terminates_and_reports_once(self):
        node = lambda t: {"type": "object", "properties": {
            "name": {"type": t},
            "parent": {"$ref": "#/components/schemas/Node"},
            "kids": {"type": "array", "items": {"$ref": "#/components/schemas/Node"}}}}
        old = spec({"/a": {"get": op(responses=jresp({"$ref": "#/components/schemas/Node"}))}},
                   {"Node": node("string")})
        new = spec({"/a": {"get": op(responses=jresp({"$ref": "#/components/schemas/Node"}))}},
                   {"Node": node("integer")})
        c = compare(old, new)
        self.assertEqual(len(find(c, "AD007", BREAKING)), 1)

    def test_ref_to_itself_chain_does_not_hang(self):
        loop = {"A": {"$ref": "#/components/schemas/A"}}
        s = spec({"/a": {"get": op(responses=jresp({"$ref": "#/components/schemas/A"}))}}, loop)
        c = compare(s, copy.deepcopy(s))
        self.assertEqual(len(find(c, "AD016", INFO)), 1)

    def test_unresolvable_ref_is_info_not_crash(self):
        old = spec({"/a": {"get": op(responses=jresp({"$ref": "#/components/schemas/Missing"}))}})
        c = compare(old, copy.deepcopy(old))
        self.assertEqual(len(find(c, "AD016", INFO)), 1)

    def test_external_ref_is_info(self):
        old = spec({"/a": {"get": op(responses=jresp({"$ref": "other.json#/X"}))}})
        c = compare(old, copy.deepcopy(old))
        self.assertEqual(len(find(c, "AD016", INFO)), 1)


class TestReportAndCli(unittest.TestCase):
    def setUp(self):
        self.old = load_spec(SAMPLES / "shop_v1.json")
        self.new = load_spec(SAMPLES / "shop_v2.json")

    def test_sorted_breaking_first(self):
        sev = [c.severity for c in compare(self.old, self.new)]
        self.assertEqual(sev, sorted(sev, key=lambda s: {BREAKING: 0, NON_BREAKING: 1, INFO: 2}[s]))

    def test_shop_sample_expected_rules(self):
        c = compare(self.old, self.new)
        self.assertTrue(find(c, "AD001", BREAKING, "/orders/{orderId}/cancel"))
        self.assertTrue(find(c, "AD002", BREAKING, "DELETE /orders/{orderId}"))
        self.assertTrue(find(c, "AD004", BREAKING, "region"))
        self.assertTrue(find(c, "AD007", BREAKING, "integer → string"))
        self.assertTrue(find(c, "AD008", BREAKING, "currency"))
        self.assertTrue(find(c, "AD010", BREAKING, "customer.name"))
        self.assertTrue(find(c, "AD013", BREAKING, "SHIPPED"))
        self.assertTrue(find(c, "AD014", BREAKING, "201"))
        self.assertTrue(find(c, "AD003", NON_BREAKING, "/products/{sku}"))

    def test_notify_sample_cycle_reports_once(self):
        old, new = load_spec(SAMPLES / "notify_v1.json"), load_spec(SAMPLES / "notify_v2.json")
        c = compare(old, new)
        self.assertEqual(len(find(c, "AD007", BREAKING, "category.name")), 1)
        self.assertTrue(find(c, "AD015", BREAKING, "요청 본문"))

    def test_markdown_and_json(self):
        c = compare(self.old, self.new)
        md = to_markdown(c, "v1", "v2")
        self.assertIn("## BREAKING", md)
        self.assertIn("| AD001 |", md)
        data = json.loads(to_json(c, "v1", "v2"))
        self.assertEqual(data["summary"], summarize(c))
        self.assertEqual(len(data["changes"]), len(c))

    def test_markdown_no_changes(self):
        self.assertIn("변경 사항이 없습니다", to_markdown([]))

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_cli_exit_codes(self):
        v1, v2 = str(SAMPLES / "shop_v1.json"), str(SAMPLES / "shop_v2.json")
        self.assertEqual(self.run_cli("compare", v1, v2)[0], 0)
        self.assertEqual(self.run_cli("compare", v1, v2, "--fail-on", "breaking")[0], 1)
        self.assertEqual(self.run_cli("compare", v1, v1, "--fail-on", "info")[0], 0)

    def test_cli_fail_on_non_breaking_only(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d, "a.json"), Path(d, "b.json")
            a.write_text(json.dumps(spec({"/a": {"get": op()}})), encoding="utf-8")
            b.write_text(json.dumps(spec({"/a": {"get": op(), "post": op()}})), encoding="utf-8")
            self.assertEqual(self.run_cli("compare", str(a), str(b), "--fail-on", "breaking")[0], 0)
            self.assertEqual(self.run_cli("compare", str(a), str(b), "--fail-on", "non_breaking")[0], 1)

    def test_cli_json_output(self):
        code, out, _ = self.run_cli("compare", str(SAMPLES / "shop_v1.json"),
                                    str(SAMPLES / "shop_v2.json"), "--format", "json")
        self.assertEqual(code, 0)
        self.assertGreater(json.loads(out)["summary"]["BREAKING"], 0)

    def test_cli_input_errors_exit_2(self):
        code, _, err = self.run_cli("compare", "없는파일.json", str(SAMPLES / "shop_v1.json"))
        self.assertEqual(code, 2)
        self.assertIn("오류", err)
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d, "bad.json")
            bad.write_text("{not json", encoding="utf-8")
            self.assertEqual(self.run_cli("compare", str(bad), str(bad))[0], 2)
            notapi = Path(d, "x.json")
            notapi.write_text("[]", encoding="utf-8")
            self.assertEqual(self.run_cli("compare", str(notapi), str(notapi))[0], 2)

    def test_load_spec_errors(self):
        with self.assertRaises(SpecError):
            load_spec(SAMPLES / "nope.json")


if __name__ == "__main__":
    unittest.main()
