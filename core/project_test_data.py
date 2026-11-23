"""Per-project tailoring of generic sample values in test-case text (display time only)."""
import json
import re
from pathlib import Path
from typing import Any, List, Tuple

_DIR = Path(__file__).resolve().parent.parent / "data" / "test_data_tailoring"
_cache: dict = {}
_TEXT_KEYS = ("action", "ui_element", "test_data", "expected_result", "navigation_path")
_EMPTY_VALUES = {"none", "n/a", "na", "-", "null"}


def _rules(project_id) -> List[Tuple[re.Pattern, str]]:
    key = str(project_id)
    if key not in _cache:
        f = _DIR / f"project_{key}.json"
        try:
            raw = json.loads(f.read_text()).get("rules", []) if f.exists() else []
        except (OSError, ValueError):
            raw = []
        _cache[key] = [(re.compile(r["pattern"]), r["replace"]) for r in raw]
    return _cache[key]


_ENTITIES = {"US01": ("SMBC US01", "USD", "$"), "DE01": ("SMBC DE01", "EUR", "\u20ac"),
             "UK01": ("SMBC UK01", "GBP", "\u00a3"), "IN01": ("SMBC IN01", "INR", "\u20b9")}


def _variant(text: str, variant) -> str:
    ent = _ENTITIES.get((variant or {}).get("entity"))
    if not ent:
        return text
    ledger, ccy, sym = ent
    text = text.replace("SMBC US01", ledger)
    ent_code = (variant or {}).get("entity")
    method = {"DE01": "SEPA credit transfer", "IN01": "NEFT", "UK01": "bank transfer"}.get(ent_code)
    if method:
        text = re.sub(r"\bACH\b|\bWire Transfer\b", method, text)
    if ent_code == "IN01":
        text = text.replace("Tax Regime: US Federal; Federal Income Tax", "Tax Regime: India TDS")
    elif ent_code in ("DE01", "UK01"):
        text = text.replace("Tax Regime: US Federal; Federal Income Tax", "Tax Regime: VAT")
    text = re.sub(r"\bUSD_(?=Q)", ccy + "_", text)
    text = re.sub(r"(?i)(currency to )(?:USD|EUR|GBP|INR)\b", lambda m: m.group(1) + ccy, text)
    text = re.sub(r"\bUSD\b", ccy, text)
    return re.sub(r"\$(?=\d)", sym, text)


def tailor_text(text: Any, project_id, variant=None) -> Any:
    if not isinstance(text, str):
        return text
    for pat, repl in _rules(project_id):
        text = pat.sub(repl, text)
    return _variant(text, variant)


def tailor_steps(steps: list, project_id, variant=None) -> list:
    out = []
    for st in steps or []:
        if not isinstance(st, dict):
            out.append(st)
            continue
        st = dict(st)
        for k in _TEXT_KEYS:
            st[k] = tailor_text(st.get(k), project_id, variant) if st.get(k) is not None else st.get(k)
        if str(st.get("test_data") or "").strip().lower() in _EMPTY_VALUES:
            st["test_data"] = ""
        out.append(st)
    return out


def tailor_preconditions(items: list, project_id, variant=None) -> list:
    if isinstance(items, str):
        items = [items]
    out = [tailor_text(i, project_id, variant) for i in (items or [])]
    ent = _ENTITIES.get((variant or {}).get("entity"))
    if ent:
        line = f"Entity under test: {ent[0]}, ledger currency {ent[1]}"
        if variant.get("extra"):
            line += f"; {variant['extra']}"
        out.insert(0, line)
    return out


_overlay_cache: dict = {}


def case_overlay(project_id, kb_name: str) -> dict:
    """Project-authored steps/preconditions for a case whose shared source text is too thin."""
    key = str(project_id)
    if key not in _overlay_cache:
        f = _DIR / f"project_{key}_steps.json"
        try:
            _overlay_cache[key] = json.loads(f.read_text()).get("cases", {}) if f.exists() else {}
        except (OSError, ValueError):
            _overlay_cache[key] = {}
    return _overlay_cache[key].get(kb_name) or {}
