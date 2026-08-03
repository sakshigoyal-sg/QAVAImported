"""
Excel Count Verification Tests
Verifies that row counts in each downloaded Excel file match the stats shown on the portal.
Run with: python -m pytest tests/test_excel_counts.py -v
"""
import sys, os, tempfile, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


# ─── Shared helpers ──────────────────────────────────────────────────────────

def _count_data_rows(wb, sheet_name):
    """Return data rows (excludes header row 1)."""
    ws = wb[sheet_name]
    return ws.max_row - 1  # subtract header


def _cell_value(wb, sheet_name, row, col):
    return wb[sheet_name].cell(row=row, column=col).value


# ─────────────────────────────────────────────────────────────────────────────
# 1. TEST GENERATOR  (core/output_builder.py)
# ─────────────────────────────────────────────────────────────────────────────

def _make_tg_data(num_scenarios=3, tcs_per_scenario=4, steps_per_tc=3):
    """Create minimal mock data for the Test Generator Excel builder."""
    scenarios = [
        {"scenario_id": f"SC-{i:02d}", "scenario_name": f"Scenario {i}",
         "pillar": "Functional", "priority": "High",
         "business_objective": "Test objective",
         "estimated_duration_mins": 15}
        for i in range(1, num_scenarios + 1)
    ]
    test_cases = []
    tc_counter = 1
    for sc in scenarios:
        for _ in range(tcs_per_scenario):
            tc = {
                "tc_id": f"TC-{tc_counter:03d}",
                "scenario_id": sc["scenario_id"],
                "tc_name": f"Test Case {tc_counter}",
                "test_type": "Positive",
                "priority": "High",
                "pillar": "Functional",
                "requirement_id": f"REQ-{tc_counter:03d}",
                "l2_process": "L2 Process",
                "preconditions": ["User is logged in"],
                "steps": [
                    {"step_no": s, "action": f"Action {s}",
                     "navigation_path": f"Nav {s}", "ui_element": "Button",
                     "test_data": "data", "expected_result": f"Result {s}"}
                    for s in range(1, steps_per_tc + 1)
                ],
                "client_specific": "NO",
                "tpl_applicable": "NO",
                "coverage_status": "OK",
                "automation_feasibility": "High",
            }
            test_cases.append(tc)
            tc_counter += 1

    num_tcs = len(test_cases)
    total_steps = num_tcs * steps_per_tc

    generation_stats = {
        "test_cases_count": num_tcs,
        "scenarios_count": num_scenarios,
        "positive_count": num_tcs,
        "negative_count": 0,
        "boundary_count": 0,
        "security_count": 0,
        "requirements_covered": num_tcs,
    }

    requirements = {"functional_requirements": [
        {"id": f"REQ-{i:03d}", "description": f"Req {i}", "process_id": "P1",
         "acceptance_criteria": "AC"}
        for i in range(1, num_tcs + 1)
    ]}

    test_data = {
        "generation_stats": generation_stats,
        "test_scenarios": scenarios,  # builder reads "test_scenarios" key
        "test_cases": test_cases,
        "requirements": requirements,
    }
    return test_data, num_scenarios, num_tcs, total_steps


