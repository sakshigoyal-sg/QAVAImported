"""
Seed foundational E2E KB entries for every module missing from the knowledge base.
Run once:  python3 scripts/seed_e2e_kb.py

Creates one KB JSON per module under knowledge_base/test_generation/, then
re-seeds the Knowledge Graph so the scenario builder's KG traversal finds them.
"""
import json
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

KB_DIR   = Path(__file__).parent.parent / "knowledge_base" / "test_generation"
RELEASE  = "26B"
EXPIRES  = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
NOW      = datetime.now(timezone.utc).isoformat()

# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def entry(module, process, keywords, test_cases):
    kb_id = str(uuid.uuid4())
    safe  = module.replace(" ", "_")[:25]
    fname = KB_DIR / f"kb_{kb_id[:8]}_{safe}_{RELEASE}.json"
    doc = {
        "kb_id":            kb_id,
        "entry_type":       "test_generation",
        "created_at":       NOW,
        "source":           "manual",
        "oracle_version":   RELEASE,
        "confidence":       0.92,
        "verified_by_human": True,
        "expires_at":       EXPIRES,
        "usage_count":      0,
        "meta": {
            "module":          module,
            "oracle_release":  RELEASE,
            "doc_type":        "SIT",
            "provider":        "manual",
            "model":           "oracle-expert",
            "source_filename": "",
            "process_name":    process,
        },
        "keywords": keywords,
        "summary": {
            "test_cases_count": len(test_cases),
            "elapsed_seconds":  0,
            "provider":         "manual",
        },
        "test_cases": test_cases,
    }
    fname.write_text(json.dumps(doc, indent=2))
    print(f"  Created: {fname.name}  ({len(test_cases)} TCs)")
    return kb_id


def tc(tc_id, tc_name, test_type, priority, test_data, steps):
    return {
        "tc_id":     tc_id,
        "tc_name":   tc_name,
        "test_type": test_type,
        "priority":  priority,
        "test_data": test_data,
        "steps":     steps,
    }


def step(n, action, nav, expected):
    return {"step": n, "action": action, "navigation_path": nav, "expected_result": expected}


# ---------------------------------------------------------------------------
# Module KB entries
# ---------------------------------------------------------------------------

MODULES = []


# ── Purchasing ──────────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Purchasing",
    process="Procure-to-Pay",
    keywords=["purchasing", "procurement", "purchase order", "requisition", "p2p", "po", "buyer"],
    test_cases=[
        tc("PURCH-001", "Create and Submit Purchase Requisition",
           "Positive", "Critical",
           "BU: Vision Operations, Item: AS18947, Qty: 10, Price: 150, Requester: John Smith",
           [step(1, "Log in as Procurement Requester", "Navigator > Procurement > Self Service Procurement", "Self Service Procurement work area opens"),
            step(2, "Click 'Shop' then 'Create Requisition'", "Shopping > Create Requisition", "Create Requisition page opens"),
            step(3, "Enter item AS18947, Qty 10, UOM Each, Unit Price 150, BU Vision Operations", "Requisition Lines", "Line added — Amount 1500.00 displayed"),
            step(4, "Enter charge account and project details if applicable", "Charge Account field", "Charge account validated against CoA"),
            step(5, "Click 'Submit'. Confirm approval routing in workflow", "Submit > Confirm", "Requisition submitted — status: Pending Approval"),
            step(6, "Log in as Approver. Navigate to Worklist and approve requisition", "Navigator > Procurement > Purchasing > Requisitions", "Requisition status changes to Approved")]),
        tc("PURCH-002", "Create Purchase Order from Approved Requisition",
           "Positive", "Critical",
           "Approved Requisition: REQ-12345, Supplier: ABC Corp, Payment Terms: Net 30",
           [step(1, "Log in as Buyer. Navigate to Purchasing", "Navigator > Procurement > Purchasing", "Purchasing work area opens"),
            step(2, "Open 'Requisitions' tab — locate approved requisition REQ-12345", "Requisitions > Search", "Requisition REQ-12345 displayed with status Approved"),
            step(3, "Select requisition lines and click 'Autocreate Document' or 'Create Order'", "Actions > Autocreate Document", "Create Order page opens with requisition lines populated"),
            step(4, "Select Supplier: ABC Corp, Site: US-MAIN, Payment Terms: Net 30", "Supplier fields", "Supplier details applied to PO header"),
            step(5, "Review PO lines — verify item, qty, price, and delivery date", "PO Lines section", "All lines correct — total amount matches requisition"),
            step(6, "Click 'Submit'. PO routed for approval", "Submit", "PO status: Pending Approval. Approval notification sent to buyer's manager"),
            step(7, "Approver approves PO. Verify PO status changes to Open", "Worklist", "PO status: Open. PO number assigned (e.g. PO-26B-0042)")]),
        tc("PURCH-003", "Submit Purchase Order with Blocked Supplier",
           "Negative", "High",
           "Supplier: BLOCKED-SUPP (status: Inactive), Item: AS18947, Qty: 5",
           [step(1, "Log in as Buyer. Navigate to Create Purchase Order", "Navigator > Procurement > Purchasing > Purchase Orders", "Create Purchase Order page opens"),
            step(2, "Enter Supplier: BLOCKED-SUPP", "Supplier field", "Error message: Supplier is inactive or blocked — cannot create PO"),
            step(3, "Attempt to save the PO", "Save", "Save fails — validation error displayed. PO not created")]),
    ]
))

