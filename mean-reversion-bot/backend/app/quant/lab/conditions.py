"""conditions.py
────────────────────────────────────────────────────────────────────────────────
Serializable condition tree (dict/JSON) evaluated over named indicator series.

Shape:
  {"op": "and"|"or", "children": [<cond>, ...]}
  {"op": "not", "child": <cond>}
  {"op": "gt"|"gte"|"lt"|"lte"|"eq", "left": <operand>, "right": <operand>}
  {"op": "crosses_above"|"crosses_below", "a": <operand>, "b": <operand>}
  {"op": "within", "a": <operand>, "lo": <operand>, "hi": <operand>}

operand:
  {"series": "<indicator name>", "params": {...}, "shift": <int>}   → computed series
  {"const": <number>}                                               → constant

  "shift" (optional, series operands only) lags the series by N completed
  bars: {"series": "rsi", "params": {"n": 14}, "shift": 1} is RSI at the
  previous completed bar. Unknown keys are rejected, never ignored — a typo
  must fail loudly instead of silently compiling to a false condition.

Semantics:
  * conditions are evaluated on COMPLETED bars only. Every comparison at bar
    i uses indicator values computed from bars <= i; entry simulation places
    orders at bar i+1's open (see simulation.py) — no same-bar future info.
  * NaN operands make comparisons False (missing data can never fabricate a
    signal); `not` also stays False when the inner value is unknown.
  * arbitrary user code is NOT evaluated — the ops are a fixed whitelist.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.quant.lab import indicators as I

MAX_DEPTH = 8
OPS = {"and", "or", "not", "gt", "gte", "lt", "lte", "eq",
       "crosses_above", "crosses_below", "within"}

OP_LABELS = {
    "and": "AND", "or": "OR", "not": "NOT",
    "gt": ">", "gte": "≥", "lt": "<", "lte": "≤", "eq": "=",
    "crosses_above": "crosses above", "crosses_below": "crosses below",
    "within": "is between",
}


# ── operands ──────────────────────────────────────────────────────────────────

def resolve_operand(operand, computed: dict[str, pd.Series]):
    """Return a float Series (over computed index) or a scalar float."""
    if isinstance(operand, dict) and "const" in operand:
        if set(operand) - {"const"}:
            raise ValueError(
                f"unknown operand key(s) {sorted(set(operand) - {'const'})} — "
                f"const operands allow only 'const': {operand!r}")
        v = float(operand["const"])
        if not np.isfinite(v):
            raise ValueError(f"non-finite constant: {v!r}")
        return v
    if isinstance(operand, dict) and "series" in operand:
        unknown = set(operand) - {"series", "params", "shift"}
        if unknown:
            raise ValueError(
                f"unknown operand key(s) {sorted(unknown)} in {operand!r} — "
                "series operands allow only 'series', 'params' and 'shift'. "
                "(Arithmetic operators like '+', '-', '*' are NOT supported "
                "in the condition DSL.)")
        name = operand["series"]
        if name not in computed:
            raise ValueError(f"series '{name}' was not computed — add it to the experiment's indicator usage list")
        series = computed[name]
        shift = operand.get("shift")
        if shift is not None:
            if not isinstance(shift, int) or isinstance(shift, bool) or shift < 1:
                raise ValueError(f"operand 'shift' must be an integer ≥ 1, got {shift!r}")
            series = series.shift(shift)
        return series
    raise ValueError(f"invalid operand: {operand!r}")


def computed_index(computed: dict[str, pd.Series]) -> pd.Index:
    for s in computed.values():
        return s.index
    raise ValueError("no indicator series computed — the experiment must define at least one indicator")


def _toseries(x, index) -> pd.Series:
    if isinstance(x, pd.Series):
        return x.astype(float).reindex(index)
    return pd.Series(float(x), index=index)


# ── evaluation ────────────────────────────────────────────────────────────────
#
# Internally every op is evaluated to a FLOAT series in {0.0, 1.0, NaN}:
#   1.0 = condition holds, 0.0 = condition fails, NaN = unknown (missing data).
# Unknown propagates through NOT/AND (NOT(unknown) is unknown, not True) and
# the final output maps unknown → False: missing data can never fabricate a
# signal, and it can never be silently inverted into one either.

def _cmp_value(raw: pd.Series | bool, *masks: pd.Series) -> pd.Series:
    """Boolean comparison result → float {0,1} with NaN wherever any operand
    or prior state in `masks` (`m` is True = unknown) is unknown."""
    v = pd.Series(raw, dtype="float64")
    for m in masks:
        v = v.mask(m.fillna(False).astype(bool), np.nan)
    return v


def _eval_value(cond: dict, computed: dict[str, pd.Series]) -> pd.Series:
    """Float-valued evaluation: 1.0 / 0.0 / NaN(unknown)."""
    op = cond["op"]

    if op in ("and", "or"):
        children = cond.get("children") or []
        vals = [_eval_value(c, computed) for c in children]
        total = vals[0]
        for p in vals[1:]:
            total = total + p            # NaN + anything = NaN (propagates)
        out = total.eq(len(vals)).astype("float64") if op == "and" \
            else total.gt(0).astype("float64")
        return out.mask(total.isna(), np.nan)

    if op == "not":
        inner = _eval_value(cond.get("child") or {}, computed)
        return 1.0 - inner                # NaN preserves itself under 1−x

    idx = computed_index(computed)

    if op in ("gt", "gte", "lt", "lte", "eq"):
        left = resolve_operand(cond.get("left"), computed)
        right = resolve_operand(cond.get("right"), computed)
        ls, rs = _toseries(left, idx), _toseries(right, idx)
        unknown = ls.isna() | rs.isna()
        if op == "gt":
            out = ls > rs
        elif op == "gte":
            out = ls >= rs
        elif op == "lt":
            out = ls < rs
        elif op == "lte":
            out = ls <= rs
        else:
            out = (ls - rs).abs() < 1e-12
        return _cmp_value(out.fillna(False), unknown)

    if op in ("crosses_above", "crosses_below"):
        a = resolve_operand(cond.get("a"), computed)
        b = resolve_operand(cond.get("b"), computed)
        as_, bs = _toseries(a, idx), _toseries(b, idx)
        ap, bp = as_.shift(1), bs.shift(1)
        unknown = as_.isna() | bs.isna() | ap.isna() | bp.isna()
        if op == "crosses_above":
            out = (as_ > bs) & (ap <= bp)
        else:
            out = (as_ < bs) & (ap >= bp)
        return _cmp_value(out.fillna(False), unknown)

    if op == "within":
        a = resolve_operand(cond.get("a"), computed)
        lo = resolve_operand(cond.get("lo"), computed)
        hi = resolve_operand(cond.get("hi"), computed)
        as_, los, his = (_toseries(x, idx) for x in (a, lo, hi))
        unknown = as_.isna() | los.isna() | his.isna()
        out = (as_ >= los) & (as_ <= his)
        return _cmp_value(out.fillna(False), unknown)

    raise ValueError(f"unhandled op {op}")


def evaluate(cond: dict, computed: dict[str, pd.Series]) -> pd.Series:
    """Evaluate a condition tree → boolean Series (True = the condition holds
    at that completed bar; unknown/missing data → False). Raises ValueError on
    invalid structure or unknown series."""
    if not isinstance(cond, dict) or "op" not in cond:
        raise ValueError(f"condition must be a dict with an 'op' key — got {cond!r}")
    op = cond["op"]
    if op not in OPS:
        raise ValueError(f"unknown condition op '{op}' — allowed: {sorted(OPS)}")
    if op in ("and", "or") and len(cond.get("children") or []) < 2:
        raise ValueError(f"'{op}' needs at least 2 children")
    if op == "not" and cond.get("child") is None:
        raise ValueError("'not' needs a 'child'")
    vals = _eval_value(cond, computed)
    return vals.fillna(0.0).eq(1.0)


# ── human-readable description ────────────────────────────────────────────────

def _operand_text(operand) -> str:
    if isinstance(operand, dict):
        if "const" in operand:
            v = operand["const"]
            return f"{v:g}" if isinstance(v, (int, float)) else str(v)
        if "series" in operand:
            name = operand["series"]
            params = operand.get("params") or {}
            known = I.PARAM_SPECS.get(name, {})
            keys = {k: v for k, v in params.items() if k in known}
            text = f"{name}({', '.join(f'{k}={v}' for k, v in keys.items())})" if keys else name
            if operand.get("shift"):
                text += f" [shift {operand['shift']}]"
            return text
    return repr(operand)


def describe(cond, indent=0) -> str:
    """Readable multi-line summary of the rules, shown before a run."""
    pad = "  " * indent
    if not isinstance(cond, dict) or "op" not in cond:
        return f"{pad}<invalid {cond!r}>"
    op = cond["op"]
    if op in ("and", "or"):
        label = OP_LABELS[op]
        lines = [f"{pad}{label} of:"]
        for child in cond.get("children", []):
            lines.append(describe(child, indent + 1))
        return "\n".join(lines)
    if op == "not":
        inner = describe(cond.get("child", {}), 0).strip()
        return f"{pad}NOT ({inner})"
    if op in ("gt", "gte", "lt", "lte", "eq"):
        return f"{pad}{_operand_text(cond.get('left'))} {OP_LABELS[op]} {_operand_text(cond.get('right'))}"
    if op in ("crosses_above", "crosses_below"):
        return f"{pad}{_operand_text(cond.get('a'))} {OP_LABELS[op]} {_operand_text(cond.get('b'))}"
    if op == "within":
        return (f"{pad}{_operand_text(cond.get('a'))} is between "
                f"{_operand_text(cond.get('lo'))} and {_operand_text(cond.get('hi'))}")
    return f"{pad}<unhandled op {op}>"


# ── validation ────────────────────────────────────────────────────────────────

def validate(cond, available_series: set[str], depth: int = 0) -> list[str]:
    """Structural + referential validation. Returns a list of error strings
    (empty = valid). Never executes user code."""
    errors: list[str] = []
    if depth > MAX_DEPTH:
        return [f"condition nesting deeper than {MAX_DEPTH} levels"]
    if not isinstance(cond, dict) or "op" not in cond:
        return [f"condition is not an op-dict: {cond!r}"]
    op = cond["op"]
    if op not in OPS:
        return [f"unknown condition op '{op}'"]

    if op in ("and", "or"):
        children = cond.get("children") or []
        if len(children) < 2:
            errors.append(f"'{op}' needs at least 2 children")
        for c in children:
            errors += validate(c, available_series, depth + 1)
        return errors

    if op == "not":
        if "child" not in cond:
            errors.append("'not' needs a 'child'")
        else:
            errors += validate(cond["child"], available_series, depth + 1)
        return errors

    if op in ("gt", "gte", "lt", "lte", "eq"):
        slots = ("left", "right")
    elif op in ("crosses_above", "crosses_below"):
        slots = ("a", "b")
    else:  # within
        slots = ("a", "lo", "hi")
    for slot in slots:
        operand = cond.get(slot)
        if not isinstance(operand, dict):
            errors.append(f"{op}: slot '{slot}' is missing or not an operand")
            continue
        if "const" in operand:
            unknown = set(operand) - {"const"}
            if unknown:
                errors.append(f"{op}: operand '{slot}' has unknown key(s) "
                              f"{sorted(unknown)} — const operands allow only 'const'")
            continue
        if "series" not in operand:
            errors.append(f"{op}: slot '{slot}' needs 'series' or 'const'")
            continue
        unknown = set(operand) - {"series", "params", "shift"}
        if unknown:
            errors.append(
                f"{op}: operand '{slot}' has unknown key(s) {sorted(unknown)} — "
                "series operands allow only 'series', 'params' and 'shift' "
                "(arithmetic operators are not supported)")
        shift = operand.get("shift")
        if shift is not None and (not isinstance(shift, int)
                                  or isinstance(shift, bool) or shift < 1):
            errors.append(f"{op}: operand '{slot}' 'shift' must be an integer ≥ 1, "
                          f"got {shift!r}")
        name = operand["series"]
        known_raw = name in I.RAW_SERIES
        if name not in I.SERIES and not known_raw:
            errors.append(f"{op}: unknown indicator '{name}'")
        elif name not in available_series and not known_raw:
            errors.append(f"{op}: indicator '{name}' is not in the experiment's "
                          f"computed-series list — add it to the config's indicators")
        params = operand.get("params") or {}
        for pk, pv in params.items():
            spec = I.PARAM_SPECS.get(name, {}).get(pk)
            if spec is None:
                errors.append(f"{op}: indicator '{name}' has no parameter '{pk}'")
            elif spec["type"] == "int" and not isinstance(pv, int):
                errors.append(f"{op}: parameter '{pk}' of '{name}' must be an integer")
            elif spec["type"] == "float" and not isinstance(pv, (int, float)):
                errors.append(f"{op}: parameter '{pk}' of '{name}' must be numeric")
            elif spec.get("min") is not None and isinstance(pv, (int, float)) and pv < spec["min"]:
                errors.append(f"{op}: parameter '{pk}' of '{name}' must be ≥ {spec['min']}")
    return errors
