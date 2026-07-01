"""
Oracle Fusion 26B Test Case Steps Generator
Generates detailed, accurate steps for all KG test cases using embedded Oracle Fusion knowledge.
No external API required — all knowledge is encoded in the templates below.
"""

import json, re, sys
from pathlib import Path

BASE = Path(__file__).parent.parent
OUT_DIR = BASE / "knowledge_base" / "test_steps"
OUT_DIR.mkdir(exist_ok=True)

# ─────────────────────────────────────────────────────────────────────────────
# MODULE METADATA: navigation, key objects, common fields per Oracle module
# ─────────────────────────────────────────────────────────────────────────────
MODULE_META = {
    "General Ledger": {
        "nav": "Navigator > Financials > General Accounting",
        "sub_nav": {"Journal": "Journals", "Ledger": "Accounting Hub", "Balance": "Balances"},
        "key_object": "journal",
        "fields": {"Journal Source": "Manual", "Journal Category": "Adjustment",
                   "Ledger": "US Primary Ledger", "Currency": "USD",
                   "Accounting Period": "Jan-26", "Debit": "1000.00", "Credit": "1000.00"},
        "role": "GL Accountant",
    },
    "Accounts Payable": {
        "nav": "Navigator > Financials > Payables",
        "sub_nav": {"Invoice": "Invoices", "Payment": "Payments", "Supplier": "Suppliers"},
        "key_object": "invoice",
        "fields": {"Supplier": "Oracle Test Supplier", "Invoice Number": "INV-26B-001",
                   "Invoice Date": "01/15/2026", "Invoice Amount": "5000.00",
                   "Payment Terms": "Net 30", "Business Unit": "Vision Operations"},
        "role": "AP Specialist",
    },
    "Accounts Receivable": {
        "nav": "Navigator > Financials > Receivables",
        "sub_nav": {"Invoice": "Billing", "Receipt": "Receipts", "Customer": "Customers"},
        "key_object": "invoice",
        "fields": {"Customer": "Advanced Network Devices", "Invoice Number": "AR-26B-001",
                   "Transaction Date": "01/15/2026", "Amount": "7500.00",
                   "Payment Terms": "Net 30", "Business Unit": "Vision Operations"},
        "role": "AR Specialist",
    },
    "Fixed Assets": {
        "nav": "Navigator > Financials > Assets",
        "sub_nav": {"Asset": "Assets", "Depreciation": "Depreciation", "Retirement": "Retirements"},
        "key_object": "asset",
        "fields": {"Asset Number": "FA-26B-001", "Asset Category": "Computer Equipment",
                   "Cost": "10000.00", "Date Placed in Service": "01/01/2026",
                   "Depreciation Method": "Straight Line", "Life (Years)": "5"},
        "role": "Asset Accountant",
    },
    "Cash Management": {
        "nav": "Navigator > Financials > Cash Management",
        "sub_nav": {"Bank": "Bank Accounts", "Statement": "Bank Statements", "Reconciliation": "Reconciliation"},
        "key_object": "bank account",
        "fields": {"Bank": "Bank of America", "Account Number": "1234567890",
                   "Currency": "USD", "Business Unit": "Vision Operations"},
        "role": "Cash Manager",
    },
    "Expenses": {
        "nav": "Navigator > Me > Expenses",
        "sub_nav": {"Report": "Expense Reports", "Audit": "Audit Expense Reports"},
        "key_object": "expense report",
        "fields": {"Purpose": "Business Travel", "Start Date": "01/10/2026",
                   "End Date": "01/12/2026", "Total Amount": "1250.00",
                   "Cost Center": "100", "Project": "Enterprise Upgrade 26B"},
        "role": "Employee / Expense Approver",
    },
    "Revenue Management": {
        "nav": "Navigator > Financials > Revenue Management",
        "sub_nav": {"Contract": "Customer Contracts", "Obligation": "Performance Obligations"},
        "key_object": "customer contract",
        "fields": {"Contract Number": "CON-26B-001", "Customer": "Advanced Network Devices",
                   "Start Date": "01/01/2026", "End Date": "12/31/2026",
                   "Total Contract Value": "120000.00"},
        "role": "Revenue Accountant",
    },
    "Tax Management": {
        "nav": "Navigator > Financials > Tax",
        "sub_nav": {"Configuration": "Tax Configuration", "Rates": "Tax Rates"},
        "key_object": "tax configuration",
        "fields": {"Tax Regime": "US Sales Tax", "Tax": "California State Tax",
                   "Tax Rate": "8.25%", "Effective Date": "01/01/2026"},
        "role": "Tax Manager",
    },
    "Financial Reporting": {
        "nav": "Navigator > Financials > Financial Reporting Center",
        "sub_nav": {"Report": "Reports", "Workspace": "Workspace"},
        "key_object": "financial report",
        "fields": {"Report Name": "Income Statement 26B", "Ledger": "US Primary Ledger",
                   "Period": "Jan-26", "Currency": "USD"},
        "role": "Financial Analyst",
    },
    "Planning and Budgeting": {
        "nav": "Navigator > Financials > Planning and Budgeting",
        "sub_nav": {"Budget": "Budget Preparation", "Scenario": "Scenarios"},
        "key_object": "budget",
        "fields": {"Budget Year": "2026", "Scenario": "Base Budget",
                   "Currency": "USD", "Business Unit": "Vision Operations"},
        "role": "Budget Manager",
    },
    "Recruiting": {
        "nav": "Navigator > My Team > Recruiting",
        "sub_nav": {"Requisition": "Job Requisitions", "Offer": "Offers", "Candidate": "Candidates"},
        "key_object": "job requisition",
        "fields": {"Position": "Senior Oracle Consultant", "Department": "IT Operations",
                   "Location": "San Francisco, CA", "Hiring Manager": "John Smith",
                   "Requisition Type": "Standard", "Grade": "Grade 5"},
        "role": "Recruiter / Hiring Manager",
    },
    "Payroll": {
        "nav": "Navigator > My Team > Payroll",
        "sub_nav": {"Flow": "Payroll Flows", "Calculate": "Calculate Payroll", "Element": "Element Entries"},
        "key_object": "payroll flow",
        "fields": {"Payroll": "Monthly Payroll", "Period": "January 2026",
                   "Legislative Data Group": "US LDG", "Process Date": "01/31/2026"},
        "role": "Payroll Manager",
    },
    "Benefits": {
        "nav": "Navigator > My Team > Benefits",
        "sub_nav": {"Plan": "Benefit Plans", "Enrollment": "Person Enrollment"},
        "key_object": "benefit plan",
        "fields": {"Program": "US Benefits Program", "Plan": "Medical PPO",
                   "Effective Date": "01/01/2026", "Coverage Level": "Employee + Family"},
        "role": "Benefits Administrator",
    },
    "Compensation": {
        "nav": "Navigator > My Team > Compensation",
        "sub_nav": {"Plan": "Compensation Plans", "Worksheet": "Compensation Worksheet"},
        "key_object": "compensation plan",
        "fields": {"Plan": "Annual Merit Plan 2026", "Start Date": "01/01/2026",
                   "Currency": "USD", "Budget Amount": "500000.00"},
        "role": "Compensation Manager",
    },
    "Absence Management": {
        "nav": "Navigator > My Team > Absence Management",
        "sub_nav": {"Plan": "Absence Plans", "Request": "Absence Records"},
        "key_object": "absence request",
        "fields": {"Absence Type": "Annual Leave", "Start Date": "02/01/2026",
                   "End Date": "02/07/2026", "Duration": "5 days"},
        "role": "Employee / Line Manager",
    },
    "Learning and Development": {
        "nav": "Navigator > Me > Learning",
        "sub_nav": {"Course": "Catalog", "Assignment": "My Learning", "Community": "Communities"},
        "key_object": "learning course",
        "fields": {"Course": "Oracle Fusion 26B Fundamentals", "Duration": "8 hours",
                   "Delivery Method": "Online Self-Paced", "Category": "Technology"},
        "role": "Learner / Learning Administrator",
    },
    "Talent Management": {
        "nav": "Navigator > My Team > Performance",
        "sub_nav": {"Review": "Performance Reviews", "Goal": "Goals", "Succession": "Succession Plans"},
        "key_object": "performance document",
        "fields": {"Review Period": "2026 Annual Review", "Template": "Standard Performance Template",
                   "Rating Scale": "5 Point Scale"},
        "role": "Employee / Line Manager",
    },
    "HR": {
        "nav": "Navigator > My Team > Workforce Management",
        "sub_nav": {"Worker": "Person Management", "Position": "Positions", "Org": "Organization Chart"},
        "key_object": "worker record",
        "fields": {"Person Type": "Employee", "Legal Employer": "Vision Corporation",
                   "Business Unit": "Vision Operations", "Department": "IT Operations"},
        "role": "HR Specialist",
    },
    "Inventory Management": {
        "nav": "Navigator > Supply Chain Execution > Inventory Management",
        "sub_nav": {"Transaction": "Inventory Transactions", "Balance": "On-Hand Quantities",
                    "Transfer": "Transfer Orders", "Subinventory": "Subinventories"},
        "key_object": "inventory transaction",
        "fields": {"Organization": "V1 - Seattle Mfg", "Subinventory": "FGI",
                   "Item": "AS54888", "Quantity": "100", "UOM": "EA",
                   "Transaction Date": "01/15/2026"},
        "role": "Inventory Manager",
    },
    "Order Management": {
        "nav": "Navigator > Order Management > Orders",
        "sub_nav": {"Order": "Sales Orders", "Return": "Return Orders", "Fulfillment": "Fulfillment Lines"},
        "key_object": "sales order",
        "fields": {"Customer": "Advanced Network Devices", "Order Type": "Standard Orders",
                   "Business Unit": "Vision Operations", "Item": "AS54888",
                   "Quantity": "10", "Price": "1500.00"},
        "role": "Order Manager",
    },
    "Purchasing": {
        "nav": "Navigator > Procurement > Purchase Orders",
        "sub_nav": {"PO": "Purchase Orders", "Requisition": "Requisitions", "Agreement": "Purchasing Agreements"},
        "key_object": "purchase order",
        "fields": {"Supplier": "Oracle Test Supplier", "Buyer": "John Smith",
                   "Business Unit": "Vision Operations", "Item": "Computer Equipment",
                   "Quantity": "5", "Unit Price": "2000.00"},
        "role": "Buyer",
    },
    "Receiving": {
        "nav": "Navigator > Supply Chain Execution > Receiving",
        "sub_nav": {"Receipt": "Receipts", "Inspection": "Quality Results"},
        "key_object": "receipt",
        "fields": {"Organization": "V1 - Seattle Mfg", "PO Number": "PO-26B-001",
                   "Supplier": "Oracle Test Supplier", "Quantity": "5"},
        "role": "Warehouse Operator",
    },
    "Transportation Management": {
        "nav": "Navigator > Logistics > Transportation",
        "sub_nav": {"Shipment": "Shipments", "Load": "Loads", "Route": "Routes", "Carrier": "Carriers"},
        "key_object": "shipment",
        "fields": {"Carrier": "FedEx Freight", "Mode": "Truck", "Origin": "Seattle, WA",
                   "Destination": "San Francisco, CA", "Weight": "500 LB",
                   "Shipment Date": "01/15/2026"},
        "role": "Transportation Planner",
    },
    "Warehouse Management": {
        "nav": "Navigator > Supply Chain Execution > Inventory Management",
        "sub_nav": {"Task": "Warehouse Tasks", "Pick": "Pick Slips", "Putaway": "Putaway Tasks"},
        "key_object": "warehouse task",
        "fields": {"Organization": "V1 - Seattle Mfg", "Subinventory": "BULK",
                   "Locator": "A-1-1", "Item": "AS54888", "Quantity": "50"},
        "role": "Warehouse Operator",
    },
    "Manufacturing": {
        "nav": "Navigator > Manufacturing > Work Orders",
        "sub_nav": {"WorkOrder": "Work Orders", "Resource": "Resources", "Operation": "Operations"},
        "key_object": "work order",
        "fields": {"Organization": "V1 - Seattle Mfg", "Item": "AS54888",
                   "Quantity": "100", "Start Date": "01/15/2026",
                   "Completion Date": "01/20/2026", "Work Center": "Assembly"},
        "role": "Production Supervisor",
    },
    "Quality Management": {
        "nav": "Navigator > Manufacturing > Quality",
        "sub_nav": {"Inspection": "Quality Results", "Plan": "Inspection Plans", "Issue": "Quality Issues"},
        "key_object": "quality result",
        "fields": {"Inspection Plan": "Incoming Material Inspection",
                   "Item": "AS54888", "Lot Number": "LOT-26B-001",
                   "Result": "Pass", "Inspector": "Quality Inspector"},
        "role": "Quality Inspector",
    },
    "Supply Planning": {
        "nav": "Navigator > Supply Chain Planning > Supply Planning",
        "sub_nav": {"Plan": "Supply Plans", "Demand": "Demand Schedules", "Order": "Planned Orders"},
        "key_object": "supply plan",
        "fields": {"Plan": "Master Supply Plan 26B", "Organization": "V1 - Seattle Mfg",
                   "Planning Horizon": "90 days", "Plan Date": "01/15/2026"},
        "role": "Supply Planner",
    },
    "Global Trade Management": {
        "nav": "Navigator > Logistics > Global Trade Management",
        "sub_nav": {"Declaration": "Trade Declarations", "License": "Trade Licenses", "Shipment": "Trade Shipments"},
        "key_object": "trade declaration",
        "fields": {"Declaration Type": "Export Declaration", "Country": "United States",
                   "Commodity": "Electronic Equipment", "Value": "50000.00",
                   "HS Code": "8471.30.01"},
        "role": "Trade Compliance Officer",
    },
    "Project Management": {
        "nav": "Navigator > Projects > Project Management",
        "sub_nav": {"Project": "Projects", "Task": "Tasks", "Resource": "Project Resources"},
        "key_object": "project",
        "fields": {"Project Name": "Oracle 26B Upgrade", "Organization": "Vision Operations",
                   "Start Date": "01/01/2026", "Completion Date": "06/30/2026",
                   "Budget": "500000.00", "Project Manager": "John Smith"},
        "role": "Project Manager",
    },
    "Project Billing": {
        "nav": "Navigator > Projects > Project Billing",
        "sub_nav": {"Invoice": "Project Invoices", "Contract": "Project Contracts"},
        "key_object": "project invoice",
        "fields": {"Project": "Oracle 26B Upgrade", "Customer": "Advanced Network Devices",
                   "Invoice Date": "01/31/2026", "Amount": "50000.00"},
        "role": "Project Billing Specialist",
    },
    "Project Costing": {
        "nav": "Navigator > Projects > Project Costs",
        "sub_nav": {"Cost": "Project Costs", "Transaction": "Cost Transactions"},
        "key_object": "cost transaction",
        "fields": {"Project": "Oracle 26B Upgrade", "Task": "Implementation",
                   "Expenditure Type": "Professional Services", "Amount": "25000.00",
                   "Date": "01/15/2026"},
        "role": "Project Accountant",
    },
    "Sales Force Automation": {
        "nav": "Navigator > Sales > Sales",
        "sub_nav": {"Opportunity": "Opportunities", "Lead": "Leads", "Account": "Accounts", "Contact": "Contacts"},
        "key_object": "opportunity",
        "fields": {"Opportunity Name": "Oracle 26B Deal Q1", "Account": "Advanced Network Devices",
                   "Close Date": "03/31/2026", "Revenue": "250000.00",
                   "Sales Stage": "Needs Analysis", "Win Probability": "60%"},
        "role": "Sales Representative",
    },
    "Field Service": {
        "nav": "Navigator > Service > Field Service",
        "sub_nav": {"Activity": "Work Orders", "Resource": "Resources", "Schedule": "Dispatching"},
        "key_object": "service work order",
        "fields": {"Account": "Advanced Network Devices", "Service Type": "Installation",
                   "Scheduled Date": "01/20/2026", "Technician": "Service Tech",
                   "Priority": "High"},
        "role": "Field Service Dispatcher",
    },
    "Configure Price Quote": {
        "nav": "Navigator > Sales > Quotes",
        "sub_nav": {"Quote": "Sales Quotes", "Product": "Product Catalog", "Price": "Price Lists"},
        "key_object": "sales quote",
        "fields": {"Customer": "Advanced Network Devices", "Price List": "Corporate Price List",
                   "Expiration Date": "03/31/2026", "Item": "Oracle Cloud Suite",
                   "Quantity": "1", "List Price": "150000.00"},
        "role": "Sales Representative",
    },
    "Customer Data Management": {
        "nav": "Navigator > Customer Data Management",
        "sub_nav": {"Account": "Accounts", "Contact": "Contacts", "Duplicate": "Duplicate Identification"},
        "key_object": "customer account",
        "fields": {"Account Name": "Advanced Network Devices", "Account Type": "Customer",
                   "Country": "United States", "Industry": "Technology"},
        "role": "Data Steward",
    },
    "Help Desk": {
        "nav": "Navigator > Service > Help Desk",
        "sub_nav": {"SR": "Service Requests", "KB": "Knowledge Base", "Queue": "Queues"},
        "key_object": "service request",
        "fields": {"Customer": "Advanced Network Devices", "Category": "Technical Issue",
                   "Priority": "High", "Summary": "System Access Issue",
                   "Assigned To": "Support Agent"},
        "role": "Help Desk Agent",
    },
}