# ── Receiving ───────────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Receiving",
    process="Procure-to-Pay",
    keywords=["receiving", "receipt", "goods receipt", "grn", "receiving transaction", "p2p"],
    test_cases=[
        tc("RECV-001", "Create Standard Receipt Against Purchase Order",
           "Positive", "Critical",
           "PO: PO-26B-0042, Supplier: ABC Corp, Expected Qty: 10, Received Qty: 10",
           [step(1, "Log in as Receiving Agent. Navigate to Inventory > Receiving", "Navigator > Supply Chain Execution > Receiving", "Receiving work area opens"),
            step(2, "Click 'Receive' — search for PO number PO-26B-0042", "Receive Items > PO Number search", "PO lines displayed with expected quantities"),
            step(3, "Enter Received Qty: 10, Receipt Date: today, Location: M1-Seattle", "Receipt line fields", "Receipt quantity entered — amount calculated"),
            step(4, "Click 'Submit'", "Submit", "Receipt transaction posted — Receipt number assigned (e.g. RCV-26B-0110)"),
            step(5, "Verify 3-way match status in Accounts Payable", "Navigator > Payables > Invoices", "Invoice hold 'Quantity Ordered' cleared — invoice ready for payment")]),
        tc("RECV-002", "Receive Partial Quantity and Create Correction",
           "Positive", "High",
           "PO: PO-26B-0043, Expected Qty: 20, Received Qty: 12 (partial)",
           [step(1, "Log in as Receiving Agent. Open PO-26B-0043 in Receiving", "Navigator > Supply Chain Execution > Receiving", "PO lines displayed — Expected Qty: 20"),
            step(2, "Enter Received Qty: 12, submit receipt", "Receive Items", "Partial receipt posted — Receipt RCV-26B-0111 created"),
            step(3, "Verify PO line shows 12 received, 8 outstanding", "Purchase Order > Shipments tab", "Qty Received: 12, Qty Outstanding: 8"),
            step(4, "When remaining 8 units arrive, repeat receipt process", "Receive Items > PO-26B-0043", "Second receipt RCV-26B-0112 created — PO fully received")]),
        tc("RECV-003", "Attempt to Over-Receive Against Purchase Order",
           "Negative", "High",
           "PO: PO-26B-0042, Ordered Qty: 10, Attempted Receipt Qty: 15",
           [step(1, "Log in as Receiving Agent. Open PO-26B-0042 in Receiving", "Navigator > Supply Chain Execution > Receiving", "PO expected Qty: 10"),
            step(2, "Enter Received Qty: 15 and attempt to submit", "Receive Items > Qty field", "System displays over-receipt warning or error based on tolerance setup"),
            step(3, "Verify over-receipt tolerance enforcement", "Tolerance settings", "Receipt blocked or warning issued per PO over-receipt tolerance rule")]),
    ]
))

# ── Accounts Payable ────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Accounts Payable",
    process="Procure-to-Pay",
    keywords=["accounts payable", "ap", "invoice", "supplier invoice", "payment", "3-way match", "p2p", "payables"],
    test_cases=[
        tc("AP-001", "Enter Supplier Invoice and Complete 3-Way Match",
           "Positive", "Critical",
           "PO: PO-26B-0042, Receipt: RCV-26B-0110, Invoice #: INV-ABC-2026-001, Amount: 1500",
           [step(1, "Log in as AP Specialist. Navigate to Payables > Invoices > Create Invoice", "Navigator > Financials > Payables > Invoices", "Create Invoice page opens"),
            step(2, "Enter Supplier: ABC Corp, Invoice #: INV-ABC-2026-001, Invoice Date: today, Amount: 1500", "Invoice header fields", "Invoice header populated"),
            step(3, "Click 'Match to Purchase Order' — enter PO-26B-0042", "Match > Purchase Order", "PO lines displayed with quantity and price"),
            step(4, "Match invoice line to PO line and receipt RCV-26B-0110 — verify 3-way match", "Match lines", "3-way match validated — no holds applied"),
            step(5, "Click 'Validate'. Verify invoice status", "Validate", "Invoice status: Validated. Accounting entries generated in AP subledger"),
            step(6, "Click 'Post'. Accounting transferred to GL", "Post", "Invoice posted — liability entry created in General Ledger")]),
        tc("AP-002", "Create Payment for Approved Supplier Invoice",
           "Positive", "Critical",
           "Invoice: INV-ABC-2026-001, Payment Method: EFT, Bank Account: Chase-001, Due Date: 30 days",
           [step(1, "Log in as AP Manager. Navigate to Payables > Payments > Create Payment", "Navigator > Financials > Payables > Payments > Create Payment", "Create Payment page opens"),
            step(2, "Select Payment Method: EFT, Bank Account: Chase-001, Payment Date: today", "Payment header", "Payment header set"),
            step(3, "Select invoice INV-ABC-2026-001 for payment", "Available Invoices", "Invoice selected — payment amount 1500 populated"),
            step(4, "Click 'Submit'. Payment batch created and processed", "Submit", "Payment batch PAY-26B-0220 created — status: Processed"),
            step(5, "Verify payment status and remittance advice sent to supplier", "Payment details", "Payment cleared — remittance advice sent to ABC Corp. Invoice status: Paid")]),
        tc("AP-003", "Invoice with Price Variance Hold",
           "Negative", "High",
           "PO Unit Price: 150, Invoice Unit Price: 165 (10% variance, tolerance: 5%)",
           [step(1, "Enter supplier invoice with unit price 165 against PO with unit price 150", "Create Invoice > Match to PO", "Invoice line entered"),
            step(2, "Click Validate", "Validate", "Invoice held — 'Price Out of Tolerance' hold applied"),
            step(3, "Verify hold reason and resolve: update PO price or reject invoice line", "Holds tab", "Hold displayed with details — invoice cannot be paid until hold resolved")]),
    ]
))

