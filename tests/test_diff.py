import json
import re
import subprocess
import sys
import tempfile
import unittest
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
README = (ROOT / "README.md").read_text(encoding="utf-8")
DRAFT_07 = "http://json-schema.org/draft-07/schema#"
DRAFT_2020 = "https://json-schema.org/draft/2020-12/schema"
LABEL_RULE = (
    "must be text of 1 to 128 ASCII letters, digits, dots, underscores or hyphens"
)
SCHEMA = {"type": "object", "properties": {"q": {"type": "string"}}}
CALLS = [{"id": "case-1", "name": "search", "arguments": {"q": "PRIVATE-MARKER"}}]


def snapshot(schema):
    return {"tools": [{"name": "search", "inputSchema": schema}]}


class Comparison(unittest.TestCase):
    def run_cli(self, before, after, calls=CALLS, expected=0):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i, data in enumerate((before, after, calls)):
                path = Path(tmp) / f"private-file-{i}.json"
                if not isinstance(data, (str, bytes)):
                    data = json.dumps(data)
                path.write_bytes(data if isinstance(data, bytes) else data.encode())
                paths.append(path)
            run = subprocess.run(
                [sys.executable, "-I", "-m", "stillfits", *paths],
                cwd=tmp,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        self.assertEqual(run.returncode, expected, run.stdout + run.stderr)
        self.assertNotIn("PRIVATE-MARKER", run.stdout + run.stderr)
        self.assertNotIn("private-file", run.stdout + run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        if expected == 2:
            self.assertFalse(run.stdout)
            self.assertEqual(run.stderr.count("\n"), 1, run.stderr)
            return run.stderr
        self.assertFalse(run.stderr)
        return json.loads(run.stdout)

    def test_published_example(self):
        files = [
            (EXAMPLES / f"{name}.json").read_text()
            for name in ("before", "after", "calls")
        ]
        result = self.run_cli(*files, expected=1)
        report = (EXAMPLES / "report.json").read_text()
        self.assertEqual(result, json.loads(report))
        self.assertIn(report, README)

    def test_wrapped_list_and_local_reference(self):
        schema = {
            "type": "object",
            "$defs": {"term": {"type": "string"}},
            "properties": {"q": {"$ref": "#/$defs/term"}},
        }
        result = self.run_cli(
            {"jsonrpc": "2.0", "id": 1, "result": snapshot(SCHEMA)}, snapshot(schema)
        )
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["regressions"], [])

    def test_removed_tool(self):
        result = self.run_cli(snapshot(SCHEMA), {"tools": []}, expected=1)
        self.assertEqual(result["regressions"][0]["reason"], "tool_removed")

    def test_new_required_field(self):
        result = self.run_cli(
            snapshot(SCHEMA), snapshot({**SCHEMA, "required": ["region"]}), expected=1
        )
        self.assertEqual(result["regressions"][0]["reason"], "required")

    def test_an_argument_the_candidate_no_longer_lists(self):
        # Such a call still fits the schema, and most servers ignore the argument.
        for schema in (
            {"type": "object"},
            {"type": "object", "properties": {"query": {"type": "string"}}},
        ):
            report = self.run_cli(snapshot(SCHEMA), snapshot(schema), expected=1)
            self.assertEqual(report["regressions"][0]["reason"], "argument_removed")

    def test_a_rejection_is_reported_before_a_removed_argument(self):
        renamed = {"type": "object", "properties": {"query": {}}, "required": ["query"]}
        report = self.run_cli(snapshot(SCHEMA), snapshot(renamed), expected=1)
        self.assertEqual(report["regressions"][0]["reason"], "required")

    def test_one_removed_argument_among_others(self):
        # The baseline may allow anything else. It still listed "old".
        listed = {"type": "object", "properties": {"q": {}, "old": {}}}
        before = snapshot({**listed, "additionalProperties": True})
        calls = [{**CALLS[0], "arguments": {"q": "x", "old": "PRIVATE-MARKER"}}]
        report = self.run_cli(before, snapshot(SCHEMA), calls, expected=1)
        self.assertEqual(report["regressions"][0]["reason"], "argument_removed")

    def test_a_refused_extra_argument_hides_no_other_break(self):
        before = {"type": "object", "properties": {"q": {}, "limit": {"maximum": 100}}}
        after = {
            "type": "object",
            "properties": {"q": {}, "limit": {"maximum": 20}},
            "additionalProperties": False,
        }
        calls = [
            {"id": "extra", "name": "search", "arguments": {"other": 1}},
            {"id": "large", "name": "search", "arguments": {"limit": 50}},
        ]
        report = self.run_cli(snapshot(before), snapshot(after), calls, expected=1)
        reasons = [case["reason"] for case in report["regressions"]]
        self.assertEqual(reasons, ["additionalProperties", "maximum"])

    def test_an_argument_no_version_lists(self):
        # Old clients can send more than the schema shows. The schema decides.
        for calls in (
            [{**CALLS[0], "arguments": {"q": "x", "old": "PRIVATE-MARKER"}}],
        ):
            self.run_cli(snapshot(SCHEMA), snapshot(SCHEMA), calls)
            closed = snapshot({**SCHEMA, "additionalProperties": False})
            report = self.run_cli(snapshot(SCHEMA), closed, calls, expected=1)
            self.assertEqual(report["regressions"][0]["reason"], "additionalProperties")

    def test_an_argument_the_candidate_may_still_take(self):
        text = {"type": "string"}
        for rule in (
            {"additionalProperties": True},
            {"additionalProperties": text},
            {"unevaluatedProperties": text},
            {"patternProperties": {"^q$": text}},
            {"allOf": [SCHEMA]},
            {"anyOf": [SCHEMA]},
            {"oneOf": [SCHEMA]},
            {"if": SCHEMA},
            {"dependentSchemas": {"q": SCHEMA}},
            {"$schema": DRAFT_07, "dependencies": {"q": SCHEMA}},
            {"$defs": {"all": SCHEMA}, "$ref": "#/$defs/all"},
            {"$defs": {"all": SCHEMA}, "$dynamicRef": "#/$defs/all"},
        ):
            with self.subTest(rule=rule):
                other = {"type": "object", "properties": {"other": text}, **rule}
                self.run_cli(snapshot(SCHEMA), snapshot(other))

    def test_bad_baseline_never_counts_as_a_regression(self):
        self.run_cli(
            snapshot({**SCHEMA, "required": ["region"]}), snapshot(SCHEMA), expected=2
        )
        self.run_cli({"tools": []}, snapshot(SCHEMA), expected=2)

    def test_ambiguous_or_incomplete_input(self):
        tool = snapshot(SCHEMA)["tools"][0]
        for bad in (
            {"tools": [tool, tool]},
            {"tools": [], "nextCursor": "more"},
            {"tools": [{"name": "search"}]},
            snapshot({"type": "bogus"}),
            '{"tools":[],"tools":[]}',
            '{"tools":[],"x":NaN}',
            {"jsonrpc": "2.0", "id": 1, "error": {}, "result": {"tools": []}},
        ):
            with self.subTest(bad=bad):
                self.run_cli(snapshot(SCHEMA), bad, expected=2)

    def test_invalid_cases(self):
        for bad in (
            [],
            CALLS * 2,
            [{**CALLS[0], "arguments": []}],
            [{**CALLS[0], "id": "line\nbreak"}],
            [{**CALLS[0], "argments": {}}],
        ):
            self.run_cli(snapshot(SCHEMA), snapshot(SCHEMA), bad, expected=2)

    def test_remote_and_missing_references_are_input_errors(self):
        for ref in (
            "https://example.invalid/PRIVATE-MARKER",
            "file:///PRIVATE-MARKER",
            "#/$defs/absent",
        ):
            self.run_cli(
                snapshot(SCHEMA),
                snapshot({**SCHEMA, "properties": {"q": {"$ref": ref}}}),
                expected=2,
            )

    def test_draft_07_is_judged_by_draft_07_rules(self):
        # Each candidate means something else, or nothing at all, in 2020-12.
        for rules, reason in (
            # Keywords next to $ref are ignored in draft-07.
            (
                {
                    "definitions": {"term": {"type": "string"}},
                    "properties": {"q": {"$ref": "#/definitions/term", "maxLength": 1}},
                },
                None,
            ),
            (
                {
                    "definitions": {"term": {"maxLength": 1}},
                    "properties": {"q": {"$ref": "#/definitions/term"}},
                },
                "maxLength",
            ),
            ({"dependencies": {"q": ["region"]}}, "dependencies"),
            (
                {
                    "properties": {
                        "pair": {
                            "items": [{"type": "string"}],
                            "additionalItems": False,
                        }
                    }
                },
                "additionalItems",
            ),
        ):
            calls = [
                {
                    "id": "case-1",
                    "name": "search",
                    "arguments": {"q": "PRIVATE-MARKER", "pair": ["a", "b"]},
                }
            ]
            with self.subTest(rules=rules):
                report = self.run_cli(
                    snapshot({"$schema": DRAFT_07, "type": "object"}),
                    snapshot({"$schema": DRAFT_07, "type": "object", **rules}),
                    calls,
                    expected=1 if reason else 0,
                )
                self.assertEqual(
                    [r["reason"] for r in report["regressions"]],
                    [reason] if reason else [],
                )

    def test_each_side_uses_the_dialect_it_declares(self):
        # An SDK upgrade can change the dialect along with the schema.
        rules = {
            "type": "object",
            "definitions": {"term": {"type": "string"}},
            "properties": {"q": {"$ref": "#/definitions/term", "maxLength": 1}},
        }
        old = snapshot({"$schema": DRAFT_07, **rules})
        for declared in ({}, {"$schema": DRAFT_2020}, {"$schema": DRAFT_2020 + "#"}):
            with self.subTest(declared=declared):
                report = self.run_cli(old, snapshot({**declared, **rules}), expected=1)
                self.assertEqual(report["regressions"][0]["reason"], "maxLength")
        self.run_cli(snapshot(SCHEMA), old)

    def test_other_dialects_are_refused(self):
        for dialect in (
            "https://json-schema.org/draft/2019-09/schema",
            "http://json-schema.org/draft-04/schema#",
            "https://example.invalid/PRIVATE-MARKER",
        ):
            with self.subTest(dialect=dialect):
                self.run_cli(
                    snapshot(SCHEMA),
                    snapshot({**SCHEMA, "$schema": dialect}),
                    expected=2,
                )

    def test_one_schema_cannot_mix_dialects(self):
        for outer, inner in ((DRAFT_2020, DRAFT_07), (DRAFT_07, DRAFT_2020)):
            nested = {"properties": {"q": {"$schema": inner, "type": "string"}}}
            with self.subTest(outer=outer):
                self.run_cli(
                    snapshot(SCHEMA),
                    snapshot({**SCHEMA, "$schema": outer, **nested}),
                    expected=2,
                )
                nested["properties"]["q"]["$schema"] = outer
                self.run_cli(
                    snapshot(SCHEMA), snapshot({**SCHEMA, "$schema": outer, **nested})
                )

    def test_draft_07_dependencies_can_mix_schemas_and_names(self):
        rules = {"dependencies": {"q": {"required": ["region"]}, "page": ["size"]}}
        report = self.run_cli(
            snapshot(SCHEMA),
            snapshot({**SCHEMA, "$schema": DRAFT_07, **rules}),
            expected=1,
        )
        self.assertEqual(report["regressions"][0]["reason"], "required")

    def test_false_schema_does_not_echo_arguments(self):
        result = self.run_cli(
            snapshot(SCHEMA),
            snapshot({"type": "object", "properties": {"q": False}}),
            expected=1,
        )
        self.assertEqual(result["regressions"][0]["reason"], "rejected")

    def test_late_invalid_case_suppresses_partial_report(self):
        invalid = {"id": "missing", "name": "absent", "arguments": {}}
        self.run_cli(snapshot(SCHEMA), {"tools": []}, CALLS + [invalid], expected=2)

    def test_nested_array_and_order(self):
        schema = {
            "type": "object",
            "properties": {"items": {"type": "array", "items": {"type": "integer"}}},
        }
        calls = [
            {"id": name, "name": "search", "arguments": {"items": [True]}}
            for name in ("z", "a")
        ]
        report = self.run_cli(snapshot(SCHEMA), snapshot(schema), calls, expected=1)
        self.assertEqual([r["id"] for r in report["regressions"]], ["z", "a"])
        self.assertEqual(report["regressions"][0]["reason"], "type")

    def test_duplicate_key_inside_argument_is_rejected(self):
        self.run_cli(
            snapshot(SCHEMA),
            snapshot(SCHEMA),
            '[{"id":"x","name":"search","arguments":{"q":"a","q":"b"}}]',
            expected=2,
        )

    def test_overflowing_number_is_rejected(self):
        self.run_cli(
            snapshot(SCHEMA),
            snapshot(SCHEMA),
            '[{"id":"x","name":"search","arguments":{"n":1e999}}]',
            expected=2,
        )

    def test_unreadable_input_does_not_disclose_path(self):
        result = subprocess.run(
            [sys.executable, "-I", "-m", "stillfits", "PRIVATE-MARKER", "a", "b"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, "baseline: No such file or directory\n")
        self.assertEqual(result.stdout, "")

    def test_reference_to_text_is_invalid_input_even_when_the_call_would_match(self):
        bad = {
            "type": "object",
            "title": "PRIVATE-MARKER",
            "properties": {"q": {"$ref": "#/title"}},
        }
        self.run_cli(snapshot(SCHEMA), snapshot(bad), expected=2)
        self.run_cli(snapshot(bad), snapshot(SCHEMA), expected=2)

    def test_ambiguous_regex_does_not_print_the_pattern(self):
        schema = {
            "type": "object",
            "properties": {"q": {"pattern": "[a&&b]PRIVATE-MARKER"}},
        }
        message = self.run_cli(snapshot(SCHEMA), snapshot(schema), expected=2)
        self.assertEqual(
            message, "calls: case 1 (case-1): a pattern is ambiguous in Python\n"
        )

    def test_boolean_reference_remains_valid(self):
        schema = {
            "type": "object",
            "$defs": {"allow": True},
            "properties": {"q": {"$ref": "#/$defs/allow"}},
        }
        self.run_cli(snapshot(SCHEMA), snapshot(schema))

    def test_example_data_can_contain_literal_reference_keys(self):
        schema = {**SCHEMA, "examples": [{"$ref": "text", "$id": "literal"}]}
        self.run_cli(snapshot(SCHEMA), snapshot(schema))

    def test_a_refusal_says_what_to_fix(self):
        good = snapshot(SCHEMA)
        tool = good["tools"][0]
        case = CALLS[0]

        def candidate(schema):
            return good, snapshot({"type": "object", **schema}), CALLS

        for inputs, message in (
            # files
            (
                ("PRIVATE-MARKER\n{}", good, CALLS),
                "baseline: not a single JSON document (line 1, column 1)",
            ),
            (
                (good, "", CALLS),
                "candidate: not a single JSON document (line 1, column 1)",
            ),
            ((good, '{"tools":[],"tools":[]}', CALLS), "candidate: duplicate JSON key"),
            ((good, good, "[1e999]"), "calls: non-finite JSON number"),
            # catalogs
            ((CALLS, good, CALLS), "baseline: expected a tools/list result"),
            (
                (
                    good,
                    {"jsonrpc": "2.0", "id": 1, "error": {"message": "PRIVATE-MARKER"}},
                    CALLS,
                ),
                "candidate: the server answered with an error, not a tools/list result",
            ),
            ((good, {"tools": {}}, CALLS), "candidate: expected a tools array"),
            (
                (good, {"tools": [], "nextCursor": ""}, CALLS),
                "candidate: combine all pages before comparing",
            ),
            (
                (good, {"id": 1, "result": good}, CALLS),
                "candidate: invalid JSON-RPC envelope",
            ),
            (
                (good, {"jsonrpc": "2.0", "result": good}, CALLS),
                "candidate: invalid JSON-RPC envelope",
            ),
            (
                (good, {"jsonrpc": "2.0", "id": 1, "result": good, "tools": []}, CALLS),
                "candidate: invalid JSON-RPC envelope",
            ),
            # tools
            (
                (good, {"tools": [tool, "x"]}, CALLS),
                "candidate: tool 2: expected an object",
            ),
            (
                (good, {"tools": [{**tool, "name": "PRIVATE-MARKER!"}]}, CALLS),
                "candidate: tool 1: the tool name " + LABEL_RULE,
            ),
            (
                (good, {"tools": [tool, tool]}, CALLS),
                "candidate: tool 2 (search): duplicate tool name",
            ),
            (
                (good, {"tools": [tool, {"name": "other"}]}, CALLS),
                "candidate: tool 2 (other): expected an object inputSchema",
            ),
            (
                candidate({"type": "string"}),
                "candidate: tool 1 (search): expected an object inputSchema",
            ),
            (
                candidate({"properties": {"PRIVATE-MARKER": {"type": "bogus"}}}),
                "candidate: tool 1 (search): inputSchema is not valid JSON Schema",
            ),
            (
                candidate({"properties": {"q": {"pattern": "PRIVATE-MARKER("}}}),
                "calls: case 1 (case-1): a pattern does not compile in Python",
            ),
            (
                candidate({"$schema": "https://example.invalid/PRIVATE-MARKER"}),
                "candidate: tool 1 (search): expected JSON Schema 2020-12 or draft-07",
            ),
            (
                candidate({"properties": {"q": {"$schema": "PRIVATE-MARKER"}}}),
                "candidate: tool 1 (search): expected JSON Schema 2020-12 or draft-07",
            ),
            (
                candidate({"properties": {"q": {"$schema": DRAFT_07}}}),
                "candidate: tool 1 (search): "
                "one inputSchema mixes two JSON Schema dialects",
            ),
            (
                candidate({"properties": {"q": {"$ref": "#/$defs/PRIVATE-MARKER"}}}),
                "candidate: tool 1 (search): a $ref does not resolve inside this schema",
            ),
            (
                candidate({"properties": {"q": {"$ref": "file:///PRIVATE-MARKER"}}}),
                "candidate: tool 1 (search): "
                "a $ref does not resolve inside this schema",
            ),
            (
                candidate({"properties": {"q": {"$dynamicRef": "file:///x"}}}),
                "candidate: tool 1 (search): "
                "a $ref does not resolve inside this schema",
            ),
            (
                candidate(
                    {
                        "examples": [{"type": "PRIVATE-MARKER"}],
                        "properties": {"q": {"$ref": "#/examples/0"}},
                    }
                ),
                "candidate: tool 1 (search): inputSchema is not valid JSON Schema",
            ),
            # calls
            ((good, good, {}), "calls: expected a list of 1 to 10000 calls"),
            ((good, good, []), "calls: expected a list of 1 to 10000 calls"),
            (
                (good, good, [case, {**case, "extra": 1}]),
                "calls: case 2: expected exactly id, name and arguments",
            ),
            (
                (good, good, [{**case, "id": "PRIVATE-MARKER!"}]),
                "calls: case 1: the case ID " + LABEL_RULE,
            ),
            (
                (good, good, [case, case]),
                "calls: case 2 (case-1): this case ID is already used",
            ),
            (
                (good, good, [{**case, "arguments": ["PRIVATE-MARKER"]}]),
                "calls: case 1 (case-1): arguments must be an object",
            ),
            (
                (good, good, [{**case, "name": "serach"}]),
                "calls: case 1 (case-1): no such tool in the baseline: serach",
            ),
            (
                (snapshot({**SCHEMA, "required": ["region"]}), good, CALLS),
                "calls: case 1 (case-1): "
                "the baseline already rejects these arguments (required)",
            ),
        ):
            with self.subTest(message=message):
                self.assertEqual(self.run_cli(*inputs, expected=2), message + "\n")

    def test_documented_limits_are_exact(self):
        good = snapshot(SCHEMA)
        text = json.dumps(good)
        full = text + " " * (4 * 1024 * 1024 - len(text))
        self.run_cli(good, full)
        self.assertEqual(
            self.run_cli(good, full + " ", expected=2),
            "candidate: input exceeds 4 MiB\n",
        )
        calls = [{**CALLS[0], "id": str(n)} for n in range(10001)]
        self.assertEqual(self.run_cli(good, good, calls[:-1])["checked"], 10000)
        self.run_cli(good, good, calls, expected=2)
        self.run_cli(good, good, [{**CALLS[0], "id": "i" * 128}])
        self.run_cli(good, good, [{**CALLS[0], "id": "i" * 129}], expected=2)

    def test_draft_07_ignores_newer_reference_keywords(self):
        rules = {"properties": {"q": {"$dynamicRef": "file:///PRIVATE-MARKER"}}}
        self.run_cli(
            snapshot(SCHEMA),
            snapshot({"$schema": DRAFT_07, "type": "object", **rules}),
        )

    def test_unexpected_failures_do_not_quote_their_message(self):
        code = "import stillfits; print(stillfits.problem(OSError('PRIVATE-MARKER')))"
        run = subprocess.run(
            [sys.executable, "-I", "-c", code],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        self.assertEqual(run.stdout, "cannot complete check (OSError)\n")

    def test_a_reference_can_never_open_a_file_or_a_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / "PRIVATE-MARKER.json"
            other.write_text('{"type": "string"}', encoding="utf-8")
            hidden = {"$ref": other.as_uri()}
            detour = {
                "examples": [hidden],
                "properties": {"q": {"$ref": "#/examples/0"}},
            }
            for schema in ({"properties": {"q": hidden}}, detour):
                message = self.run_cli(
                    snapshot(SCHEMA),
                    snapshot({"type": "object", **schema}),
                    expected=2,
                )
                self.assertEqual(
                    message,
                    "candidate: tool 1 (search): "
                    "a $ref does not resolve inside this schema\n",
                )

    def test_dialects_cannot_mix_behind_a_reference(self):
        schema = {
            "type": "object",
            "examples": [{"$schema": DRAFT_07, "type": "string"}],
            "properties": {"q": {"$ref": "#/examples/0"}},
        }
        self.run_cli(snapshot(SCHEMA), snapshot(schema), expected=2)

    def test_patterns_follow_javascript(self):
        # As JSON Schema asks: \w and \d are ASCII, and "$" is the very end.
        spaces = "\t\n\v\f\r \u00a0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff"
        spaces += "".join(map(chr, range(0x2000, 0x200B)))
        others = "\x1c\x1f!\x85\u180e\u200b\u2027\u202a\u2060\u3001\ufefe\uff00"
        for pattern, value, fits in (
            (r"^[\w-]+$", "report-1", True),
            (r"^[\w-]+$", "münchen", False),
            (r"^\d+$", "٣", False),
            (r"^a$|^b$", "a", True),
            (r"^a$|^b$", "b\n", False),
            (r"^[$]\$$", "$$", True),
            (r"^[\]$]$", "$", True),
            (r"^[\]$]$", 5, True),
            (r"^\S+$", "a\u00a0b", False),
            (r"^[^\s]+$", "a\u3000b", False),
            (r"^[\S ]+$", "a\u00a0b", False),
            (r"^[\S ]+$", "a b\u00fc", True),
            (r"^\s$", "\ufeff", True),
            (r"^.+$", "a\rb", False),
            (r"^.+$", "a\u2028b", False),
            (r"^[.]\.$", "..", True),
            (r"b", "abc", True),
            (r"^\s+$", spaces, True),
            (r"\S", spaces, False),
            (r"^\S+$", others, True),
            (r"\s", others, False),
            (r"^[\s\S]$", "\u00a0", True),
        ):
            with self.subTest(pattern=pattern, value=value):
                # "#" leads back to the root, which declares a dialect of its own.
                schema = {
                    "$schema": DRAFT_2020,
                    "type": "object",
                    "properties": {"q": {"pattern": pattern}, "next": {"$ref": "#"}},
                }
                calls = [{**CALLS[0], "arguments": {"next": {"q": value}}}]
                anything = snapshot({"type": "object"})
                expected = 0 if fits else 1
                report = self.run_cli(anything, snapshot(schema), calls, expected)
                reasons = [case["reason"] for case in report["regressions"]]
                self.assertEqual(reasons, [] if fits else ["pattern"])

    def test_a_pattern_python_cannot_read_matters_only_when_used(self):
        letters = {
            "type": "object",
            "$defs": {"name": {"pattern": r"^\p{L}+$"}},
            "properties": {"q": {"$ref": "#/$defs/name"}},
        }
        unused = {"name": "unused", "inputSchema": letters}
        both = {"tools": [*snapshot(SCHEMA)["tools"], unused]}
        self.run_cli(both, both)
        message = self.run_cli(snapshot(SCHEMA), snapshot(letters), expected=2)
        self.assertEqual(
            message,
            "calls: case 1 (case-1): a pattern does not compile in Python\n",
        )

    def test_decimal_steps(self):
        for schema in ({}, {"$schema": DRAFT_07}):
            price = {"type": "object", "properties": {"q": {"multipleOf": 0.01}}}
            calls = [
                {"id": name, "name": "search", "arguments": {"q": value}}
                for name, value in (
                    ("a", 19.99),
                    ("b", 1e20),
                    ("c", "text"),
                    ("d", 19.995),
                )
            ]
            anything = snapshot({"type": "object"})
            after = snapshot({**price, **schema})
            report = self.run_cli(anything, after, calls, expected=1)
            broken = [{"id": "d", "tool": "search", "reason": "multipleOf"}]
            self.assertEqual(report["regressions"], broken)

    def test_a_schema_can_refer_to_itself_by_its_id(self):
        schema = {**SCHEMA, "$id": "T0"}
        schema["properties"] = {**SCHEMA["properties"], "next": {"$ref": "T0"}}
        calls = [{**CALLS[0], "arguments": {"next": {"next": {"q": 1}}}}]
        anything = snapshot({"type": "object"})
        report = self.run_cli(anything, snapshot(schema), calls, expected=1)
        self.assertEqual(report["regressions"][0]["reason"], "type")

    def test_a_part_with_its_own_id_resolves_its_own_references(self):
        part = {
            "$id": "https://example.com/part",
            "$defs": {"text": {"type": "string"}},
            "$ref": "#/$defs/text",
        }
        inline = {"type": "object", "properties": {"q": part}}
        behind = {
            "type": "object",
            "$defs": {"part": part},
            "properties": {"q": {"$ref": "#/$defs/part"}},
        }
        for schema in (inline, behind):
            with self.subTest(schema=schema):
                self.run_cli(snapshot(SCHEMA), snapshot(schema))

    def test_very_deep_input(self):
        message = self.run_cli(
            snapshot(SCHEMA), snapshot(SCHEMA), "[" * 200_000, expected=2
        )
        self.assertEqual(message, "calls: nested too deeply\n")

    def test_a_dialect_can_be_spelled_in_two_ways(self):
        for uri in (DRAFT_07, DRAFT_2020):
            for spelling in (uri, uri.replace("http:", "https:").rstrip("#")):
                for name in (spelling, spelling.replace("https:", "http:")):
                    schema = snapshot({"$schema": name, **SCHEMA})
                    self.run_cli(schema, schema)

    def test_a_broken_schema_behind_a_second_reference_stays_private(self):
        # 0.1.0 ended in a traceback that quoted the saved argument.
        for broken in ({"type": "int"}, {"properties": ["PRIVATE-MARKER"]}, "text"):
            schemas = {"a": {"$ref": "#/components/b"}, "b": broken}
            schema = {
                "type": "object",
                "components": schemas,
                "properties": {"q": {"$ref": "#/components/a"}},
            }
            with self.subTest(broken=broken):
                self.run_cli(snapshot(SCHEMA), snapshot(schema), expected=2)
                self.run_cli(snapshot(schema), snapshot(SCHEMA), expected=2)

    def test_readme_links_work_outside_the_repository(self):
        # PyPI shows the README too, where a relative link leads nowhere.
        targets = re.findall(r"\]\(([^)]+)\)", README)
        self.assertTrue(targets)
        self.assertEqual([t for t in targets if not t.startswith("https://")], [])

    def test_recursive_schema(self):
        tree = {
            "type": "object",
            "properties": {
                "q": {"type": "string"},
                "children": {"type": "array", "items": {"$ref": "#"}},
            },
        }
        call = {**CALLS[0], "arguments": {"children": [{"children": [{"q": 1}]}]}}
        report = self.run_cli(snapshot({"type": "object"}), snapshot(tree), [call], 1)
        self.assertEqual(report["regressions"][0]["reason"], "type")

    def test_a_shared_definition_is_checked_once(self):
        # Checking it again for every reference takes far longer than the CLI timeout.
        shared = {f"p{n}": {"type": "string", "maxLength": n} for n in range(300)}
        schema = {
            "type": "object",
            "$defs": {"shared": {"type": "object", "properties": shared}},
            "properties": {
                **SCHEMA["properties"],
                **{f"q{n}": {"$ref": "#/$defs/shared"} for n in range(300)},
            },
        }
        self.run_cli(snapshot(SCHEMA), snapshot(schema))

    def test_files_saved_by_windows_programs(self):
        text = json.dumps(snapshot(SCHEMA))
        for encoding in ("utf-8-sig", "utf-16"):
            with self.subTest(encoding=encoding):
                self.run_cli(text.encode(encoding), text)
        message = self.run_cli(b'{"tools": "\xe9"}', text, expected=2)
        self.assertEqual(message, "baseline: not UTF-8 text\n")

    @unittest.skipUnless(Path("/dev/stdin").exists(), "needs /dev/stdin")
    def test_a_pipe_can_stand_in_for_a_file(self):
        example = EXAMPLES / "before.json"
        run = subprocess.run(
            [
                *(sys.executable, "-I", "-m", "stillfits"),
                *("/dev/stdin", example, EXAMPLES / "calls.json"),
            ],
            input=example.read_text(encoding="utf-8"),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual((run.returncode, run.stderr), (0, ""))

    def test_the_command_line_is_not_repeated(self):
        # argparse quotes what was typed, and a file name can be private.
        for extra in (
            "PRIVATE-MARKER.json",
            "--x=PRIVATE-MARKER",
            "--help=PRIVATE-MARKER",
        ):
            with self.subTest(extra=extra):
                run = subprocess.run(
                    [sys.executable, "-I", "-m", "stillfits", "a", "b", "c", extra],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                self.assertEqual(run.returncode, 2)
                self.assertIn("expected exactly three files", run.stderr)
                self.assertNotIn("PRIVATE-MARKER", run.stdout + run.stderr)

    @unittest.skipUnless(Path("/dev/full").exists(), "needs /dev/full")
    def test_a_report_that_cannot_be_written(self):
        files = [EXAMPLES / f"{name}.json" for name in ("before", "after", "calls")]
        with open("/dev/full", "wb") as full:
            run = subprocess.run(
                [sys.executable, "-I", "-m", "stillfits", *files],
                stdout=full,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15,
                check=False,
            )
        # Python would try again at exit and end with its own code, 120.
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertEqual(run.stderr, "output: No space left on device\n")

    def test_version(self):
        run = subprocess.run(
            [sys.executable, "-I", "-m", "stillfits", "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        self.assertEqual(run.stdout.strip(), version("stillfits"))
        self.assertIn(f"pipx run stillfits=={version('stillfits')} ", README)