# Default for modules not explicitly listed
DEFAULT_META = {
    "nav": "Navigator > {module}",
    "key_object": "record",
    "fields": {"Name": "Test Record 26B", "Status": "Active", "Effective Date": "01/01/2026"},
    "role": "Application User",
}


# ─────────────────────────────────────────────────────────────────────────────
# STEP GENERATORS
# ─────────────────────────────────────────────────────────────────────────────

def detect_scenario_type(tc_name: str) -> str:
    n = tc_name.lower()
    if any(x in n for x in ["- negative", "invalid", "error", "fail", "exception", "unauthorized", "denied", "exceed"]):
        return "negative"
    if any(x in n for x in ["- boundary", "- edge", "maximum", "minimum", "zero", "limit", "max ", "min "]):
        return "boundary"
    return "positive"


def detect_action(tc_name: str) -> str:
    n = tc_name.lower()
    if any(x in n for x in ["creat", "add ", "new ", "submit", "initiat", "record"]):
        return "create"
    if any(x in n for x in ["updat", "modif", "edit", "chang", "amend", "correct"]):
        return "update"
    if any(x in n for x in ["approv", "confirm", "authoriz", "review and approv"]):
        return "approve"
    if any(x in n for x in ["cancel", "reject", "void", "delet", "remov", "revers"]):
        return "cancel"
    if any(x in n for x in ["search", "query", "view", "look up", "find", "retriev", "displa"]):
        return "query"
    if any(x in n for x in ["process", "run", "execut", "calculat", "complet", "generat"]):
        return "process"
    if any(x in n for x in ["export", "download", "extract", "report"]):
        return "export"
    if any(x in n for x in ["import", "upload", "ingest", "load"]):
        return "import"
    if any(x in n for x in ["integrat", "sync", "transfer"]):
        return "integrate"
    if any(x in n for x in ["validat", "verif"]):
        return "validate"
    if any(x in n for x in ["post", "journal", "accru", "period close"]):
        return "process"
    if any(x in n for x in ["receive", "receipt"]):
        return "receive"
    if any(x in n for x in ["ship", "dispatch", "deliver"]):
        return "ship"
    if any(x in n for x in ["pick", "pack"]):
        return "pick"
    return "create"