class TestTestGeneratorExcel:
    def setup_method(self):
        from openpyxl import load_workbook
        from core.output_builder import build_excel

        self.test_data, self.num_scenarios, self.num_tcs, self.total_steps = \
            _make_tg_data(num_scenarios=3, tcs_per_scenario=4, steps_per_tc=3)

        requirements = self.test_data.get("requirements", {})
        params = {"module": "SCM", "oracle_release": "26A", "doc_type": "FDD", "filename": "test.pdf"}
        with tempfile.TemporaryDirectory() as tmpdir:
            path = build_excel(requirements, self.test_data, params, "test-job-id-1234", tmpdir)
            self.wb = load_workbook(path)

    def test_summary_sheet_exists(self):
        assert "Summary" in self.wb.sheetnames

    def test_scenarios_row_count_matches(self):
        rows = _count_data_rows(self.wb, "Test Scenarios")
        assert rows == self.num_scenarios, \
            f"Test Scenarios sheet: expected {self.num_scenarios} rows, got {rows}"

    def test_tc_sheet_has_one_row_per_step(self):
        """
        KNOWN DESIGN: Test Cases sheet writes 1 row per STEP (UAT execution format).
        Portal shows test_cases_count=12, but the sheet has 36 rows (12 TC × 3 steps).
        This test documents the intentional design, NOT a bug.
        """
        rows = _count_data_rows(self.wb, "Test Cases")
        assert rows == self.total_steps, \
            f"Test Cases sheet: expected {self.total_steps} step-rows, got {rows}"
        # Verify first TC fills only first row with TC-level data
        tc_id_col1 = _cell_value(self.wb, "Test Cases", row=2, col=1)  # TC ID
        tc_id_col2 = _cell_value(self.wb, "Test Cases", row=3, col=1)  # should be blank (same TC)
        assert tc_id_col1 is not None and tc_id_col1 != "", "First step should have TC ID"
        assert tc_id_col2 == "" or tc_id_col2 is None, "Second step row should leave TC ID blank"

    def test_traceability_matrix_one_row_per_tc(self):
        rows = _count_data_rows(self.wb, "Traceability Matrix")
        assert rows == self.num_tcs, \
            f"Traceability Matrix: expected {self.num_tcs} rows, got {rows}"

    def test_test_data_guide_one_row_per_tc(self):
        rows = _count_data_rows(self.wb, "Test Data Guide")
        assert rows == self.num_tcs, \
            f"Test Data Guide: expected {self.num_tcs} rows, got {rows}"

    def test_summary_stats_match_portal_values(self):
        """Summary sheet stat tiles (rows 4-5) must contain the portal-matching TC count."""
        ws = self.wb["Summary"]
        # Stat tiles: row 4 = labels, row 5 = values; col 2 = "Total Test Cases"
        tc_tile_value = ws.cell(row=5, column=2).value
        assert tc_tile_value == self.num_tcs, \
            f"Summary stat tile (row 5, col 2) should be test_cases_count={self.num_tcs}, got {tc_tile_value}"


# ─────────────────────────────────────────────────────────────────────────────
# 2. FDD GENERATOR  (generators/fdd_excel_export.py)
# ─────────────────────────────────────────────────────────────────────────────

def _make_fdd_data(num_frs=5, num_bps=3, num_tcs=8, num_sources=2):
    frs = [
        {"id": f"FR-{i:02d}", "title": f"FR {i}", "description": f"Desc {i}",
         "business_rule": "Rule", "acceptance_criteria": ["AC1"], "dependencies": [],
         "priority": "High", "source_file": "doc.pdf"}
        for i in range(1, num_frs + 1)
    ]
    bps = [
        {"id": f"BP-{i:02d}", "name": f"BP {i}", "description": f"Desc {i}",
         "actors_roles": ["Role A"], "trigger": "Event",
         "steps": ["Step 1", "Step 2"], "expected_outcome": "Done",
         "exceptions": [], "source_file": "doc.pdf"}
        for i in range(1, num_bps + 1)
    ]
    tcs = [
        {"tc_id": f"TC-{i:03d}", "title": f"TC {i}", "related_fr_id": f"FR-{i:02d}",
         "process_area": "Area", "test_type": "Positive",
         "preconditions": ["Login"],
         "steps": [{"step_no": s, "action": f"Act {s}", "expected_result": f"Res {s}"}
                   for s in range(1, 4)],
         "expected_result": "Pass", "pass_criteria": "All steps pass"}
        for i in range(1, num_tcs + 1)
    ]
    sources = [
        {"filename": f"file{i}.pdf", "file_type": "pdf",
         "extraction_method": "pdfplumber", "char_count": 5000,
         "status": "success", "error": None}
        for i in range(1, num_sources + 1)
    ]
    return {
        "project_name": "Test Project",
        "generated_date": "28 March 2026",
        "test_cases": tcs,
        "source_files": sources,
        "synthesis": {"functional_requirements": frs, "business_processes": bps},
        "stats": {
            "test_cases_count": num_tcs,
            "functional_requirements_count": num_frs,
            "business_processes_count": num_bps,
            "source_files_count": num_sources,
        }
    }, num_frs, num_bps, num_tcs, num_sources


