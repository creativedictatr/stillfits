# Changelog

## 0.2.0

These changes can turn a green check red, or the other way round.

- Tools that declare JSON Schema draft-07 are checked by draft-07 rules. 0.1.0
  stopped with exit 2, for example on three official MCP reference servers.
- New reason `argument_removed`: the call uses an argument that the baseline lists
  and the candidate does not. 0.1.0 accepted such a call when the schema did. The
  README says when this check stays silent.
- `\w`, `\d`, `\s`, `.` and `$` in patterns follow JavaScript. `^[\w-]+$` no longer
  accepts `münchen`.
- Decimal steps are exact. 19.99 is a multiple of 0.01.
- A pattern that Python cannot compile stops the run only when a call reaches it.
- A schema, or a part of it, can refer to itself by its own `$id`.
- `http://` and `https://` spellings of a supported dialect both work.
- Names in `patternProperties` are still matched by Python's rules.

Security: 0.1.0 could print a saved argument and schema text in a traceback, and
end with exit 1, when a schema was invalid behind a second reference. Such a schema
now ends with exit 2 and one fixed line.

Errors and input:

- Errors name the tool or the call to look at and say what is wrong with it. They
  no longer repeat the command line.
- An unexpected failure, a full disk or a closed pipe ends with exit 2, where 0.1.0
  could end with 1 or 120.
- Files saved by Windows PowerShell load, whether UTF-16 or UTF-8 with a byte
  order mark. Pipes work too.
- A definition shared by many arguments is checked once.
- `stillfits --version` prints the version.
- jsonschema 4.24 or newer is required. 4.23 can give a wrong answer for
  `unevaluatedProperties`.

## 0.1.0

First release.
