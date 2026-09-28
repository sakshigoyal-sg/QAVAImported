"""
Batch generate detailed test case steps for all KG test cases.
Uses Groq llama-3.3-70b for speed/cost. Output stored per-module in
knowledge_base/test_steps/{module_name}.json

Run:
  python3 scripts/generate_tc_steps.py             # all modules
  python3 scripts/generate_tc_steps.py --module "General Ledger"
  python3 scripts/generate_tc_steps.py --resume    # skip already-done modules
"""

import json, os, sys, time, argparse, sqlite3
from pathlib import Path
from typing import Optional

BASE = Path(__file__).parent.parent
sys.path.insert(0, str(BASE))

from core.database import DB_PATH

OUT_DIR   = BASE / "knowledge_base" / "test_steps"
BATCH_SZ  = 20          # TCs per API call
MODEL     = "openai/gpt-oss-120b"  # llama-3.3-70b-versatile retired from Groq's catalog (2026-09-27)
MAX_RETRIES = 3

GROQ_KEY = os.environ.get("GROQ_API_KEY") or ""


# ── Oracle Fusion 26B nav context ─────────────────────────────────────────────
MODULE_NAV = {
    "General Ledger":         "Navigator > Financials > General Accounting > Journals / Accounting Hub",
    "Accounts Payable":       "Navigator > Financials > Payables > Invoices / Payments",
    "Accounts Receivable":    "Navigator > Financials > Receivables > Billing / Receipts",
    "Fixed Assets":           "Navigator > Financials > Assets",
    "Cash Management":        "Navigator > Financials > Cash Management",
    "Expenses":               "Navigator > Financials > Expenses",
    "Financial Consolidation":"Navigator > Financials > Consolidation Hub",
    "Financial Reporting":    "Navigator > Financials > Financial Reporting Center",
    "Revenue Management":     "Navigator > Financials > Revenue Management",
    "Tax Management":         "Navigator > Financials > Tax",
    "Planning and Budgeting": "Navigator > Financials > Planning and Budgeting",
    "Recruiting":             "Navigator > My Team > Recruiting",
    "Payroll":                "Navigator > My Team > Payroll",
    "Benefits":               "Navigator > My Team > Benefits",
    "Compensation":           "Navigator > My Team > Compensation",
    "Absence Management":     "Navigator > My Team > Absence Management",
    "Learning and Development":"Navigator > My Team > Learning",
    "Talent Management":      "Navigator > My Team > Performance / Goals",
    "HR":                     "Navigator > My Team > Workforce Management",
    "Inventory Management":   "Navigator > Supply Chain Execution > Inventory Management",
    "Order Management":       "Navigator > Order Management > Orders",
    "Purchasing":             "Navigator > Procurement > Purchase Orders",
    "Receiving":              "Navigator > Supply Chain Execution > Receiving",
    "Transportation Management":"Navigator > Logistics > Transportation",
    "Manufacturing":          "Navigator > Manufacturing > Work Orders",
    "Quality Management":     "Navigator > Manufacturing > Quality",
    "Supply Planning":        "Navigator > Supply Chain Planning > Supply Planning",
    "Project Management":     "Navigator > Projects > Project Management",
    "Project Billing":        "Navigator > Projects > Project Billing",
    "Project Costing":        "Navigator > Projects > Project Costing",
    "Customer Data Management":"Navigator > Customer Experience > Customer Center",
    "Sales Force Automation": "Navigator > Customer Experience > Sales",
    "Field Service":          "Navigator > Customer Experience > Field Service",
    "Help Desk":              "Navigator > Customer Experience > Help Desk",
}