# ── Accounts Receivable ─────────────────────────────────────────────────────
MODULES.append(entry(
    module="Accounts Receivable",
    process="Order-to-Cash",
    keywords=["accounts receivable", "ar", "autoinvoice", "invoice", "cash application", "receipt", "o2c", "receivables"],
    test_cases=[
        tc("AR-001", "Run AutoInvoice to Generate Invoice from Fulfilled Sales Order",
           "Positive", "Critical",
           "Sales Order: SO-26B-0055, Ship Date: today, Customer: Acme Corp, Amount: 5000",
           [step(1, "Log in as AR Specialist. Navigate to Receivables > Billing > Manage AutoInvoice Run Requests", "Navigator > Financials > Receivables > Billing", "Billing work area opens"),
            step(2, "Submit AutoInvoice Import Program — select Source: Order Management", "Scheduled Processes > AutoInvoice Import", "AutoInvoice process submitted — Process ID assigned"),
            step(3, "Monitor process completion. Navigate to Manage Transactions", "Manage Transactions", "Invoice created for SO-26B-0055 — Invoice #: AR-26B-0331"),
            step(4, "Open invoice AR-26B-0331. Verify customer, amount, tax, and due date", "Invoice details", "Invoice: Acme Corp, Amount 5000, Tax calculated, Due Date: 30 days from today"),
            step(5, "Submit invoice for approval. Approve and send to customer", "Submit for Approval > Approve > Print/Email", "Invoice emailed to Acme Corp — status: Open")]),
        tc("AR-002", "Apply Customer Payment Receipt to Open Invoice",
           "Positive", "Critical",
           "Customer: Acme Corp, Payment Amount: 5000, Payment Method: EFT, Invoice: AR-26B-0331",
           [step(1, "Log in as AR Specialist. Navigate to Receivables > Accounts Receivable > Create Receipt", "Navigator > Financials > Receivables > Accounts Receivable", "Create Receipt page opens"),
            step(2, "Enter Customer: Acme Corp, Amount: 5000, Receipt Date: today, Payment Method: EFT", "Receipt header", "Receipt header populated"),
            step(3, "Apply receipt to invoice AR-26B-0331", "Apply receipts > Select invoice AR-26B-0331", "Receipt applied — invoice balance: 0.00"),
            step(4, "Post receipt. Verify AR subledger accounting entries", "Post", "Receipt posted — Dr Bank, Cr AR. Subledger entries created"),
            step(5, "Verify invoice status is Closed", "Manage Transactions > Invoice AR-26B-0331", "Invoice status: Closed. AR balance reduced by 5000")]),
        tc("AR-003", "Apply Partial Payment with Remaining Balance on Invoice",
           "Positive", "High",
           "Invoice Amount: 5000, Payment Amount: 3000, Remaining: 2000",
           [step(1, "Create receipt for Acme Corp, Amount: 3000", "Create Receipt", "Receipt created"),
            step(2, "Apply receipt to invoice AR-26B-0331", "Apply > Invoice AR-26B-0331", "3000 applied — invoice remaining balance: 2000"),
            step(3, "Verify invoice status remains Open with partial balance", "Manage Transactions", "Invoice status: Open, Balance: 2000.00")]),
    ]
))

# ── Cash Management ─────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Cash Management",
    process="Bank Reconciliation",
    keywords=["cash management", "bank reconciliation", "bank statement", "reconciliation", "treasury", "payment clearing"],
    test_cases=[
        tc("CM-001", "Import Bank Statement and Perform Bank Reconciliation",
           "Positive", "Critical",
           "Bank: Chase-001, Statement Date: month-end, Transactions: 25, Total Credits: 50000, Total Debits: 45000",
           [step(1, "Log in as Cash Manager. Navigate to Cash Management > Bank Statements and Reconciliation", "Navigator > Financials > Cash Management > Bank Statements and Reconciliation", "Bank Statements and Reconciliation page opens"),
            step(2, "Click 'Load Bank Statements'. Select bank account Chase-001 and import statement file", "Load Bank Statements > Select file", "Bank statement imported — 25 transactions loaded"),
            step(3, "Run AutoReconciliation: Cash Management > Manage Bank Statement Reconciliation", "Auto Reconciliation", "AutoReconciliation matches transactions — 23 of 25 matched automatically"),
            step(4, "Manually reconcile remaining 2 unmatched transactions", "Unreconciled items", "Transactions matched — all 25 reconciled"),
            step(5, "Verify closing balance matches bank statement ending balance", "Reconciliation Summary", "Closing balance matches — no unreconciled differences"),
            step(6, "Mark statement as Reconciled", "Mark as Reconciled", "Statement status: Reconciled. Period ready to close")]),
        tc("CM-002", "Investigate Unreconciled Bank Statement Transaction",
           "Positive", "High",
           "Unmatched bank debit: 1200 (bank fee). No corresponding Oracle transaction.",
           [step(1, "Navigate to unreconciled items in bank statement", "Unreconciled Items", "Unmatched bank debit of 1200 displayed"),
            step(2, "Create Oracle cash transaction for bank fee", "Create Transaction > Miscellaneous Receipt/Payment", "Miscellaneous payment of 1200 created"),
            step(3, "Match bank statement line to newly created transaction", "Manual Match", "Transaction matched — reconciliation complete")]),
    ]
))

# ── Global Human Resources ──────────────────────────────────────────────────
MODULES.append(entry(
    module="Global Human Resources",
    process="Hire-to-Retire",
    keywords=["global human resources", "core hr", "human resources", "new hire", "employee", "worker", "person", "h2r", "hcm"],
    test_cases=[
        tc("GHR-001", "Create New Hire Record with Employment Information",
           "Positive", "Critical",
           "Worker: Sarah Johnson, DOB: 1990-05-15, Job: Software Engineer, Grade: G5, Location: Chicago, Start: 2026-08-01",
           [step(1, "Log in as HR Specialist. Navigate to My Client Groups > New Person", "Navigator > My Client Groups > Person Management > Create Person", "Create Person page opens"),
            step(2, "Enter Legal Name: Sarah Johnson, DOB: 15-May-1990, Gender: Female, National ID: SSN-123456789", "Personal Information", "Personal details entered and validated"),
            step(3, "Add Employment: Person Type: Employee, Start Date: 01-Aug-2026, Legal Employer: Vision Corp, BU: US Operations", "Employment Information", "Employment record created"),
            step(4, "Assign Job: Software Engineer, Grade: G5, Department: Engineering, Location: Chicago-IL", "Assignment section", "Job assignment created — position confirmed"),
            step(5, "Submit for approval. HR Manager approves", "Submit > Approve", "New hire record approved — Employee Number assigned: EMP-20260801-001"),
            step(6, "Verify worker appears in workforce directory with correct assignment", "Workforce Directory", "Employee Sarah Johnson visible — status: Active")]),
        tc("GHR-002", "Process Employee Termination and End Assignment",
           "Positive", "Critical",
           "Employee: EMP-2024-0088, Last Working Day: 2026-07-31, Reason: Resignation",
           [step(1, "Navigate to My Client Groups > Person Management. Search for EMP-2024-0088", "Person Management", "Employee record displayed"),
            step(2, "Select Terminate Employment. Enter Last Working Day: 31-Jul-2026, Termination Reason: Resignation", "Terminate Employment", "Termination details entered"),
            step(3, "End date benefits, compensation, and all active assignments", "Cascaded changes", "Benefits and compensation end-dated to 31-Jul-2026"),
            step(4, "Submit termination. Payroll notified for final pay calculation", "Submit", "Termination processed — Payroll notified for final pay"),
            step(5, "Verify employee status changes to Inactive on 01-Aug-2026", "Person Management", "Employee status: Inactive from 01-Aug-2026")]),
        tc("GHR-003", "Create New Hire Record with Missing Mandatory National ID",
           "Negative", "High",
           "Worker: James Brown, National ID: (blank), Start: 2026-08-01",
           [step(1, "Navigate to Create Person. Enter personal details without National ID", "Create Person > Personal Details", "Personal details entered — National ID field blank"),
            step(2, "Attempt to submit the record", "Submit", "Validation error: National ID is mandatory for selected country. Record not saved")]),
    ]
))

