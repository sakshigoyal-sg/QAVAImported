"""Build the module test-case export records (CR-06): merges knowledge-graph rows with the steps
looked up from the KB, extracted from app.py's kg_module_tc_download."""
import json as _json
from typing import Dict, List

COLS = ["TC ID", "Test Case", "Sub Module", "Module", "Pillar", "Release",
        "Type", "Priority", "Preconditions", "Test Steps", "Expected Outcome",
        "Test Data", "Source"]


def build_module_records(rows, steps_lookup: Dict[str, dict], module_name: str) -> List[dict]:
    """One export record per KG test-case row, enriched with its KB steps, preconditions and data."""
    records: list = []
    for r in rows:
        p = _json.loads(r["props_json"] or "{}")
        name = r["name"]
        kb  = steps_lookup.get(name, {})

        steps_raw = kb.get("steps", [])
        if steps_raw and isinstance(steps_raw[0], dict):
            steps_text = "\n".join(
                f"Step {s.get('step_no','')}: {s.get('action','')} → {s.get('expected_result','')}"
                for s in steps_raw
            )
        elif steps_raw:
            steps_text = "\n".join(str(s) for s in steps_raw)
        else:
            steps_text = ""

        pre = kb.get("preconditions", [])
        if isinstance(pre, list):
            preconditions_text = "\n".join(f"• {p_}" for p_ in pre) if pre else ""
        else:
            preconditions_text = str(pre)

        # Format test data: dict → Key: Value per line
        td_raw = kb.get("test_data", "") or p.get("test_data", "")
        if isinstance(td_raw, dict):
            test_data_text = "\n".join(f"{k}: {v}" for k, v in td_raw.items() if v)
        elif isinstance(td_raw, str) and td_raw.startswith("{"):
            try:
                d = _json.loads(td_raw.replace("'", '"'))
                test_data_text = "\n".join(f"{k}: {v}" for k, v in d.items() if v)
            except Exception:
                test_data_text = td_raw
        else:
            test_data_text = str(td_raw) if td_raw else ""

        # Auto-generate TC ID if missing
        tc_id = kb.get("tc_id", "") or p.get("tc_id", "")
        if not tc_id:
            safe_mod_id = module_name[:3].upper().replace(" ", "")
            tc_id = f"{safe_mod_id}-{len(records)+1:04d}"

        # Derive scenario type from TC name
        tc_lower = name.lower()
        if "negative" in tc_lower:
            tc_type = "Negative"
            priority = "High"
        elif "boundary" in tc_lower:
            tc_type = "Boundary"
            priority = "Medium"
        else:
            tc_type = "Positive"
            priority = p.get("priority", "Medium")

        records.append({
            "TC ID":            tc_id,
            "Test Case":        name,
            "Sub Module":       kb.get("sub_module", ""),
            "Module":           p.get("module", module_name),
            "Pillar":           p.get("pillar", ""),
            "Release":          p.get("release", "26B"),
            "Type":             tc_type,
            "Priority":         priority,
            "Preconditions":    preconditions_text,
            "Test Steps":       steps_text,
            "Expected Outcome": kb.get("expected_outcome", "") or kb.get("expected_final_outcome", ""),
            "Test Data":        test_data_text,
            "Source": {
                "test_generation_kb": "Human-Validated KB",
                "generated_26b":      "Oracle 26B Templates",
                "readiness_docs":     "Oracle Readiness Docs",
            }.get(kb.get("_source", p.get("source", "")), kb.get("_source", p.get("source", "Oracle Readiness Docs"))),
        })
    return records