def extract_feature(tc_name: str) -> str:
    """Extract the meaningful feature description from TC name."""
    # Pattern: [26B] Module — Feature
    m = re.search(r'—\s*(.+)$', tc_name)
    if m:
        return m.group(1).strip()
    # Pattern: Module - SubModule - Feature - Type
    parts = [p.strip() for p in tc_name.split(' - ')]
    if len(parts) >= 3:
        return ' '.join(parts[2:-1]) if len(parts) > 3 else parts[2]
    return tc_name


def get_nav_path(module: str, tc_name: str, meta: dict) -> str:
    nav = meta.get("nav", f"Navigator > {module}")
    sub_nav = meta.get("sub_nav", {})
    tc_lower = tc_name.lower()
    for keyword, sub in sub_nav.items():
        if keyword.lower() in tc_lower:
            return f"{nav} > {sub}"
    return nav


def build_steps_positive(tc_name: str, module: str, meta: dict) -> list:
    action = detect_action(tc_name)
    feature = extract_feature(tc_name)
    nav = get_nav_path(module, tc_name, meta)
    fields = meta.get("fields", {})
    obj = meta.get("key_object", "record")
    role = meta.get("role", "Application User")

    steps = [
        {
            "step_no": 1,
            "action": f"Log in to Oracle Fusion Cloud as {role}",
            "navigation": "Oracle Fusion Cloud Login Page",
            "expected_result": "Oracle Fusion Cloud home page (Redwood UI) loads successfully"
        },
        {
            "step_no": 2,
            "action": f"Navigate to {nav.split(' > ')[-1]}",
            "navigation": nav,
            "expected_result": f"The {nav.split(' > ')[-1]} page opens with the list of {obj}s"
        }
    ]

    if action == "create":
        steps += [
            {"step_no": 3, "action": f"Click the 'Create' or '+' button to create a new {obj}",
             "navigation": nav,
             "expected_result": f"Create {obj.title()} dialog/page opens"},
            {"step_no": 4, "action": f"Enter the required fields: {', '.join(f'{k}: {v}' for k,v in list(fields.items())[:4])}",
             "navigation": nav,
             "expected_result": "All mandatory fields are populated without validation errors"},
            {"step_no": 5, "action": f"Configure the {feature} settings as per 26B specifications",
             "navigation": nav,
             "expected_result": f"The {feature} configuration is accepted and shown correctly"},
            {"step_no": 6, "action": "Click 'Save and Close' or 'Submit'",
             "navigation": nav,
             "expected_result": f"Success confirmation message appears: '{obj.title()} created successfully'"},
            {"step_no": 7, "action": f"Search for the newly created {obj} in the list",
             "navigation": nav,
             "expected_result": f"The {obj} appears in the list with status 'Active' or 'Submitted'"},
            {"step_no": 8, "action": f"Open the {obj} and verify all {feature} details are saved correctly",
             "navigation": nav,
             "expected_result": f"All entered data is displayed accurately; {feature} is properly configured per Oracle Fusion 26B"}
        ]

    elif action == "approve":
        steps += [
            {"step_no": 3, "action": f"Search for the {obj} pending approval using relevant filters",
             "navigation": nav,
             "expected_result": f"The {obj} is listed with status 'Pending Approval'"},
            {"step_no": 4, "action": f"Open the {obj} and review the {feature} details",
             "navigation": nav,
             "expected_result": f"The {obj} details are displayed; {feature} information is complete and accurate"},
            {"step_no": 5, "action": "Click 'Approve' button",
             "navigation": nav,
             "expected_result": "Approval confirmation dialog opens"},
            {"step_no": 6, "action": "Enter approval comments (optional) and click 'Submit'",
             "navigation": nav,
             "expected_result": f"Success message: '{obj.title()} approved successfully'"},
            {"step_no": 7, "action": f"Verify the {obj} status is updated",
             "navigation": nav,
             "expected_result": f"Status changes to 'Approved' or 'Active'; {feature} is now in effect"}
        ]

    elif action == "update":
        steps += [
            {"step_no": 3, "action": f"Search for the existing {obj} using filters",
             "navigation": nav,
             "expected_result": f"The {obj} is found and displayed in the list"},
            {"step_no": 4, "action": f"Click on the {obj} name to open it",
             "navigation": nav,
             "expected_result": f"{obj.title()} details page opens in view mode"},
            {"step_no": 5, "action": "Click 'Edit' or 'Actions > Edit'",
             "navigation": nav,
             "expected_result": f"{obj.title()} is now in edit mode; fields are editable"},
            {"step_no": 6, "action": f"Update the {feature} field with the new value: {list(fields.values())[0] if fields else 'test value'}",
             "navigation": nav,
             "expected_result": "Field accepts the new value without validation errors"},
            {"step_no": 7, "action": "Click 'Save and Close'",
             "navigation": nav,
             "expected_result": f"Success message: '{obj.title()} updated successfully'"},
            {"step_no": 8, "action": f"Re-open the {obj} to verify the changes",
             "navigation": nav,
             "expected_result": f"The {feature} is updated and displayed correctly per 26B behavior"}
        ]

    elif action == "cancel":
        steps += [
            {"step_no": 3, "action": f"Search and locate the {obj} to be cancelled/reversed",
             "navigation": nav,
             "expected_result": f"The {obj} is found with current status visible"},
            {"step_no": 4, "action": f"Open the {obj} and verify it is eligible for {detect_action(tc_name)}",
             "navigation": nav,
             "expected_result": f"{obj.title()} details are shown; cancel/reverse option is available"},
            {"step_no": 5, "action": "Click 'Actions' > 'Cancel' (or 'Reverse')",
             "navigation": nav,
             "expected_result": "Confirmation dialog opens asking to confirm the cancellation"},
            {"step_no": 6, "action": "Enter the reason/comments and click 'Confirm'",
             "navigation": nav,
             "expected_result": f"Success message: '{obj.title()} cancelled successfully'"},
            {"step_no": 7, "action": f"Verify the {obj} status and verify downstream impacts of {feature}",
             "navigation": nav,
             "expected_result": f"Status is 'Cancelled'; related records are updated accordingly"}
        ]

    elif action == "process":
        steps += [
            {"step_no": 3, "action": f"Verify all prerequisites are met for {feature}",
             "navigation": nav,
             "expected_result": "System is in the correct state to run the process"},
            {"step_no": 4, "action": f"Navigate to the {feature} process/flow",
             "navigation": nav,
             "expected_result": f"The {feature} process page opens"},
            {"step_no": 5, "action": f"Enter the required parameters: {', '.join(f'{k}: {v}' for k,v in list(fields.items())[:3])}",
             "navigation": nav,
             "expected_result": "Parameters are accepted"},
            {"step_no": 6, "action": "Click 'Submit' or 'Run' to execute the process",
             "navigation": nav,
             "expected_result": "Process is submitted and confirmation with a process request ID appears"},
            {"step_no": 7, "action": "Monitor the process status until completion",
             "navigation": f"{nav} > Scheduled Processes",
             "expected_result": "Process status changes to 'Succeeded'"},
            {"step_no": 8, "action": f"Verify the {feature} output and downstream data",
             "navigation": nav,
             "expected_result": f"The {feature} has processed correctly per Oracle Fusion 26B rules"}
        ]

    elif action == "query":
        steps += [
            {"step_no": 3, "action": f"Use the search/filter panel to search for records related to {feature}",
             "navigation": nav,
             "expected_result": "Search panel is available with relevant filter criteria"},
            {"step_no": 4, "action": f"Enter search criteria: {list(fields.keys())[0] if fields else 'Name'} = '{list(fields.values())[0] if fields else 'Test'}'",
             "navigation": nav,
             "expected_result": "Search results display matching records"},
            {"step_no": 5, "action": "Click on the record to view full details",
             "navigation": nav,
             "expected_result": f"The {obj} details are displayed accurately"},
            {"step_no": 6, "action": f"Verify the {feature} information is complete and accurate",
             "navigation": nav,
             "expected_result": f"All {feature} data is visible and correctly formatted per 26B"}
        ]

    elif action == "export":
        steps += [
            {"step_no": 3, "action": f"Apply filters to select the {obj}s related to {feature}",
             "navigation": nav,
             "expected_result": "Filtered list shows relevant records"},
            {"step_no": 4, "action": "Click 'Actions' > 'Export to Excel' or 'Download'",
             "navigation": nav,
             "expected_result": "Export dialog opens with format options"},
            {"step_no": 5, "action": "Select the file format and click 'Export'",
             "navigation": nav,
             "expected_result": "File downloads successfully to the local system"},
            {"step_no": 6, "action": f"Open the exported file and verify {feature} data",
             "navigation": "Local file system",
             "expected_result": "All data is correctly exported with proper formatting and 26B fields"}
        ]

    elif action in ("receive", "ship", "pick"):
        action_label = {"receive": "Receive", "ship": "Ship", "pick": "Pick"}.get(action, "Process")
        steps += [
            {"step_no": 3, "action": f"Search for the source document (PO/Order) to {action_label}",
             "navigation": nav,
             "expected_result": "Source document is found with eligible lines"},
            {"step_no": 4, "action": f"Select the lines and click '{action_label}'",
             "navigation": nav,
             "expected_result": f"{action_label} page opens showing the eligible lines"},
            {"step_no": 5, "action": f"Enter the required details: {', '.join(f'{k}: {v}' for k,v in list(fields.items())[:3])}",
             "navigation": nav,
             "expected_result": "All details are entered without errors"},
            {"step_no": 6, "action": f"Review the {feature} settings and click 'Confirm' or 'Submit'",
             "navigation": nav,
             "expected_result": f"Success message: '{action_label} completed successfully'"},
            {"step_no": 7, "action": "Verify inventory/fulfillment balances are updated",
             "navigation": nav,
             "expected_result": f"Quantities and statuses are updated correctly; {feature} is reflected"}
        ]

    else:
        steps += [
            {"step_no": 3, "action": f"Locate the relevant {obj} for the {feature} test",
             "navigation": nav,
             "expected_result": f"{obj.title()} is found and accessible"},
            {"step_no": 4, "action": f"Initiate the {feature} action",
             "navigation": nav,
             "expected_result": f"The {feature} process begins"},
            {"step_no": 5, "action": f"Provide the required inputs: {', '.join(f'{k}: {v}' for k,v in list(fields.items())[:3])}",
             "navigation": nav,
             "expected_result": "Inputs are accepted without errors"},
            {"step_no": 6, "action": "Confirm and submit",
             "navigation": nav,
             "expected_result": f"Success message confirms the action completed"},
            {"step_no": 7, "action": f"Verify the {feature} result in the system",
             "navigation": nav,
             "expected_result": f"System reflects the {feature} changes correctly per Oracle Fusion 26B"}
        ]

    return steps