# ── Recruiting ──────────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Recruiting",
    process="Hire-to-Retire",
    keywords=["recruiting", "recruitment", "candidate", "job requisition", "offer", "hire", "talent", "h2r"],
    test_cases=[
        tc("REC-001", "Create Job Requisition and Post to Job Boards",
           "Positive", "High",
           "Job: Senior Analyst, Department: Finance, Grade: G6, Location: New York, Openings: 2",
           [step(1, "Log in as Recruiter. Navigate to Recruiting > Job Requisitions > Create", "Navigator > My Client Groups > Recruiting > Job Requisitions", "Create Job Requisition page opens"),
            step(2, "Enter Job Title: Senior Analyst, Business Unit: Vision US, Department: Finance, Grade: G6", "Requisition details", "Job details entered"),
            step(3, "Set Target Start Date, Number of Openings: 2, Hiring Manager: Jane Brown", "Additional details", "Requisition configured"),
            step(4, "Click Activate and Post. Select job boards: LinkedIn, Internal Career Site", "Post > Select channels", "Job posted to LinkedIn and internal career site")]),
        tc("REC-002", "Move Candidate to Offer Stage and Create Offer Letter",
           "Positive", "High",
           "Candidate: Mark Davis, Offer: 85000 per annum, Start: 2026-09-01, Grade: G5",
           [step(1, "Navigate to Candidate Record for Mark Davis in job requisition", "Recruiting > Job Requisitions > Candidates", "Candidate Mark Davis displayed"),
            step(2, "Move candidate to Offer phase", "Pipeline > Move to Offer", "Candidate moved to Offer stage"),
            step(3, "Create Offer Letter: Salary 85000, Start Date 01-Sep-2026, Grade G5, Location New York", "Create Offer", "Offer details entered"),
            step(4, "Submit offer for approval. Hiring Manager approves", "Submit for Approval", "Offer approved by Hiring Manager"),
            step(5, "Send offer letter to candidate via email", "Send Offer > Email", "Offer letter emailed to Mark Davis"),
            step(6, "Candidate accepts offer online. Status updates to Offer Accepted", "Candidate portal", "Offer status: Accepted — ready to initiate hire")]),
    ]
))

# ── Benefits ─────────────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Benefits",
    process="Hire-to-Retire",
    keywords=["benefits", "enrollment", "health", "pension", "life event", "dependent", "h2r", "hcm"],
    test_cases=[
        tc("BEN-001", "Complete New Hire Benefits Enrollment",
           "Positive", "Critical",
           "Employee: EMP-20260801-001 (Sarah Johnson), Enrollment Window: 31 days from hire date",
           [step(1, "Log in as Employee. Navigate to Benefits > Open Enrollment", "Me > Benefits > Open Enrollment", "Enrollment page opens — new hire enrollment event displayed"),
            step(2, "Select Medical Plan: Gold PPO, Coverage Level: Employee + Spouse", "Medical Plan selection", "Gold PPO selected — premium deduction calculated"),
            step(3, "Select Dental Plan: Delta Dental Standard, Vision: VSP Basic", "Dental and Vision", "Plans selected"),
            step(4, "Enroll in 401k: Contribution 6%, Employer Match: 3%", "Retirement plan", "401k enrollment configured — matching applied"),
            step(5, "Submit enrollment. HR confirms elections", "Submit > Confirm", "Enrollment submitted — benefit deductions will apply from next payroll run")]),
        tc("BEN-002", "Process Life Event — Add Dependent After Marriage",
           "Positive", "High",
           "Employee: EMP-2025-0044, Life Event: Marriage, Effective: 2026-06-15",
           [step(1, "Log in as Employee. Navigate to Me > Benefits > Life Events > Report a Life Event", "Me > Benefits > Life Events", "Life Event reporting page opens"),
            step(2, "Select Life Event: Marriage, Event Date: 15-Jun-2026", "Life Event type", "Life event submitted for processing"),
            step(3, "HR processes life event. Coverage change window opens", "HR Benefits Administration", "30-day change window activated"),
            step(4, "Add Dependent: Spouse — enter name, DOB, relationship", "Manage Dependents", "Spouse added as dependent"),
            step(5, "Update medical plan coverage to Employee + Spouse", "Medical Plan", "Coverage updated — new premium deduction effective from next period")]),
    ]
))