class TestFDDExcel:
    def setup_method(self):
        from openpyxl import load_workbook
        from generators.fdd_excel_export import build_fdd_excel

        fdd_data, self.num_frs, self.num_bps, self.num_tcs, self.num_sources = \
            _make_fdd_data(num_frs=5, num_bps=3, num_tcs=8, num_sources=2)

        with tempfile.TemporaryDirectory() as tmpdir:
            path = build_fdd_excel(fdd_data, tmpdir, "fdd-job-1234")
            self.wb = load_workbook(path)

    def test_test_cases_sheet_one_row_per_tc(self):
        rows = _count_data_rows(self.wb, "Test Cases")
        assert rows == self.num_tcs, \
            f"FDD Test Cases: expected {self.num_tcs}, got {rows}"

    def test_functional_requirements_count(self):
        rows = _count_data_rows(self.wb, "Functional Requirements")
        assert rows == self.num_frs, \
            f"FDD FRs: expected {self.num_frs}, got {rows}"

    def test_business_processes_count(self):
        rows = _count_data_rows(self.wb, "Business Processes")
        assert rows == self.num_bps, \
            f"FDD BPs: expected {self.num_bps}, got {rows}"

    def test_source_files_count(self):
        rows = _count_data_rows(self.wb, "Source Files")
        assert rows == self.num_sources, \
            f"FDD Source Files: expected {self.num_sources}, got {rows}"


# ─────────────────────────────────────────────────────────────────────────────
# 3. IMPACT ANALYZER  (core/impact_output_builder.py)
# ─────────────────────────────────────────────────────────────────────────────

def _make_impact_data(num_modules=4, num_configs=3, num_integrations=2, num_regression=5):
    modules = [
        {"module_name": f"Module {i}", "severity": "High" if i <= 2 else "Medium",
         "impact_description": f"Impact {i}", "affected_features": ["F1", "F2"],
         "effort_estimate": "3 days", "navigation_path": "Nav > Path",
         "key_changes": ["Change 1"]}
        for i in range(1, num_modules + 1)
    ]
    configs = [
        {"config_area": f"Config {i}", "module": "HCM",
         "severity": "High" if i == 1 else "Medium",
         "description": f"Config desc {i}", "action_required": "Action",
         "navigation_path": "Nav"}
        for i in range(1, num_configs + 1)
    ]
    integrations = [
        {"integration_name": f"Integration {i}", "change_type": "Breaking" if i == 1 else "Enhanced",
         "severity": "High", "description": f"Intg desc {i}", "recommended_action": "Retest"}
        for i in range(1, num_integrations + 1)
    ]
    regression = [
        {"area": f"Regression Area {i}", "priority": "P1", "test_scenarios": ["TS1"],
         "estimated_effort": "1 day"}
        for i in range(1, num_regression + 1)
    ]
    stats = {
        "total_impacted_modules": num_modules,
        "high_severity_count": 2,
        "breaking_changes": 1,
        "total_regression_areas": num_regression,
        "total_actions": 3,
        "deprecated_items": 0,
    }
    analysis = {
        "stats": stats,
        "overall_risk": "High",
        "executive_summary": "High risk release.",
        "document_summary": "Summary text.",
        "impacted_modules": modules,
        "impacted_configurations": configs,
        "impacted_integrations": integrations,
        "regression_test_areas": regression,
        "recommended_actions": [],
    }
    return analysis, num_modules, num_configs, num_integrations, num_regression, stats


class TestImpactExcel:
    def setup_method(self):
        from openpyxl import load_workbook
        from core.impact_output_builder import build_impact_excel

        analysis, self.num_modules, self.num_configs, self.num_integrations, \
            self.num_regression, self.stats = _make_impact_data()
        params = {"oracle_release": "26A", "module": "HCM"}

        with tempfile.TemporaryDirectory() as tmpdir:
            path = build_impact_excel(analysis, params, "ia-job-1234", tmpdir)
            self.wb = load_workbook(path)

    def test_impacted_modules_count(self):
        rows = _count_data_rows(self.wb, "Impacted Modules")
        assert rows == self.num_modules, \
            f"Impacted Modules: expected {self.num_modules}, got {rows}"

    def test_configurations_count(self):
        rows = _count_data_rows(self.wb, "Configurations")
        assert rows == self.num_configs, \
            f"Configurations: expected {self.num_configs}, got {rows}"

    def test_portal_stat_high_severity_count(self):
        """Portal shows stats.high_severity_count — verify Excel summary row."""
        # Executive Summary sheet row 7 has stat tiles
        ws = self.wb["Executive Summary"]
        found = False
        for row in ws.iter_rows(min_row=6, max_row=8, values_only=True):
            for val in row:
                if val == self.stats["high_severity_count"]:
                    found = True
        assert found, \
            f"Executive Summary should contain high_severity_count={self.stats['high_severity_count']}"

    def test_portal_stat_total_modules(self):
        ws = self.wb["Executive Summary"]
        found = False
        for row in ws.iter_rows(min_row=6, max_row=8, values_only=True):
            for val in row:
                if val == self.num_modules:
                    found = True
        assert found, \
            f"Executive Summary should contain total_impacted_modules={self.num_modules}"