SYSTEM_PROMPT = """You are an Oracle Fusion Cloud QA expert specializing in Oracle Fusion 26B (released 2026).
Generate detailed, actionable test case steps for Oracle Fusion 26B using the Redwood UI.

For EACH test case return a JSON object with:
- "tc_name": exact test case name provided
- "preconditions": list of 2-4 prerequisite strings
- "steps": list of step objects, each with:
  - "step_no": integer
  - "action": what the tester does (imperative, specific)
  - "navigation": Oracle Fusion menu path (e.g. "Navigator > Financials > General Accounting > Journals")
  - "expected_result": what should happen
- "test_data": object with key field values needed (e.g. {"Journal Source": "Manual", "Currency": "USD"})
- "expected_final_outcome": one sentence summary of pass condition

Rules:
- Steps must be specific to Oracle Fusion 26B Redwood UI
- Include exact field names, button labels, and navigation paths
- Positive TCs: happy path with valid data
- Negative TCs: boundary/error conditions, invalid data
- Boundary TCs: edge values (max length, zero, limits)
- Return ONLY a JSON array, no markdown, no explanation
"""


def _groq_call(messages: list, max_tokens: int = 4000) -> str:
    import urllib.request, urllib.error
    payload = json.dumps({
        "model": MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }).encode()
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=payload,
        headers={
            "Authorization": f"Bearer {GROQ_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read())["choices"][0]["message"]["content"]


def _load_oracle_docs_context(module_name: str) -> str:
    """Load oracle_docs KB entries for this module as context (max ~2000 chars)."""
    docs_dir = BASE / "knowledge_base" / "oracle_docs"
    if not docs_dir.exists():
        return ""
    snippets = []
    module_lower = module_name.lower()
    for f in docs_dir.glob("*.json"):
        try:
            d = json.loads(f.read_text())
            meta = d.get("meta", {})
            m = (meta.get("module", "") or meta.get("guide_title", "") or "").lower()
            if module_lower not in m and m not in module_lower:
                continue
            content = d.get("content", "")[:400]
            if content:
                snippets.append(content)
            if len(snippets) >= 4:
                break
        except Exception:
            pass
    return "\n\n".join(snippets)[:2000]


def generate_steps_for_batch(module_name: str, tc_names: list[str], nav: str, doc_ctx: str) -> dict:
    """Call Groq and return {tc_name: step_data} for a batch."""
    tc_list = json.dumps(tc_names, indent=2)
    user_msg = f"""Module: {module_name}
Oracle Fusion 26B Navigation: {nav}
{f'Oracle Documentation Context:{chr(10)}{doc_ctx}{chr(10)}' if doc_ctx else ''}

Generate steps for these {len(tc_names)} test cases:
{tc_list}

Return a JSON object: {{"test_cases": [{{...}}, ...]}} where each item has tc_name, preconditions, steps, test_data, expected_final_outcome.
"""
    for attempt in range(MAX_RETRIES):
        try:
            raw = _groq_call([
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_msg},
            ], max_tokens=min(4000, len(tc_names) * 250))

            parsed = json.loads(raw)
            items = parsed.get("test_cases", parsed) if isinstance(parsed, dict) else parsed
            if not isinstance(items, list):
                items = list(parsed.values())[0] if isinstance(parsed, dict) else []

            return {item["tc_name"]: item for item in items if isinstance(item, dict) and "tc_name" in item}
        except Exception as e:
            if attempt < MAX_RETRIES - 1:
                time.sleep(2 ** attempt)
            else:
                print(f"  [WARN] batch failed after {MAX_RETRIES} attempts: {e}")
                return {}
    return {}