# ── Compensation ─────────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Compensation",
    process="Hire-to-Retire",
    keywords=["compensation", "salary", "grade", "pay", "merit", "bonus", "h2r", "hcm"],
    test_cases=[
        tc("COMP-001", "Assign Salary Grade and Initial Compensation to New Employee",
           "Positive", "Critical",
           "Employee: EMP-20260801-001, Grade: G5, Salary Basis: Monthly, Salary: 7500",
           [step(1, "Log in as HR Specialist. Navigate to Person Management > Manage Salary for employee", "My Client Groups > Compensation > Manage Salary", "Manage Salary page opens for the employee"),
            step(2, "Select Salary Basis: Monthly, Effective Date: 01-Aug-2026", "Salary Basis", "Monthly salary basis selected"),
            step(3, "Enter Annual Salary Amount: 90000 (7500/month)", "Salary field", "Salary amount entered — Grade range validated (G5 range: 70000-110000)"),
            step(4, "Submit for approval. Line Manager approves", "Submit", "Salary record approved — effective from 01-Aug-2026"),
            step(5, "Verify salary appears in payroll element entries", "Payroll > Element Entries", "Salary element entry created with 7500 monthly")]),
        tc("COMP-002", "Submit and Approve Merit Increase for Employee",
           "Positive", "High",
           "Employee: EMP-2024-0055, Current Salary: 80000, Merit Increase: 5%, New Salary: 84000",
           [step(1, "Navigate to Compensation > Manage Salary. Search for employee", "Manage Salary", "Employee salary record displayed — Current: 80000"),
            step(2, "Click Adjust Salary. Enter reason: Merit, % Change: 5", "Adjust Salary", "New salary calculated: 84000"),
            step(3, "Submit for approval. HR approves", "Submit", "Salary increase approved — effective date applied"),
            step(4, "Verify payroll element entry updated to 7000/month", "Payroll Element Entries", "Element entry updated — change effective from next period")]),
    ]
))

# ── Payroll ──────────────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Payroll",
    process="Hire-to-Retire",
    keywords=["payroll", "payroll run", "payslip", "earnings", "deductions", "tax", "net pay", "costing", "h2r", "hcm"],
    test_cases=[
        tc("PAY-001", "Run Payroll Process for a Pay Period",
           "Positive", "Critical",
           "Payroll: US Monthly, Pay Period: Aug 2026, Legal Employer: Vision Corp, Employees: 150",
           [step(1, "Log in as Payroll Manager. Navigate to Payroll > Submit a Process or Report", "Navigator > My Client Groups > Payroll > Submit a Process or Report", "Submit Process page opens"),
            step(2, "Select Process: Calculate Payroll. Payroll: US Monthly, Period: Aug-2026", "Process selection", "Parameters set — US Monthly, Aug 2026"),
            step(3, "Submit process. Monitor completion in Process Monitor", "Submit > Process Monitor", "Calculate Payroll completes — 150 employees processed"),
            step(4, "Verify no processing errors. Review employee results", "Person Process Results", "All employees processed — no errors"),
            step(5, "Submit Calculate Prepayments. Generate and verify payslips", "Calculate Prepayments > Generate Payslips", "Payslips generated for 150 employees"),
            step(6, "Submit Make EFT Payments — initiate bank payment file", "Make EFT Payments", "EFT payment file generated — submitted to bank")]),
        tc("PAY-002", "Run Payroll Costing and Transfer to General Ledger",
           "Positive", "Critical",
           "Payroll: US Monthly Aug 2026, Cost Allocation: Department and Cost Centre",
           [step(1, "After payroll run, submit Calculate Payroll Costing process", "Submit > Calculate Payroll Costing", "Costing process runs — payroll costs allocated by cost centre"),
            step(2, "Review payroll costing results by cost centre", "Payroll Costing Results", "Costs allocated: Engineering 45000, Finance 22000, Operations 31000"),
            step(3, "Submit Transfer to Subledger Accounting (SLA)", "Transfer to Subledger Accounting", "Accounting entries created in SLA — payroll journals generated"),
            step(4, "Post SLA journal entries to General Ledger", "Post to GL", "GL journals posted — Dr Salary Expense, Cr Accrued Payroll"),
            step(5, "Verify GL account balances updated for payroll period", "General Ledger > Account Analysis", "GL balances updated — payroll expense posted correctly")]),
        tc("PAY-003", "Verify Employee Gross-to-Net Payslip Calculation",
           "Positive", "High",
           "Employee: EMP-20260801-001, Gross: 7500, 401k: 450, Federal Tax: 1200, State Tax: 400, Net: 5450",
           [step(1, "Navigate to Person Process Results for EMP-20260801-001 for Aug 2026 payroll", "Person Process Results", "Employee payroll result displayed"),
            step(2, "Verify Gross: 7500, 401k Deduction: 450, Federal Tax: 1200, State Tax: 400", "Pay details", "All deductions correct"),
            step(3, "Verify Net Pay: 5450", "Net Pay", "Net pay: 5450 — matches expected calculation"),
            step(4, "Verify payslip available in employee self-service", "Me > Pay > Payslips", "Payslip displayed correctly for Aug 2026")]),
    ]
))