def build_steps_negative(tc_name: str, module: str, meta: dict) -> list:
    action = detect_action(tc_name)
    feature = extract_feature(tc_name)
    nav = get_nav_path(module, tc_name, meta)
    fields = meta.get("fields", {})
    obj = meta.get("key_object", "record")
    role = meta.get("role", "Application User")

    return [
        {"step_no": 1, "action": f"Log in to Oracle Fusion Cloud as {role}",
         "navigation": "Oracle Fusion Cloud Login Page",
         "expected_result": "Login successful; Oracle Fusion home page loads"},
        {"step_no": 2, "action": f"Navigate to {nav}",
         "navigation": nav,
         "expected_result": f"The page opens showing {obj} list"},
        {"step_no": 3, "action": f"Attempt to {action} a {obj} related to {feature} with invalid or missing data",
         "navigation": nav,
         "expected_result": "System accepts the navigation to the create/edit form"},
        {"step_no": 4, "action": "Intentionally leave a mandatory field blank OR enter an invalid value (e.g., text in a numeric field, past date, duplicate record)",
         "navigation": nav,
         "expected_result": "Field remains blank or shows the invalid value"},
        {"step_no": 5, "action": "Click 'Save' or 'Submit'",
         "navigation": nav,
         "expected_result": "System displays a validation error message — the {obj} is NOT saved"},
        {"step_no": 6, "action": "Note the exact error message displayed",
         "navigation": nav,
         "expected_result": f"Error message is clear, specific to the {feature} violation, and provides guidance to correct"},
        {"step_no": 7, "action": "Correct the data with valid values and resubmit",
         "navigation": nav,
         "expected_result": f"With valid data, the {obj} is saved successfully — confirming the validation is working correctly"},
    ]