# ─────────────────────────────────────────────────────────────────────────────
# 4. VIDEO ANALYZER  (core/video_output_builder.py)
# ─────────────────────────────────────────────────────────────────────────────

def _make_video_data(num_steps=8, num_raw_steps=12):
    steps = [
        {"step_no": i, "timestamp": f"0:{i:02d}", "action": f"Action {i}",
         "navigation_path": "Nav", "ui_element": "Button",
         "test_data": "data", "expected_result": f"Result {i}"}
        for i in range(1, num_steps + 1)
    ]
    raw_steps = [
        {"step_no": i, "timestamp": f"0:{i:02d}", "screen_name": "Screen",
         "action": f"Raw action {i}", "navigation_path": "Nav",
         "ui_element": "Field", "test_data_entered": "val", "observed_state": "OK"}
        for i in range(1, num_raw_steps + 1)
    ]
    test_case = {
        "test_case_name": "TC Video Test",
        "oracle_module": "SCM",
        "process_name": "Purchase Order",
        "test_type": "Positive",
        "priority": "High",
        "automation_feasibility": "Medium",
        "video_duration": "00:02:00",
        "frames_analyzed": 48,
        "total_steps": num_steps,
        "actual_result_from_video": "OK",
        "expected_final_outcome": "PO Created",
        "automation_notes": "Automatable",
        "notes": "None",
        "preconditions": ["User logged in", "Supplier exists"],
        "steps": steps,
        "raw_steps": raw_steps,
        "test_data_summary": {"PO Number": "PO-001", "Supplier": "ACME"},
    }
    return test_case, num_steps, num_raw_steps


class TestVideoExcel:
    def setup_method(self):
        from openpyxl import load_workbook
        from core.video_output_builder import build_video_excel

        test_case, self.num_steps, self.num_raw_steps = _make_video_data()
        params = {"provider": "anthropic", "model": "claude-sonnet-4-5", "filename": "test.webm"}

        with tempfile.TemporaryDirectory() as tmpdir:
            path = build_video_excel(test_case, params, "vc-job-1234", tmpdir)
            self.wb = load_workbook(path)

    def test_test_steps_count_matches_portal_steps_count(self):
        """Portal shows stats.steps_count = len(steps). Excel Test Steps should match."""
        rows = _count_data_rows(self.wb, "Test Steps")
        assert rows == self.num_steps, \
            f"Test Steps: expected {self.num_steps} (portal steps_count), got {rows}"

    def test_raw_vision_steps_count(self):
        rows = _count_data_rows(self.wb, "Raw Vision Steps")
        assert rows == self.num_raw_steps, \
            f"Raw Vision Steps: expected {self.num_raw_steps}, got {rows}"

    def test_test_data_summary_rows(self):
        """Test Data sheet should have one row per field in test_data_summary dict."""
        rows = _count_data_rows(self.wb, "Test Data")
        assert rows == 2, f"Test Data: expected 2 rows (PO Number, Supplier), got {rows}"

    def test_summary_sheet_has_step_count(self):
        """Test Case Summary sheet should record total_steps matching portal."""
        ws = self.wb["Test Case Summary"]
        found = False
        for row in ws.iter_rows(values_only=True):
            for val in row:
                if val == str(self.num_steps):
                    found = True
        assert found, f"Test Case Summary should contain total_steps={self.num_steps}"


# ─────────────────────────────────────────────────────────────────────────────
# 5. CONFIG REVIEWER  (core/config_output_builder.py)
# ─────────────────────────────────────────────────────────────────────────────