# ── Sourcing ─────────────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Sourcing",
    process="Source-to-Pay",
    keywords=["sourcing", "rfq", "rfp", "tender", "sourcing event", "award", "supplier response", "s2p", "procurement"],
    test_cases=[
        tc("SRC-001", "Create RFQ Sourcing Event and Invite Suppliers",
           "Positive", "Critical",
           "Category: IT Hardware, Suppliers: 3 (ABC Corp, XYZ Ltd, Tech Partners), Close Date: 14 days",
           [step(1, "Log in as Category Manager. Navigate to Procurement > Sourcing > Create Negotiation", "Navigator > Procurement > Sourcing > Negotiations", "Create Negotiation page opens"),
            step(2, "Select Type: RFQ, Category: IT Hardware, BU: Vision Operations, Currency: USD", "Negotiation header", "RFQ header configured"),
            step(3, "Add line items: Laptop Model X, Qty 50, Target Price 1200", "Negotiation lines", "Line added — Target Amount 60000"),
            step(4, "Invite suppliers: ABC Corp, XYZ Ltd, Tech Partners. Set Close Date: 14 days from today", "Suppliers tab", "3 suppliers invited — invitation emails sent"),
            step(5, "Publish RFQ", "Publish", "RFQ published — Status: Active. Suppliers notified")]),
        tc("SRC-002", "Evaluate Supplier Responses and Award Sourcing Event",
           "Positive", "Critical",
           "RFQ responses received from 3 suppliers. Best bid: XYZ Ltd at 1100/unit",
           [step(1, "Navigate to Sourcing > Manage Negotiations > open published RFQ", "Manage Negotiations", "RFQ displayed — Status: Closed (past close date)"),
            step(2, "Review all supplier responses in Award Negotiation", "Award Negotiation", "3 responses displayed with prices and terms"),
            step(3, "Compare responses: ABC Corp 1250, XYZ Ltd 1100, Tech Partners 1180", "Response comparison", "XYZ Ltd has lowest compliant bid at 1100"),
            step(4, "Select XYZ Ltd as winner. Enter award justification", "Award > XYZ Ltd", "Award decision recorded"),
            step(5, "Complete Award and create Purchase Order or Contract", "Complete Award > Create PO/Contract", "Award completed — PO or Contract initiated with XYZ Ltd")]),
    ]
))

# ── Supplier Management ──────────────────────────────────────────────────────
MODULES.append(entry(
    module="Supplier Management",
    process="Source-to-Pay",
    keywords=["supplier management", "supplier", "vendor", "supplier registration", "qualification", "supplier portal", "s2p"],
    test_cases=[
        tc("SUPP-001", "Register New Supplier with Banking and Contact Details",
           "Positive", "High",
           "Supplier: Omega Solutions, Type: Goods, Country: US, Tax ID: 12-3456789, Bank: Chase",
           [step(1, "Log in as Supplier Administrator. Navigate to Procurement > Suppliers > Create Supplier", "Navigator > Procurement > Suppliers", "Create Supplier page opens"),
            step(2, "Enter Supplier Name: Omega Solutions, Supplier Type: Goods, Country: US, Tax ID: 12-3456789", "Supplier header", "Supplier header created"),
            step(3, "Add Address: 100 Main Street, Chicago IL 60601. Set Site Purpose: Purchasing and Payment", "Address and Sites", "Site created — Purchasing and Payment purpose assigned"),
            step(4, "Add Bank Account: Chase Bank, Account: 1234567890, Routing: 021000021", "Bank Accounts", "Bank account validated and saved"),
            step(5, "Add Primary Contact: John Smith, Email: jsmith@omega.com, Phone: 312-555-0100", "Contacts tab", "Contact record created"),
            step(6, "Submit for approval. Procurement Manager approves", "Submit", "Supplier Omega Solutions approved — Status: Active. Available for purchase orders")]),
        tc("SUPP-002", "Attempt to Create Duplicate Supplier",
           "Negative", "High",
           "Supplier name: ABC Corp (already exists in system)",
           [step(1, "Navigate to Create Supplier. Enter Supplier Name: ABC Corp", "Create Supplier", "System performs duplicate check"),
            step(2, "System alerts possible duplicate supplier found", "Duplicate warning", "Warning displayed: 'ABC Corp already exists — review existing record before proceeding'"),
            step(3, "Verify duplicate check prevents creation of exact duplicate", "Create button", "User prompted to confirm or cancel — prevents exact duplicates")]),
    ]
))

# ── Procurement Contracts ────────────────────────────────────────────────────
MODULES.append(entry(
    module="Procurement Contracts",
    process="Source-to-Pay",
    keywords=["procurement contracts", "contract", "blanket purchase agreement", "bpa", "contract terms", "s2p"],
    test_cases=[
        tc("PCON-001", "Create Procurement Contract from Sourcing Award",
           "Positive", "High",
           "Supplier: XYZ Ltd, Category: IT Hardware, Amount: 55000, Duration: 12 months",
           [step(1, "Log in as Contract Manager. Navigate to Procurement Contracts > Create Contract", "Navigator > Procurement > Procurement Contracts", "Create Contract page opens"),
            step(2, "Enter Contract Type: Purchase Agreement, Supplier: XYZ Ltd, Effective Date: today, End Date: 12 months", "Contract header", "Contract header created"),
            step(3, "Add line item: Laptop Model X, Qty 50, Unit Price 1100", "Contract lines", "Contract line added — Total: 55000"),
            step(4, "Attach terms and conditions, SLA, and delivery requirements", "Terms and Conditions", "Contract terms attached"),
            step(5, "Submit for approval. Legal and Procurement Manager approve", "Submit for Approval", "Contract approved — Contract Number: CON-26B-0011"),
            step(6, "Activate contract. Status: Active. PO releases now allowed against this contract", "Activate", "Contract CON-26B-0011 active — ready for PO releases")]),
        tc("PCON-002", "Release Purchase Order from Active Contract",
           "Positive", "High",
           "Contract: CON-26B-0011, Release Qty: 20 units, Delivery: Chicago warehouse",
           [step(1, "Navigate to Purchase Orders > Create Purchase Order from Contract CON-26B-0011", "Purchasing > Create PO > From Contract", "Contract lines displayed — remaining qty: 50"),
            step(2, "Enter Release Qty: 20, Delivery Location: Chicago warehouse, Need By Date: 30 days", "PO Release", "PO release created — Qty 20, Amount 22000"),
            step(3, "Submit and approve PO release", "Submit > Approve", "PO release approved — dispatched to XYZ Ltd. Contract balance: 30 remaining")]),
    ]
))

