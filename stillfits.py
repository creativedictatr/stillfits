"""Find previously valid MCP calls rejected by a proposed tool catalog."""

import argparse
import json
import math
import re
import sys
import warnings
from fractions import Fraction
from pathlib import Path

from jsonschema import Draft7Validator, Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError, ValidationError
from jsonschema.validators import extend
from referencing import Registry
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT7, DRAFT202012

__version__ = "0.2.0"

MAX_BYTES = 4 * 1024 * 1024
# With one of these at the root, a tool can take arguments "properties" does not list.
OTHER_RULES = {
    *("$ref", "$dynamicRef", "allOf", "anyOf", "oneOf", "if"),
    *("additionalProperties", "patternProperties", "unevaluatedProperties"),
    *("dependencies", "dependentSchemas"),
}
LABEL = re.compile(r"[A-Za-z0-9_.-]{1,128}")
# Checking formats would compile every pattern, also those no call reaches.
NO_FORMATS = FormatChecker(())


# What JavaScript means by \s, and everything else. re.ASCII would narrow both.
SPACES = {
    r"\s": r"\s\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff",
    r"\S": r"\x00-\x08\x0e-\x1f!-\x9f\xa1-\u167f\u1681-\u1fff\u200b-\u2027"
    r"\u202a-\u202e\u2030-\u205e\u2060-\u2fff\u3001-\ufefe\uff00-\U0010ffff",
}


def translate(part):
    text = part[0]
    if text[0] == "[":
        return re.sub(r"\\.", lambda inner: SPACES.get(inner[0], inner[0]), text)
    if text in SPACES:
        return f"[{SPACES[text]}]"
    return {"$": r"\Z", ".": r"[^\n\r\u2028\u2029]"}.get(text, text)


def javascript(value):
    # JSON Schema patterns are JavaScript: \w and \d are ASCII, "$" is the very end.
    parts = re.compile(r"\\.|\[(?:\\.|[^\]\\])*\]|[$.]", re.DOTALL)
    return re.compile(parts.sub(translate, value), re.ASCII)


def pattern(validator, value, instance, schema):
    if validator.is_type(instance, "string") and not javascript(value).search(instance):
        yield ValidationError("pattern")


def multiple_of(validator, step, instance, schema):
    # As floating-point numbers, 19.99 is not a multiple of 0.01.
    if not validator.is_type(instance, "number"):
        return
    if Fraction(repr(instance)) % Fraction(repr(step)):
        yield ValidationError("multipleOf")


def exact(validator, name):
    # The version registers the class. Without it, a reference to a root that declares
    # its dialect would go back to the library's own rules.
    rules = {"pattern": pattern, "multipleOf": multiple_of}
    return extend(validator, rules, version=f"stillfits {name}")


DIALECTS = {
    "json-schema.org/draft/2020-12/schema": (
        exact(Draft202012Validator, "2020-12"),
        DRAFT202012,
    ),
    "json-schema.org/draft-07/schema": (exact(Draft7Validator, "draft-07"), DRAFT7),
}