def _make_config_data(num_items=10, num_tbd=3, num_high_risk=2, num_tcs=6):
    config_items = []
    for i in range(1, num_items + 1):
        is_tbd = i <= num_tbd
        is_hr = i <= num_high_risk
        config_items.append({
            "sheet": f"Sheet{i}", "parameter": f"Param {i}",
            "value": "" if is_tbd else f"Value {i}",
            "status": "TBD" if is_tbd else "Configured",
            "notes": "", "is_tbd": is_tbd, "is_high_risk": is_hr,
        })

    workbook_data = {
        "module_detected": "HCM",
        "filename": "HCM_Config.xlsx",
        "is_config_workbook": True,
        "config_items_count": num_items,
        "sheet_names": ["Setup", "Payroll", "Benefits"],
        "config_items": config_items,
    }
    validation = {
        "completeness_score": 70,
        "status": "PARTIALLY COMPLETE",
        "total_items": num_items,
        "configured_items": num_items - num_tbd,
        "tbd_count": num_tbd,
        "high_risk_tbd_count": num_high_risk,
        "issues": ["Missing mandatory field X"],
        "missing_mandatory_fields": ["Field X"],
        "high_risk_tbd_items": config_items[:num_high_risk],
    }
    test_cases = [
        {"tc_id": f"CTC-{i:03d}", "tc_name": f"Config TC {i}",
         "module": "HCM", "sub_module": "Payroll",
         "test_type": "Positive" if i % 2 else "Validation",
         "priority": "High",
         "objective": f"Verify config {i}",
         "preconditions": "User logged in",
         "steps": [{"step_no": s, "action": f"Step {s}", "expected": f"Result {s}"}
                   for s in range(1, 3)],
         "expected_result": "Config applied",
         "source": f"Param {i}"}
        for i in range(1, num_tcs + 1)
    ]
    return workbook_data, validation, test_cases, num_items, num_tbd, num_high_risk, num_tcs


class TestConfigExcel:
    def setup_method(self):
        from openpyxl import load_workbook
        from core.config_output_builder import build_config_excel

        workbook_data, validation, test_cases, self.num_items, self.num_tbd, \
            self.num_high_risk, self.num_tcs = _make_config_data()

        with tempfile.TemporaryDirectory() as tmpdir:
            path = build_config_excel(workbook_data, validation, test_cases,
                                       impact=None, output_dir=tmpdir)
            self.wb = load_workbook(path)

    def test_config_items_sheet_count(self):
        """Portal shows total_items. Config Items sheet should have same count."""
        rows = _count_data_rows(self.wb, "Config Items")
        assert rows == self.num_items, \
            f"Config Items: expected {self.num_items}, got {rows}"

    def test_test_cases_sheet_one_row_per_tc(self):
        """Portal shows test_cases_count. Config Test Cases sheet should match."""
        rows = _count_data_rows(self.wb, "Config Test Cases")
        assert rows == self.num_tcs, \
            f"Config Test Cases: expected {self.num_tcs}, got {rows}"

    def test_high_risk_tbd_sheet_count(self):
        """High-Risk & TBD sheet — data starts at row 3 (row 1 is title, row 2 is header)."""
        ws = self.wb["High-Risk & TBD"]
        data_rows = ws.max_row - 2  # title row + header row
        expected = self.num_items  # items that have is_high_risk OR is_tbd
        # Our mock: 3 TBD (items 1-3), 2 high risk (items 1-2), union = items 1-3 = 3
        expected_union = self.num_tbd  # 1-3 are TBD, 1-2 are also high risk, union = 3
        assert data_rows == expected_union, \
            f"High-Risk & TBD: expected {expected_union} rows, got {data_rows}"

    def test_summary_sheet_stat_tiles(self):
        """Summary stat tiles row 4-5 should contain portal-matching values."""
        ws = self.wb["Summary"]
        # Tile values in row 5: [score/100, total_items, configured_items, tbd_count, high_risk, tests]
        row5_vals = [ws.cell(row=5, column=c).value for c in range(1, 7)]
        assert self.num_items in row5_vals, \
            f"Summary tile should have total_items={self.num_items}, got tiles: {row5_vals}"
        assert self.num_tcs in row5_vals, \
            f"Summary tile should have test_cases_count={self.num_tcs}, got tiles: {row5_vals}"
        assert self.num_tbd in row5_vals, \
            f"Summary tile should have tbd_count={self.num_tbd}, got tiles: {row5_vals}"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