def process_module(module_name: str, tc_names: list[str], resume: bool) -> dict:
    out_file = OUT_DIR / f"{module_name.replace('/', '-').replace(' ', '_')}.json"

    # Load existing
    existing: dict = {}
    if out_file.exists():
        try:
            existing = json.loads(out_file.read_text())
        except Exception:
            pass

    if resume and len(existing) >= len(tc_names) * 0.8:
        print(f"  SKIP {module_name} ({len(existing)} steps cached)")
        return existing

    # Filter TCs that still need steps
    pending = [n for n in tc_names if n not in existing]
    if not pending:
        return existing

    nav = MODULE_NAV.get(module_name, f"Navigator > {module_name}")
    doc_ctx = _load_oracle_docs_context(module_name)

    print(f"  Generating steps for {len(pending)} TCs in '{module_name}'...")

    for i in range(0, len(pending), BATCH_SZ):
        batch = pending[i:i + BATCH_SZ]
        result = generate_steps_for_batch(module_name, batch, nav, doc_ctx)
        existing.update(result)
        matched = sum(1 for n in batch if n in result)
        print(f"    batch {i//BATCH_SZ+1}: {matched}/{len(batch)} matched")
        time.sleep(0.5)  # polite rate limit

    # Save
    out_file.write_text(json.dumps(existing, indent=2, ensure_ascii=False))
    return existing


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--module", help="Process only this module")
    parser.add_argument("--resume", action="store_true", help="Skip modules already mostly done")
    parser.add_argument("--stats", action="store_true", help="Just print coverage stats")
    args = parser.parse_args()

    if not GROQ_KEY:
        print("ERROR: GROQ_API_KEY not set")
        sys.exit(1)

    # Load all TCs from KG grouped by module
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT tc.name, tc.props_json,
               m.name as module_name
        FROM kg_entities tc
        JOIN kg_edges e ON e.from_id = tc.id
            AND e.relation IN ('TESTS', 'belongs_to', 'BELONGS_TO')
        JOIN kg_entities m ON m.id = e.to_id AND m.type = 'module'
        WHERE tc.type = 'test_case'
        ORDER BY m.name, tc.name
    """).fetchall()
    conn.close()

    by_module: dict = {}
    for r in rows:
        mn = r["module_name"]
        by_module.setdefault(mn, []).append(r["name"])

    # Load KB steps already available
    kb_steps: set = set()
    kb_dir = BASE / "knowledge_base" / "test_generation"
    for kf in kb_dir.glob("*.json"):
        try:
            kb = json.loads(kf.read_text())
            for tc in kb.get("test_cases", []):
                if isinstance(tc, dict) and tc.get("steps"):
                    name = tc.get("tc_name") or tc.get("name") or ""
                    if name:
                        kb_steps.add(name)
        except Exception:
            pass

    if args.stats:
        total = sum(len(v) for v in by_module.values())
        generated = sum(
            len(json.loads(f.read_text()))
            for f in OUT_DIR.glob("*.json")
        )
        print(f"\n{'='*50}")
        print(f"Total TCs in KG:          {total:>6}")
        print(f"Steps from KB files:      {len(kb_steps):>6}")
        print(f"Steps generated (cached): {generated:>6}")
        total_with = len(kb_steps) + generated
        print(f"Total with steps:         {total_with:>6} ({total_with/total*100:.1f}%)")
        print(f"Still need steps:         {max(0,total-total_with):>6}")
        print(f"{'='*50}\n")
        return

    target_modules = [args.module] if args.module else sorted(by_module.keys())
    total_generated = 0

    print(f"\nGenerating steps for {sum(len(by_module[m]) for m in target_modules if m in by_module)} TCs"
          f" across {len(target_modules)} modules using Groq {MODEL}\n")

    for module_name in target_modules:
        if module_name not in by_module:
            print(f"  [SKIP] module '{module_name}' not in KG")
            continue
        tc_names = by_module[module_name]
        print(f"\n[{target_modules.index(module_name)+1}/{len(target_modules)}] {module_name} ({len(tc_names)} TCs)")
        result = process_module(module_name, tc_names, resume=args.resume)
        new_with_steps = sum(1 for n in tc_names if n in result and result[n].get("steps"))
        total_generated += new_with_steps
        print(f"  → {new_with_steps}/{len(tc_names)} with steps")

    print(f"\n✓ Done. {total_generated} test cases now have generated steps.")
    print("Run with --stats to see full coverage summary.")


if __name__ == "__main__":
    main()