class InputError(ValueError):
    """Messages contain only fixed text, positions and validated labels."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse quotes what was typed, and a file name can be private.
        self.print_usage(sys.stderr)
        self.exit(
            2,
            "arguments: expected exactly three files (before, after, calls) "
            "and no other option\n",
        )


def problem(exc):
    # Library exceptions can quote arguments, patterns and paths. Never print them.
    if isinstance(exc, InputError):
        return str(exc)
    if isinstance(exc, json.JSONDecodeError):
        return f"not a single JSON document (line {exc.lineno}, column {exc.colno})"
    if isinstance(exc, UnicodeDecodeError):
        return "not UTF-8 text"
    if isinstance(exc, SchemaError):
        return "inputSchema is not valid JSON Schema"
    if isinstance(exc, re.error):
        return "a pattern does not compile in Python"
    if isinstance(exc, FutureWarning):
        return "a pattern is ambiguous in Python"
    if isinstance(exc, Unresolvable):
        return "a $ref does not resolve inside this schema"
    if isinstance(exc, RecursionError):
        return "nested too deeply"
    if isinstance(exc, OSError) and exc.strerror:
        return exc.strerror
    return f"cannot complete check ({type(exc).__name__})"


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError("duplicate JSON key")
        result[key] = value
    return result


def finite_number(text):
    number = float(text)
    if not math.isfinite(number):
        raise InputError("non-finite JSON number")
    return number


def read(path):
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise InputError("input exceeds 4 MiB")
    # Given bytes, json also accepts what Windows programs save: a BOM or UTF-16.
    return json.loads(
        data,
        object_pairs_hook=unique_object,
        parse_float=finite_number,
        parse_constant=finite_number,
    )


def label(value, kind):
    if not isinstance(value, str) or not LABEL.fullmatch(value):
        raise InputError(
            f"{kind} must be text of 1 to 128 ASCII letters, digits, "
            "dots, underscores or hyphens"
        )
    return value


def dialect(schema):
    # MCP reads a schema that declares nothing as 2020-12.
    declared = schema.get("$schema", "https://json-schema.org/draft/2020-12/schema")
    if isinstance(declared, str):
        name = declared.removeprefix("http://").removeprefix("https://")
        if name.removesuffix("#") in DIALECTS:
            return DIALECTS[name.removesuffix("#")]
    raise InputError("expected JSON Schema 2020-12 or draft-07")


def check_references(resource, resolver, rules, seen):
    # Walk schema positions only. An example or const can contain literal "$ref" data.
    node = resource.contents
    if not isinstance(node, dict):
        return
    seen.add(id(node))
    validator, specification = rules
    if "$schema" in node and dialect(node) is not rules:
        raise InputError("one inputSchema mixes two JSON Schema dialects")
    for key in ("$ref", "$dynamicRef"):
        if key not in node or key not in validator.VALIDATORS:
            continue
        target = resolver.lookup(node[key])
        if id(target.contents) not in seen:
            # A reference can point outside the schema positions walked below.
            validator.check_schema(target.contents, NO_FORMATS)
            check_references(
                specification.create_resource(target.contents),
                target.resolver,
                rules,
                seen,
            )
    for child in resource.subresources():
        # Draft-07 "dependencies" can also hold lists of names.
        if isinstance(child.contents, dict):
            check_references(child, resolver.in_subresource(child), rules, seen)


def catalog(document):
    if isinstance(document, dict) and "error" in document:
        raise InputError("the server answered with an error, not a tools/list result")
    if not isinstance(document, dict):
        raise InputError("expected a tools/list result")
    if "result" in document:
        if (
            document.get("jsonrpc") != "2.0"
            or "tools" in document
            or "id" not in document
        ):
            raise InputError("invalid JSON-RPC envelope")
        document = document["result"]
    if not isinstance(document, dict) or not isinstance(document.get("tools"), list):
        raise InputError("expected a tools array")
    if document.get("nextCursor") is not None:
        raise InputError("combine all pages before comparing")
    validators = {}
    for position, tool in enumerate(document["tools"], 1):
        where = f"tool {position}"
        try:
            if not isinstance(tool, dict):
                raise InputError("expected an object")
            name = label(tool.get("name"), "the tool name")
            where += f" ({name})"
            if name in validators:
                raise InputError("duplicate tool name")
            validators[name] = compiled(tool.get("inputSchema"))
        except Exception as exc:
            raise InputError(f"{where}: {problem(exc)}") from None
    return validators


def compiled(schema):
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise InputError("expected an object inputSchema")
    validator, specification = rules = dialect(schema)
    validator.check_schema(schema, NO_FORMATS)
    root = specification.create_resource(schema)
    check_references(root, Registry().resolver_with_root(root), rules, set())
    # The empty registry never fetches anything, whatever the walk above missed.
    return validator(schema, registry=Registry())


def compare(before, after, calls):
    if not isinstance(calls, list) or not 1 <= len(calls) <= 10000:
        raise InputError("expected a list of 1 to 10000 calls")
    seen = set()
    regressions = []
    for position, call in enumerate(calls, 1):
        where = f"case {position}"
        try:
            if not isinstance(call, dict) or set(call) != {"id", "name", "arguments"}:
                raise InputError("expected exactly id, name and arguments")
            case_id = label(call["id"], "the case ID")
            where += f" ({case_id})"
            if case_id in seen:
                raise InputError("this case ID is already used")
            seen.add(case_id)
            name = label(call["name"], "the tool name")
            if not isinstance(call["arguments"], dict):
                raise InputError("arguments must be an object")
            reason = verdict(name, call["arguments"], before, after)
        except Exception as exc:
            raise InputError(f"{where}: {problem(exc)}") from None
        if reason:
            regressions.append({"id": case_id, "tool": name, "reason": reason})
    return {"checked": len(calls), "regressions": regressions}


def verdict(name, arguments, before, after):
    if name not in before:
        raise InputError(f"no such tool in the baseline: {name}")
    reason = rejection(before[name], arguments)
    if reason:
        raise InputError(f"the baseline already rejects these arguments ({reason})")
    if name not in after:
        return "tool_removed"
    reason = rejection(after[name], arguments)
    if not reason and dropped(arguments, before[name].schema, after[name].schema):
        return "argument_removed"
    return reason


def rejection(validator, arguments):
    for error in validator.iter_errors(arguments):
        return error.validator or "rejected"
    return None


def dropped(arguments, before, after):
    # The schema lets such an argument through, but most servers ignore it.
    if OTHER_RULES & after.keys():
        return False
    listed, still_listed = (s.get("properties", {}) for s in (before, after))
    return any(name in listed and name not in still_listed for name in arguments)


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("before", type=Path, help="complete baseline tools/list JSON")
    parser.add_argument("after", type=Path, help="complete candidate tools/list JSON")
    parser.add_argument(
        "calls", type=Path, help="reviewed JSON array of {id, name, arguments}"
    )
    args = parser.parse_args(argv)
    with warnings.catch_warnings():
        # Python warns about ambiguous character sets and may echo the pattern.
        warnings.simplefilter("error", FutureWarning)
        return run(args)


def run(args):
    stage = "baseline"
    try:
        before = catalog(read(args.before))
        stage = "candidate"
        after = catalog(read(args.after))
        stage = "calls"
        report = compare(before, after, read(args.calls))
        stage = "output"
        print(json.dumps(report, indent=2, allow_nan=False), flush=True)
    except Exception as exc:
        print(f"{stage}: {problem(exc)}", file=sys.stderr)
        if stage == "output":
            # Python would write the rest again at exit and end with code 120.
            sys.stdout = None
        return 2
    return 1 if report["regressions"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
