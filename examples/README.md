# What if a page limit changed?

The [maintainer tools server](https://github.com/creativedictatr/advishelf)
can export its registered tools without contacting any provider. The
[eight sample calls](maintainer-calls.json) cover all seven tools, including
two callers that request different page sizes.

Install that server next to stillfits. It is not on PyPI.

```sh
python -m pip install git+https://github.com/creativedictatr/advishelf.git
```

Then run these commands from the stillfits checkout.

```sh
mcp-maintainer-tools --export-tools > before.local.json
stillfits before.local.json before.local.json examples/maintainer-calls.json
```

The first comparison checks the sample against the same catalog twice.
Now change one limit in a local copy. This is a hypothetical change to the
exported JSON. The server itself stays untouched.

```sh
python - <<'PY'
import json
from pathlib import Path

catalog = json.loads(Path("before.local.json").read_text())
tool = next(t for t in catalog["tools"] if t["name"] == "epss")
limit = tool["inputSchema"]["properties"]["limit"]
limit["maximum"] = 20
Path("after.local.json").write_text(json.dumps(catalog))
PY
stillfits before.local.json after.local.json examples/maintainer-calls.json
```

With the original maximum of 100, all eight cases fit. At 20, only
nightly-export fails. The small-page caller still fits. The empty ID lists
are deliberate. This experiment checks input shapes and never sends a query.