def build_steps_boundary(tc_name: str, module: str, meta: dict) -> list:
    feature = extract_feature(tc_name)
    nav = get_nav_path(module, tc_name, meta)
    fields = meta.get("fields", {})
    obj = meta.get("key_object", "record")
    role = meta.get("role", "Application User")

    return [
        {"step_no": 1, "action": f"Log in to Oracle Fusion Cloud as {role}",
         "navigation": "Oracle Fusion Cloud Login Page",
         "expected_result": "Login successful; home page loads"},
        {"step_no": 2, "action": f"Navigate to {nav}",
         "navigation": nav,
         "expected_result": f"{nav.split(' > ')[-1]} page opens"},
        {"step_no": 3, "action": f"Open the {obj} form to test boundary conditions for {feature}",
         "navigation": nav,
         "expected_result": f"{obj.title()} form is open"},
        {"step_no": 4, "action": "Test with MINIMUM boundary value (e.g., 0, 1, empty string at minimum length)",
         "navigation": nav,
         "expected_result": "System either accepts the minimum value or shows an appropriate message"},
        {"step_no": 5, "action": "Test with MAXIMUM boundary value (e.g., 999999999, maximum character length)",
         "navigation": nav,
         "expected_result": "System either accepts the maximum value or shows a limit-exceeded message"},
        {"step_no": 6, "action": "Test with a value exactly at the boundary limit",
         "navigation": nav,
         "expected_result": "System handles the boundary value correctly per Oracle Fusion 26B specification"},
        {"step_no": 7, "action": f"Verify the {feature} behavior at each boundary point and document results",
         "navigation": nav,
         "expected_result": "All boundary conditions are handled correctly; no system errors or unexpected behavior"},
    ]