# ── Fixed Assets ─────────────────────────────────────────────────────────────
MODULES.append(entry(
    module="Fixed Assets",
    process="Record-to-Report",
    keywords=["fixed assets", "assets", "depreciation", "asset addition", "retirement", "disposal", "r2r", "finance"],
    test_cases=[
        tc("FA-001", "Add New Fixed Asset from Capitalised Purchase Order",
           "Positive", "High",
           "Asset: Dell Server Rack, Cost: 12000, Category: IT Equipment, Life: 5 years, Depreciation: Straight Line",
           [step(1, "Log in as Asset Accountant. Navigate to Fixed Assets > Assets > Create Asset", "Navigator > Financials > Fixed Assets > Assets", "Create Asset page opens"),
            step(2, "Enter Asset Name: Dell Server Rack, Description: 2026 data centre refresh", "Asset details", "Asset details entered"),
            step(3, "Select Asset Category: IT Equipment. System defaults depreciation method: Straight Line, Life: 5 years", "Asset category", "Category defaults applied — useful life 5 years, SL method"),
            step(4, "Enter Cost: 12000, Date Placed in Service: today, Location: Chicago DC", "Asset cost and location", "Asset cost entered — book value set"),
            step(5, "Click Add to Assets. Asset Number assigned: ASSET-26B-0440", "Post", "Asset created and posted — ASSET-26B-0440. Accounting entry: Dr Asset Cost, Cr Asset Clearing")]),
        tc("FA-002", "Run Depreciation for Asset Category",
           "Positive", "Critical",
           "Asset Category: IT Equipment, Period: Aug 2026, Depreciation: 12000/60 months = 200/month",
           [step(1, "Navigate to Fixed Assets > Depreciation > Calculate Depreciation", "Fixed Assets > Depreciation", "Calculate Depreciation page opens"),
            step(2, "Select Book: US Operations CORP, Period: Aug-2026. Submit", "Book and Period", "Depreciation calculated — IT Equipment monthly charge: 200"),
            step(3, "Review depreciation amounts. Verify ASSET-26B-0440: 200 depreciation", "Depreciation results", "Depreciation correct — Net Book Value: 11800"),
            step(4, "Create accounting. Post depreciation journal to GL", "Create Accounting > Post", "GL journal posted — Dr Depreciation Expense 200, Cr Accumulated Depreciation 200")]),
        tc("FA-003", "Retire and Dispose of Fixed Asset",
           "Positive", "High",
           "Asset: ASSET-26B-0100, NBV: 2400, Disposal Date: today, Proceeds: 500",
           [step(1, "Navigate to Fixed Assets > Retire Assets. Search for ASSET-26B-0100", "Fixed Assets > Retire Assets", "Asset record displayed — NBV: 2400"),
            step(2, "Enter Retirement Date: today, Retirement Type: Sale, Proceeds: 500", "Retirement details", "Retirement details entered — Loss on disposal calculated: 1900"),
            step(3, "Submit retirement. Create accounting", "Submit > Create Accounting", "Retirement processed — GL entries: Dr Cash 500, Dr Loss on Disposal 1900, Cr Asset Cost, Cr Accumulated Depreciation")]),
    ]
))

# ── Intercompany Processing ──────────────────────────────────────────────────
MODULES.append(entry(
    module="Intercompany Processing",
    process="Record-to-Report",
    keywords=["intercompany", "intercompany processing", "elimination", "intracompany", "cross-entity", "r2r", "finance"],
    test_cases=[
        tc("IC-001", "Create Intercompany Invoice Between Legal Entities",
           "Positive", "High",
           "Seller: Vision Corp UK, Buyer: Vision Corp US, Services: Consulting 10000 GBP",
           [step(1, "Log in as UK Finance team. Navigate to Intercompany > Create Intercompany Invoices", "Navigator > Financials > Intercompany Processing > Intercompany Invoices", "Create Intercompany Invoice page opens"),
            step(2, "Enter Transaction Type: Intercompany Invoice, Seller LE: Vision Corp UK, Buyer LE: Vision Corp US", "Header", "Intercompany header created"),
            step(3, "Enter line: Consulting Services, Amount: 10000 GBP, Tax: VAT 0% (intercompany)", "Lines", "Invoice line entered — intercompany tax rule applied"),
            step(4, "Submit invoice. System auto-creates payable in Vision Corp US", "Submit", "Intercompany invoice created — AP invoice generated in Vision Corp US for approval")]),
        tc("IC-002", "Reconcile Intercompany Balances and Post Eliminations",
           "Positive", "Critical",
           "Period: Aug 2026, Entities: Vision Corp UK and US, Intercompany balance: 10000 GBP / 12800 USD",
           [step(1, "Navigate to Financial Consolidation > Intercompany Reconciliation", "Financial Consolidation > Intercompany Reconciliation", "Intercompany Reconciliation page opens"),
            step(2, "Run Intercompany Reconciliation Report for Aug 2026 across UK and US entities", "Run Report", "Report shows Vision UK receivable 10000 GBP matches Vision US payable 12800 USD — in balance"),
            step(3, "Post elimination journal entry — eliminate intercompany AR and AP", "Post Eliminations", "Elimination entries posted — Dr IC Payable, Cr IC Receivable — net to zero in consolidation")]),
    ]
))

# ── Financial Consolidation ──────────────────────────────────────────────────
MODULES.append(entry(
    module="Financial Consolidation",
    process="Record-to-Report",
    keywords=["financial consolidation", "consolidation", "group reporting", "elimination", "minority interest", "r2r", "epm"],
    test_cases=[
        tc("FCON-001", "Run Consolidation for Reporting Period",
           "Positive", "Critical",
           "Consolidation Group: Vision Global, Period: Aug 2026, Entities: UK, US, APAC",
           [step(1, "Log in as Group Reporting Manager. Navigate to Financial Consolidation > Consolidation > Run Consolidation", "Navigator > Financials > Financial Consolidation", "Consolidation page opens"),
            step(2, "Select Consolidation Hierarchy: Vision Global, Period: Aug-2026", "Consolidation setup", "All subsidiary ledgers selected: UK, US, APAC"),
            step(3, "Run Translate Foreign Currencies — convert UK GBP and APAC currencies to USD", "Translate", "Translation completed — exchange rates applied"),
            step(4, "Run Consolidation Journals — post eliminations and adjustments", "Consolidate > Post Eliminations", "Elimination journals posted — intercompany balances removed"),
            step(5, "Review consolidated trial balance — verify net to zero eliminations", "Trial Balance", "Consolidated trial balance balanced — no unexplained differences"),
            step(6, "Publish consolidated results. Mark period status: Consolidation Complete", "Publish", "Consolidated financials available for reporting")]),
    ]
))

