# stillfits

Your MCP server has a search tool. You cut its page limit from 100 to 20. The
sidebar asks for 5 results. The nightly export asks for 50. Which caller needs a fix?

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

## Install

Use Python 3.11 or newer.

```sh
python -m pip install stillfits
```

The package does not include the three files above. Get them with the repository,
then run the command from the top of this page.

```sh
git clone https://github.com/creativedictatr/stillfits.git
cd stillfits
```

Change 50 to 20 in a copy of `calls.json` and run the check again. Both calls now fit.

## Check your server

Save the tools your server offers today. [MCP Inspector](https://github.com/modelcontextprotocol/inspector)
starts the server, asks for every page of `tools/list` and writes one file. It
needs a recent Node.js 22 or 24. Your own start command goes after the last `--`.

```sh
npx -y @modelcontextprotocol/inspector@2.20.0 --cli --method tools/list --output before.json -- node dist/index.js
```

Most of your environment variables do not reach the server. Pass the ones it needs with
`-e NAME=value`, before the last `--`.

For a server that is already running over HTTP, use its address instead:

```sh
npx -y @modelcontextprotocol/inspector@2.20.0 --cli http://127.0.0.1:3000/mcp --method tools/list --output before.json
```

The standalone `fastmcp` package can write the file without Node.js:

```sh
fastmcp inspect server.py --format mcp -o before.json
```

Write the calls you care about in `calls.json`. Give each one a short ID that
tells you where to look when it breaks. Use synthetic arguments. Reports and
errors show case IDs, tool names, positions, schema keywords and fixed messages.
They never show argument names or values, file names or other text from your schemas.

```json
[
  {"id": "sidebar", "name": "search", "arguments": {"query": "example", "limit": 5}}
]
```

Change your server, save its tools as `after.json` and compare. Use the same
command and settings for both files, because a server can offer each client a
different list. Check that the command succeeded before you compare.

```sh
stillfits before.json after.json calls.json
```

| Exit | What happened |
| --- | --- |
| 0 | Every supplied call fits both versions. |
| 1 | At least one call fits the baseline and breaks with the candidate. |
| 2 | The comparison could not finish. Stderr says which input failed and, where it can, which tool or call. |

Results follow the order of your calls. Each broken call gets one reason, the
first that was found.

| Reason | Usual cause |
| --- | --- |
| `tool_removed` | The tool is gone or has a new name. |
| `argument_removed` | The candidate no longer lists an argument this call uses. The schema lets it through, but most servers ignore it. If yours still reads it, keep it in the schema. |
| `required` | A new required argument, or a new name for one. |
| `additionalProperties` | The candidate refuses arguments it does not list. |
| `anyOf` | No allowed form takes the value. Python servers often write optional arguments this way. |
| `maximum`, `enum`, `type` and other schema keywords | This value no longer fits. |
| `rejected` | The candidate forbids this argument altogether. |

To see which argument is affected, compare the call with that tool's schema in
the candidate.

[Try eight calls against a real seven-tool catalog](https://github.com/creativedictatr/stillfits/blob/main/examples/README.md).

## Check every pull request

Commit the tools of your last release as `mcp-baseline.json` and your calls as
`mcp-calls.json`. This job lists the tools of the pull request and compares.
Change the two lines that build and start the server.

```yaml
name: Saved MCP calls
on: pull_request
permissions:
  contents: read
jobs:
  saved-calls:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-node@v7
        with:
          node-version: 24
      - run: npm ci && npm run build
      - run: npx -y @modelcontextprotocol/inspector@2.20.0 --cli --method tools/list --output candidate.json -- node dist/index.js
      - run: pipx run stillfits==0.2.0 mcp-baseline.json candidate.json mcp-calls.json
```

If you mean to break a call, remove it in the same pull request, where a reviewer
can see it. Save a new baseline and add calls for new tools when you release, not
earlier. A baseline saved together with a renamed argument would hide the change.

## What a green check buys you

It covers the calls you supplied. An untested caller can still break.
The server can also reject a schema-valid request at runtime. Test actual
responses, permissions and outages separately.

- Use reviewed schemas. Complex regular expressions and recursive schemas can consume substantial CPU or memory. Isolate untrusted changes.
- Schemas are read as JSON Schema 2020-12, the MCP default, or as draft-07 when `$schema` says so. Any other dialect stops the run.
- Calls are judged by the schema your server publishes, not by what the server converts. A Python server may accept `"5"` for an integer argument. stillfits will not.
- Formats are not checked. If a plain string becomes `"format": "date-time"`, `uuid`, `email` or `uri`, the call stays green even if your server now refuses it.
- A changed default also passes, because defaults are never inserted into a call. Custom keywords have no effect.
- Check the spelling of argument names in your calls. A schema that allows extra arguments also allows a typo, and that call then tests nothing.
- `argument_removed` stays silent when the candidate's top-level schema has `additionalProperties`, `anyOf`, `$ref` or a similar rule that can accept unlisted arguments.
- It also looks at top-level arguments only. A new name inside a nested object is reported if the schema requires it or forbids unlisted names.
- In patterns `\w`, `\d`, `\s`, `.` and `$` follow JavaScript, as JSON Schema asks: `\w` and `\d` match ASCII only. Pydantic reads them as Unicode, so a value with other letters or digits can be reported although a Python server takes it.
- Named groups written as `(?<name>...)`, `\p{...}` and some other JavaScript syntax do not compile in Python. The run stops when a call reaches such a pattern. A few rare forms mean something else in Python, such as `{,3}`, `[]a]`, `\a` or an emoji written as two `\u` escapes.
- Property names in `patternProperties` are matched by Python's rules, where `\w` and `\d` are Unicode.
- References must stay inside their own schema.
- Each JSON file can be up to 4 MiB. Supply 1 to 10,000 calls. IDs and tool names accept 1 to 128 ASCII letters, digits, dots, underscores or hyphens. Other names, such as one with a slash, stop the run.
- Duplicate keys, tool names or case IDs stop the run. Keep production traces and private identifiers out of the repository.

Two neighbours answer other questions. [mcp-server-diff](https://github.com/SamMorrowDrums/mcp-server-diff)
lists every change between two builds of a server. [mcp-recorder](https://github.com/devhelmhq/mcp-recorder)
replays recorded requests against a running server.

## Versions

stillfits is at 0.x. Exit codes and report keys change only when the second
number goes up, and the [changelog](https://github.com/creativedictatr/stillfits/blob/main/CHANGELOG.md)
says so. The wording on stderr can change at any time.

## Tests

Run the suite from a checkout.

```sh
git clone https://github.com/creativedictatr/stillfits.git
cd stillfits
python -m pip install .
python -m unittest discover -s tests -v
```

If you find a missed regression, a small pair of schemas and one synthetic
call make a useful bug report.

[MIT license](https://github.com/creativedictatr/stillfits/blob/main/LICENSE)
