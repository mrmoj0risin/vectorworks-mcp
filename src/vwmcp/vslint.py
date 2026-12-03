"""Pre-flight check for Python sent to Vectorworks.

Vectorworks reports some script problems not as Python exceptions but with a
modal "Script Errors" dialog that blocks the application until the user
clicks OK: wrong number of arguments to a vs.* function, deprecated calls
that "will generate error", syntax errors in scripts run from menu commands.
This module catches what can be caught before the code is sent:

- syntax errors (ast.parse);
- vs.* calls with too few or too many arguments, checked against the
  signatures from the live docstrings (data/vs_api_<year>.json);
- calls to deprecated functions that generate an error;
- unknown vs.* names (a warning only: Python raises AttributeError for
  those, no dialog).

Point arguments may be passed as one tuple or as separate numbers, so a
parameter that looks like a point (p, p1, startPt, center, ...) may take 1 to
3 arguments. Calls with *args / **kwargs are not checked.

Signature tables use the target year's live docstrings. If that year's
table is not bundled, use the live signature lookup instead of borrowing
signatures from another version.

The safety table (see NOTICE for its origin), data/vs_safety.json, lists
functions a published sweep found to crash or hang Vectorworks (error), to
open a dialog (error unless allow_dialogs), or to change document state in a
flagged way (warning), plus functions that crash on a handle of the wrong
object type (warning). On versions other than 2027, these findings are
advisory.
"""

from __future__ import annotations

import ast
import json
import re
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
POINTISH = re.compile(r"(^p\d?$|^pt|pt\d?$|point|^v\d?$|start|end|center|centre|move|origin|corner|sect|loc$)",
                      re.IGNORECASE)


@lru_cache(maxsize=4)
def load_api(year: str | None = None) -> dict:
    """Signature table for a Vectorworks year (default: newest bundled)."""
    files = sorted(DATA_DIR.glob("vs_api_*.json"))
    if not files:
        return {"signatures": {}, "deprecated": {}, "known_without_signature": []}
    path = DATA_DIR / f"vs_api_{year}.json" if year else files[-1]
    if not path.exists():
        return {"signatures": {}, "deprecated": {}, "known_without_signature": []}
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_safety() -> dict:
    path = DATA_DIR / "vs_safety.json"
    if not path.exists():
        return {"crash": [], "hang": [], "document_level": [], "interactive": [], "arg_check": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def safety_of(name: str) -> str | None:
    """'crash', 'hang', 'interactive', 'document_level', or None (safe or unknown)."""
    s = load_safety()
    for key in ("crash", "hang", "interactive", "document_level"):
        if name in s.get(key, ()):
            return key
    return None


def _vs_aliases(tree: ast.AST) -> set[str]:
    names = {"vs"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "vs":
                    names.add(a.asname or "vs")
    return names


def _range(params: list[str]) -> tuple[int, int]:
    n = len(params)
    k = sum(1 for p in params if POINTISH.search(p))
    return n, n + 2 * k


def lint(code: str, filename: str = "<code>", year: str | None = None,
         allow_dialogs: bool = False) -> dict:
    """Check code. Returns {"errors": [...], "warnings": [...]}; each item is
    {"line": int, "message": str}. Errors would likely block or crash
    Vectorworks. allow_dialogs: do not treat dialog-opening functions as errors."""
    errors, warnings = [], []
    try:
        tree = ast.parse(code, filename, "exec", feature_version=(3, 9))
    except SyntaxError as e:
        line = (e.text or "").rstrip("\n")
        errors.append({"line": e.lineno or 0,
                       "message": f"SyntaxError: {e.msg}" + (f"  ->  {line.strip()}" if line else "")})
        return {"errors": errors, "warnings": warnings}

    api = load_api(year)
    sigs, dep = api.get("signatures", {}), api.get("deprecated", {})
    known = set(sigs) | set(api.get("known_without_signature", [])) | set(dep)
    aliases = _vs_aliases(tree)

    safety_findings = errors if year == "2027" else warnings
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id in aliases):
            continue
        name = node.func.attr
        line = node.lineno
        if name in dep:
            hint = f" Use vs.{dep[name]} instead." if dep[name] else ""
            errors.append({"line": line, "message": f"vs.{name} is deprecated and generates an error.{hint}"})
            continue
        reason = safety_of(name)
        if reason == "crash":
            safety_findings.append({"line": line, "message": f"vs.{name} can crash Vectorworks (2027 safety sweep)."})
            continue
        if reason == "hang":
            safety_findings.append({"line": line, "message": f"vs.{name} can hang Vectorworks (2027 safety sweep)."})
            continue
        if reason == "interactive" and not allow_dialogs:
            safety_findings.append({"line": line, "message": f"vs.{name} opens a dialog (2027 safety sweep)."})
            continue
        if reason == "document_level":
            warnings.append({"line": line, "message": f"vs.{name} changes the document state in a way the "
                             "safety sweep flagged (document-level); be sure."})
        bad = load_safety().get("arg_check", {}).get(name, [])
        if any(c.startswith("wrong-object-type") for c in bad):
            warnings.append({"line": line, "message": f"vs.{name} crashes Vectorworks when given a handle "
                             "of the wrong object type; check vs.GetTypeN first."})
        if known and name not in known:
            warnings.append({"line": line, "message": f"vs.{name} is not in the Vectorworks API (AttributeError)."})
            continue
        if name not in sigs:
            continue
        if any(isinstance(a, ast.Starred) for a in node.args) or node.keywords:
            continue
        lo, hi = _range(sigs[name])
        n = len(node.args)
        if n < lo or n > hi:
            want = str(lo) if lo == hi else f"{lo}-{hi}"
            errors.append({"line": line, "message":
                           f"vs.{name} takes {want} argument(s), got {n}: vs.{name}({', '.join(sigs[name])})"})
    return {"errors": errors, "warnings": warnings}