def build_preconditions(tc_name: str, module: str, meta: dict) -> list:
    role = meta.get("role", "Application User")
    obj = meta.get("key_object", "record")
    scenario = detect_scenario_type(tc_name)

    pre = [
        f"Oracle Fusion Cloud 26B environment is accessible and operational",
        f"Test user has the '{role}' role with appropriate privileges",
    ]
    if scenario == "negative":
        pre.append(f"Test data prepared with intentionally invalid values for {obj} {detect_action(tc_name)}")
        pre.append("Understand Oracle Fusion 26B validation rules for the feature under test")
    elif scenario == "boundary":
        pre.append(f"Boundary values for {extract_feature(tc_name)} are documented from Oracle 26B specification")
        pre.append(f"A test {obj} or environment is available for boundary testing")
    else:
        pre.append(f"Master data is available: {', '.join(list(meta.get('fields', {}).keys())[:2])}")
        pre.append(f"Required setups for {extract_feature(tc_name)} are completed in Oracle Fusion 26B")
    return pre


def build_test_data(tc_name: str, meta: dict) -> dict:
    fields = dict(meta.get("fields", {}))
    feature = extract_feature(tc_name)
    scenario = detect_scenario_type(tc_name)
    if scenario == "negative":
        # Flip some values to be invalid
        first_key = next(iter(fields), None)
        if first_key:
            fields[first_key] = "INVALID_VALUE_FOR_TEST"
        fields["Test Note"] = f"Use INVALID values to trigger validation error for {feature}"
    elif scenario == "boundary":
        fields["Boundary Type"] = "Min/Max"
        fields["Test Note"] = f"Test at exact boundary limits for {feature}"
    return fields