# ── Financial Reporting ──────────────────────────────────────────────────────
MODULES.append(entry(
    module="Financial Reporting",
    process="Record-to-Report",
    keywords=["financial reporting", "income statement", "balance sheet", "cash flow", "trial balance", "otbi", "frs", "r2r"],
    test_cases=[
        tc("FREP-001", "Generate Income Statement for Closed Period",
           "Positive", "Critical",
           "Ledger: Vision US CORP, Period: Aug 2026, Report: P&L by Department",
           [step(1, "Log in as Financial Reporting Manager. Navigate to Financial Reporting > Open Workspace", "Navigator > Financials > Financial Reporting", "Financial Reporting Studio or workspace opens"),
            step(2, "Open Income Statement report template. Set Ledger: Vision US CORP, Period: Aug-2026", "Report parameters", "Parameters set — report ready to run"),
            step(3, "Run report. Review revenue, COGS, gross margin, operating expenses, and net income", "Run", "Income statement generated — Net Income: 125000 for Aug 2026"),
            step(4, "Verify report totals agree with GL trial balance balances", "Cross-check", "Report totals match GL trial balance — no discrepancies"),
            step(5, "Export to PDF and distribute to management", "Export > PDF", "PDF generated and emailed to CFO and Finance Director")]),
        tc("FREP-002", "Run Trial Balance and Verify Period Balances",
           "Positive", "High",
           "Ledger: Vision US CORP, Period: Aug 2026",
           [step(1, "Navigate to General Ledger > Period Close > Trial Balance", "GL > Reports > Trial Balance", "Trial Balance report page opens"),
            step(2, "Select Ledger: Vision US CORP, Period: Aug-2026, Run trial balance", "Parameters", "Trial balance generated"),
            step(3, "Verify Debits equal Credits — total difference: 0", "Report totals", "Trial balance balances — Debits = Credits = 2,450,000"),
            step(4, "Identify and investigate any accounts with unexpected zero or negative balances", "Account analysis", "No anomalies found — all accounts as expected")]),
    ]
))

# ── General Ledger (process TCs, supplement existing feature TCs) ───────────
MODULES.append(entry(
    module="General Ledger",
    process="Record-to-Report",
    keywords=["general ledger", "gl", "journal entry", "period close", "trial balance", "subledger", "r2r", "finance"],
    test_cases=[
        tc("GL-001", "Create and Post Manual Journal Entry",
           "Positive", "Critical",
           "Ledger: Vision US CORP, Journal: Accrual — Aug 2026 Marketing Expense 5000",
           [step(1, "Log in as General Accountant. Navigate to General Ledger > Journals > Create", "Navigator > Financials > General Ledger > Journals", "Create Journal page opens"),
            step(2, "Enter Journal Name: Aug 2026 Marketing Accrual, Ledger: Vision US CORP, Period: Aug-2026, Category: Accrual", "Journal header", "Header created"),
            step(3, "Enter journal lines: Dr Marketing Expense 01-700-63000: 5000 / Cr Accrued Expenses 01-700-21000: 5000", "Journal lines", "Debit and Credit entered — total debits = credits = 5000"),
            step(4, "Submit for approval. Controller approves", "Submit > Approve", "Journal approved by Controller"),
            step(5, "Post journal. Verify GL account balances updated", "Post", "Journal posted — Marketing Expense balance increased by 5000")]),
        tc("GL-002", "Close Accounting Period",
           "Positive", "Critical",
           "Ledger: Vision US CORP, Period: Aug 2026, Sub-ledgers: AP, AR, Assets all closed",
           [step(1, "Verify all sub-ledgers are closed: AP period closed, AR period closed, FA depreciation run", "Period Close Checklist", "All sub-ledgers confirmed closed"),
            step(2, "Navigate to GL > Period Close > Open/Close Periods", "General Ledger > Period Close", "Period Status page opens — Aug 2026 showing Open"),
            step(3, "Set Period Aug-2026 status to Closed for ledger Vision US CORP", "Close Period", "Period status: Closed. No further posting permitted for Aug 2026"),
            step(4, "Verify future period Sep-2026 is Open for next month's transactions", "Period list", "Sep-2026 status: Open")]),
        tc("GL-003", "Attempt to Post Journal to Closed Period",
           "Negative", "High",
           "Journal for period Jul 2026 (already closed)",
           [step(1, "Create journal with period Jul-2026 in a closed ledger", "Create Journal > Period: Jul-2026", "Period field shows Jul-2026"),
            step(2, "Attempt to post the journal", "Post", "Error: Period Jul-2026 is closed — posting not permitted. User redirected to select an open period")]),
    ]
))


# ---------------------------------------------------------------------------
# Re-seed the Knowledge Graph from all KB entries
# ---------------------------------------------------------------------------

def reseed_kg():
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    try:
        from core.knowledge_base import KnowledgeBase
        from core.knowledge_graph import KnowledgeGraph, seed_from_kb_entry
        kb = KnowledgeBase()
        kg = KnowledgeGraph()
        entries = kb._load_all("test_generation")
        seeded = 0
        failed = 0
        for e in entries:
            try:
                count = seed_from_kb_entry(kg, e)
                if count > 0:
                    seeded += count
            except Exception as ex:
                failed += 1
                print(f"  ERR seeding KB entry {e.get('kb_id', '?')[:8]}: {ex}")
        print(f"\n  KG re-seeded: {seeded} new edges across {len(entries)} KB entries"
              f"{f' ({failed} entries failed)' if failed else ''}")
    except Exception as ex:
        print(f"\n  KG re-seed skipped (will happen on next server start): {ex}")


if __name__ == "__main__":
    KB_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Seeding {len(MODULES)} module KB entries into {KB_DIR}\n")
    print("Re-seeding Knowledge Graph...")
    reseed_kg()
    print("\nDone. Restart the server to pick up the new KB entries.")
