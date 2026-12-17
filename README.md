# stillfits

You cut a search tool’s page limit from 100 to 20. The sidebar asks for 5 results.
The nightly export asks for 50. Which caller needs a fix?

```console
$ stillfits examples/before.json examples/after.json examples/calls.json
{
  "checked": 2,
  "regressions": [
    {
      "id": "nightly-export",
      "tool": "search",
      "reason": "maximum"
    }
  ]
}
```

Give stillfits two versions of an MCP tool catalog and a few calls you care
about. It checks the arguments against both input schemas, offline. No tool
runs. The example above exits with 1, so you can put it in a pull request check.

## Try the example

Use Python 3.11 or newer. Install from this repository.

```sh
git clone https://github.com/creativedictatr/stillfits.git
cd stillfits
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
stillfits examples/before.json examples/after.json examples/calls.json
```

Change 50 to 20 in [calls.json](examples/calls.json) and run the last line
again. Both calls now fit. The [test](tests/test_diff.py) uses the original
file, so try the edit in a copy if you plan to run the suite.

## Check your server

Save the complete `tools/list` result before and after your change. A JSON-RPC
success envelope works too. If the server paginates, collect every page into
one tools array first.

Give each call a short ID that tells you where to look when it breaks.
Use synthetic arguments. IDs and tool names appear in the report.

```json
[
  {"id": "sidebar", "name": "search", "arguments": {"query": "example", "limit": 5}}
]
```

| Exit | What happened |
| --- | --- |
| 0 | Every supplied call fits both versions. |
| 1 | The candidate removed a tool or rejected a previously valid call. |
| 2 | The comparison could not finish. Check stderr. A bad baseline stops the run. |

Each rejected call gets the first failing schema keyword. A missing tool gives
`tool_removed`. A rule with no keyword gives `rejected`. Results follow the
order of your cases. Invalid inputs produce no partial report.

[Try eight calls against a real seven-tool catalog](examples/README.md).

## What a green check buys you

It covers the calls you supplied. An untested caller can still break.
The server can also reject a schema-valid request at runtime. Test actual
responses, permissions and outages separately.

- Use reviewed schemas. Complex regular expressions and recursive schemas can consume substantial CPU or memory. Isolate untrusted changes.
- Validation uses JSON Schema Draft 2020-12 with local fragment references. Formats are annotations. Defaults are never inserted. Custom keywords have no effect. Fractional numbers use Python floating-point precision.
- Each UTF-8 JSON file can be up to 4 MiB. Supply 1 to 10,000 calls. IDs and tool names accept 1 to 128 ASCII letters, digits, dots, underscores or hyphens.
- Duplicate keys, tool names or case IDs stop the run. Keep production traces and private identifiers out of the repository.

## Tests

After installing the package, run the suite from the checkout.

```sh
python -m unittest discover -s tests -v
```

If you find a missed regression, a small pair of schemas and one synthetic
call make a useful bug report.

[MIT license](LICENSE)