def build_tc_steps(tc_name: str, module: str) -> dict:
    meta = MODULE_META.get(module, {
        "nav": f"Navigator > {module}",
        "key_object": "record",
        "fields": {"Name": "Test Record 26B", "Status": "Active", "Effective Date": "01/01/2026"},
        "role": "Application User",
        "sub_nav": {},
    })
    if "sub_nav" not in meta:
        meta["sub_nav"] = {}

    scenario = detect_scenario_type(tc_name)
    feature = extract_feature(tc_name)
    nav = get_nav_path(module, tc_name, meta)
    obj = meta.get("key_object", "record")

    if scenario == "negative":
        steps = build_steps_negative(tc_name, module, meta)
    elif scenario == "boundary":
        steps = build_steps_boundary(tc_name, module, meta)
    else:
        steps = build_steps_positive(tc_name, module, meta)

    return {
        "tc_name": tc_name,
        "module": module,
        "release": "26B",
        "scenario_type": scenario,
        "preconditions": build_preconditions(tc_name, module, meta),
        "steps": steps,
        "test_data": build_test_data(tc_name, meta),
        "expected_final_outcome": (
            f"Oracle Fusion 26B successfully handles the '{feature}' "
            f"{'validation error' if scenario == 'negative' else ('boundary condition' if scenario == 'boundary' else 'workflow')} "
            f"in {module} as per specification."
        ),
    }


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main():
    tc_file = Path("/tmp/all_tcs.json")
    if not tc_file.exists():
        print("ERROR: /tmp/all_tcs.json not found. Run the extract first.")
        sys.exit(1)

    by_module = json.loads(tc_file.read_text())
    total_tcs = sum(len(v) for v in by_module.values())
    print(f"Generating steps for {total_tcs} test cases across {len(by_module)} modules...")

    generated = 0
    for module, tc_names in sorted(by_module.items()):
        out_file = OUT_DIR / f"{module.replace('/', '-').replace(' ', '_')}.json"
        # Load existing to preserve any hand-crafted entries
        existing = {}
        if out_file.exists():
            try:
                existing = json.loads(out_file.read_text())
            except Exception:
                pass

        for tc_name in tc_names:
            if tc_name in existing:
                generated += 1
                continue
            existing[tc_name] = build_tc_steps(tc_name, module)
            generated += 1

        out_file.write_text(json.dumps(existing, indent=2, ensure_ascii=False))
        print(f"  [{generated}/{total_tcs}] {module}: {len(tc_names)} TCs written")

    print(f"\nDone! {generated}/{total_tcs} test cases have steps.")
    print(f"Output: {OUT_DIR}")


if __name__ == "__main__":
    main()
