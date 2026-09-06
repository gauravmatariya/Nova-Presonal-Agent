"""
Test Suite for Nova Finance Specialist Agent — Phase 4 Specialist #14
═══════════════════════════════════════════════════════════════════════════════
Comprehensive tests verifying:
  1. Deterministic profitability calculations (Gross, operating, net margins, EBITDA)
  2. Liquidity and solvency ratios (Current, quick ratio, debt-to-equity, interest coverage)
  3. Investment metrics (CAGR, ROI, NPV, IRR bisection solver, payback period)
  4. Business break-even and contribution margin
  5. Multi-currency intelligence (normalization, conversion rates, timestamp tracking)
  6. Financial statement analysis (horizontal YoY and vertical common-size)
  7. Accounting identity cross-checks (Assets = Liabilities + Equity, Cash Flow reconciliation)
  8. Financial modeling scenarios (Base, Best, Worst, Custom with 2D sensitivity matrix)
  9. Anomaly detection: duplicate transactions
 10. Anomaly detection: statistical amount spikes (> 3 std dev)
 11. Document invoice extraction (vendor, line items, subtotal, tax, total)
 12. Invoice arithmetic cross-check (discrepancy detection between items and totals)
 13. Personal finance budgeting (categorization, savings rate, recurring expense detection)
 14. High-impact action safety gate (blocks execution without explicit authorization)
 15. Duplicate action prevention (idempotency fingerprinting prevents duplicate payment submission)
 16. Source provenance tracking (source, timestamp, confidence, file/URL references)
 17. Structured report generation (executive summary, tables, risks, provenance)
 18. Multi-step task checkpoint and resume
 19. Task cancellation and resource cleanup
 20. Dedicated SQLite persistence and schema (all 13 tables, CRUD, secret scrubbing)
 21. Agent registry integration (status ONLINE, capabilities, aliases, keyword inference)
 22. Prompt Creator personalization (4-step specialized finance instruction plan)
"""

import os
import sys
import shutil
import tempfile
import pytest

# Add backend directory to sys.path
_backend_dir = os.path.dirname(os.path.abspath(__file__))
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

from modules.agents.finance_db import FinanceDB, get_finance_db
from modules.agents.finance import (
    FinancialCalculationEngine,
    MultiCurrencyEngine,
    FinancialStatementAnalyzer,
    FinancialModelingEngine,
    FinancialAnomalyDetector,
    FinancialDocumentAnalyzer,
    PersonalFinanceEngine,
    HighImpactActionSafetyGate,
    FinancialReportGenerator,
    FinanceAgent,
    FinancialDomain,
    MetricUnit,
    ValidationStatus,
    ConfidenceLevel,
    ActionStatus,
    CalculationResult,
    CurrencyValue,
    FinanceTaskResult,
    finance_adapter,
)
from modules.agent_registry import (
    AgentRegistry,
    AgentStatus,
    AgentCapability,
    AgentAssignmentPacket,
    get_agent_registry,
    get_agent_selection_engine,
)
from modules.agents.prompt_creator import AgentPersonalizer, RiskLevel


@pytest.fixture
def temp_workspace():
    """Provides an isolated temporary workspace directory."""
    temp_dir = tempfile.mkdtemp(prefix="nova_finance_test_")
    yield temp_dir
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def test_db():
    """Provides an isolated temporary SQLite database."""
    temp_dir = tempfile.mkdtemp(prefix="nova_finance_db_test_")
    db_path = os.path.join(temp_dir, "test_nova_finance.db")
    db = FinanceDB(db_path=db_path)
    yield db
    db.close()
    shutil.rmtree(temp_dir, ignore_errors=True)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Deterministic Profitability Calculations
# ─────────────────────────────────────────────────────────────────────────────

def test_deterministic_profitability_calculations():
    calc = FinancialCalculationEngine()

    # Gross Margin: Revenue 1,000,000, COGS 600,000 -> Gross Profit 400,000 (40%)
    gm = calc.gross_margin(1000000.0, 600000.0)
    assert gm.metric == "gross_margin"
    assert gm.result == 0.40
    assert gm.confidence == 1.0
    assert gm.validation == ValidationStatus.PASSED

    # Operating Margin: Revenue 1,000,000, Operating Income 250,000 -> 25%
    om = calc.operating_margin(1000000.0, 250000.0)
    assert om.result == 0.25
    assert om.validation == ValidationStatus.PASSED

    # Net Margin: Revenue 1,000,000, Net Income 180,000 -> 18%
    nm = calc.net_margin(1000000.0, 180000.0)
    assert nm.result == 0.18
    assert nm.validation == ValidationStatus.PASSED

    # EBITDA: Operating Income 250,000, D&A 50,000 -> 300,000
    eb = calc.ebitda(250000.0, 30000.0, 20000.0)
    assert eb.result == 300000.0
    eb_margin = calc.ebitda_margin(1000000.0, eb.result)
    assert eb_margin.result == 0.30

    # ROE: Net Income 180,000, Equity 900,000 -> 20%
    roe = calc.roe(180000.0, 900000.0)
    assert roe.result == 0.20

    # ROA: Net Income 180,000, Assets 1,500,000 -> 12%
    roa = calc.roa(180000.0, 1500000.0)
    assert roa.result == 0.12


# ─────────────────────────────────────────────────────────────────────────────
# 2. Liquidity and Solvency Ratios
# ─────────────────────────────────────────────────────────────────────────────

def test_liquidity_and_solvency_ratios():
    calc = FinancialCalculationEngine()

    # Current Ratio: Current Assets 500,000, Current Liabilities 250,000 -> 2.0
    cr = calc.current_ratio(500000.0, 250000.0)
    assert cr.result == 2.0
    assert cr.validation == ValidationStatus.PASSED

    # Quick Ratio: Quick Assets (Cash + Marketable Securities + Receivables) 350,000 / 250,000 -> 1.4
    qr = calc.quick_ratio(350000.0, 250000.0)
    assert qr.result == 1.4
    assert qr.validation == ValidationStatus.PASSED

    # Debt-to-Equity: Total Debt 600,000, Total Equity 900,000 -> 0.6667
    de = calc.debt_to_equity(600000.0, 900000.0)
    assert abs(de.result - (600000.0 / 900000.0)) < 1e-4

    # Interest Coverage: Operating Income 250,000, Interest Expense 50,000 -> 5.0x
    ic = calc.interest_coverage(250000.0, 50000.0)
    assert ic.result == 5.0
    assert ic.validation == ValidationStatus.PASSED

    # Working Capital: 500,000 - 250,000 = 250,000
    wc = calc.working_capital(500000.0, 250000.0)
    assert wc.result == 250000.0

    # Free Cash Flow: Operating Cash Flow 320,000, Capex 80,000 -> 240,000
    fcf = calc.free_cash_flow(320000.0, 80000.0)
    assert fcf.result == 240000.0


# ─────────────────────────────────────────────────────────────────────────────
# 3. Investment Metrics (CAGR, ROI, NPV, IRR, Payback)
# ─────────────────────────────────────────────────────────────────────────────

def test_investment_metrics():
    calc = FinancialCalculationEngine()

    # CAGR: Initial 100, Ending 160, 3 periods -> (1.6)^(1/3) - 1 ≈ 0.1696
    cagr_res = calc.cagr(100.0, 160.0, 3)
    assert abs(cagr_res.result - 0.1696) < 1e-3
    assert cagr_res.validation == ValidationStatus.PASSED

    # ROI: Gain 35,000, Cost 100,000 -> 35%
    roi_res = calc.roi(35000.0, 100000.0)
    assert roi_res.result == 0.35

    # NPV: Rate 10%, Outlay 1000, Cash flows [300, 420, 680]
    # NPV = -1000 + 300/1.1 + 420/1.21 + 680/1.331 = -1000 + 272.727 + 347.107 + 510.894 = 130.728
    npv_res = calc.npv(0.10, 1000.0, [300.0, 420.0, 680.0])
    assert abs(npv_res.result - 130.73) < 0.1
    assert npv_res.validation == ValidationStatus.PASSED

    # IRR: Initial Outlay 1000, Cash flows [300, 420, 680] -> approx 16.0% (0.16)
    irr_res = calc.irr(1000.0, [300.0, 420.0, 680.0])
    assert abs(irr_res.result - 0.160) < 0.01
    assert irr_res.validation == ValidationStatus.PASSED

    # Payback Period: Initial Outlay 120,000, Annual Inflow 40,000 -> 3.0 years
    pb_res = calc.payback_period(120000.0, 40000.0)
    assert pb_res.result == 3.0


# ─────────────────────────────────────────────────────────────────────────────
# 4. Business Break-Even and Contribution Margin
# ─────────────────────────────────────────────────────────────────────────────

def test_business_break_even_and_contribution():
    calc = FinancialCalculationEngine()

    # Revenue 500,000, Variable Costs 200,000 -> Contribution Margin 300,000 (60%)
    cm = calc.contribution_margin(500000.0, 200000.0)
    assert cm.result == 300000.0
    cm_ratio = 300000.0 / 500000.0

    # Fixed Costs 150,000, Price/unit 100, Variable Cost/unit 40
    # Break-even units = 150,000 / (100 - 40) = 150,000 / 60 = 2,500 units
    be_units = calc.break_even_units(150000.0, 100.0, 40.0)
    assert be_units.result == 2500.0
    assert be_units.validation == ValidationStatus.PASSED

    # Break-even revenue = 150,000 / 0.60 = 250,000
    be_rev = calc.break_even_revenue(150000.0, cm_ratio)
    assert be_rev.result == 250000.0


# ─────────────────────────────────────────────────────────────────────────────
# 5. Multi-Currency Intelligence
# ─────────────────────────────────────────────────────────────────────────────

def test_multi_currency_intelligence():
    fx = MultiCurrencyEngine()

    # Convert USD 1,000 to EUR (rate 0.92)
    val_eur = fx.convert(1000.0, "USD", "EUR")
    assert val_eur.original_currency == "USD"
    assert val_eur.original_amount == 1000.0
    assert val_eur.target_currency == "EUR"
    assert val_eur.converted_amount == 920.0
    assert val_eur.conversion_rate == 0.92
    assert val_eur.conversion_timestamp is not None

    # Convert INR 83,000 to USD (rate ~ 1/83 = 0.01205)
    val_usd = fx.convert(83000.0, "INR", "USD")
    assert val_usd.original_currency == "INR"
    assert abs(val_usd.converted_amount - 1000.0) < 5.0

    # Normalization of mixed dataset to USD
    mixed_records = [
        {"desc": "US License", "amount": 500.0, "currency": "USD"},
        {"desc": "EU Server", "amount": 460.0, "currency": "EUR"},
        {"desc": "India Support", "amount": 83000.0, "currency": "INR"},
    ]
    normalized = fx.normalize_list(mixed_records, target_currency="USD")
    assert len(normalized) == 3
    # All items normalized to USD
    for item in normalized:
        assert item["target_currency"] == "USD"
        assert "converted_amount" in item
        assert "conversion_rate" in item


# ─────────────────────────────────────────────────────────────────────────────
# 6. Financial Statement Analysis (Horizontal & Vertical)
# ─────────────────────────────────────────────────────────────────────────────

def test_financial_statement_analysis():
    analyzer = FinancialStatementAnalyzer()

    prior_period = {
        "revenue": 1000000.0,
        "cogs": 600000.0,
        "operating_expenses": 200000.0,
        "operating_income": 200000.0,
        "net_income": 150000.0,
    }
    current_period = {
        "revenue": 1250000.0,
        "cogs": 700000.0,
        "operating_expenses": 250000.0,
        "operating_income": 300000.0,
        "net_income": 225000.0,
    }

    # Horizontal YoY Analysis
    h_analysis = analyzer.horizontal_analysis(prior_period, current_period)
    assert "revenue" in h_analysis
    assert h_analysis["revenue"]["growth_rate"] == 0.25  # +25%
    assert h_analysis["revenue"]["dollar_change"] == 250000.0
    assert h_analysis["net_income"]["growth_rate"] == 0.50  # +50%

    # Vertical Common-size Analysis
    v_analysis = analyzer.vertical_analysis(income_statement=current_period)
    inc_pct = v_analysis["income_statement_pct"]
    assert inc_pct["revenue"] == 1.0  # 100% of revenue
    assert inc_pct["cogs"] == (700000.0 / 1250000.0)  # 56%
    assert inc_pct["net_income"] == (225000.0 / 1250000.0)  # 18%


# ─────────────────────────────────────────────────────────────────────────────
# 7. Accounting Identity Cross-Checks
# ─────────────────────────────────────────────────────────────────────────────

def test_accounting_identity_cross_checks():
    analyzer = FinancialStatementAnalyzer()

    # Balanced Balance Sheet: Assets (1,000,000) = Liabilities (400,000) + Equity (600,000)
    balanced_bs = {
        "total_assets": 1000000.0,
        "total_liabilities": 400000.0,
        "total_equity": 600000.0,
    }
    check_balanced = analyzer.verify_accounting_identities(balance_sheet=balanced_bs)
    assert check_balanced["balance_sheet_balanced"] is True
    assert check_balanced["discrepancy"] == 0.0

    # Imbalanced Balance Sheet: Discrepancy detected
    imbalanced_bs = {
        "total_assets": 1000000.0,
        "total_liabilities": 450000.0,
        "total_equity": 600000.0,  # Sum is 1,050,000
    }
    check_imbalanced = analyzer.verify_accounting_identities(balance_sheet=imbalanced_bs)
    assert check_imbalanced["balance_sheet_balanced"] is False
    assert check_imbalanced["discrepancy"] == 50000.0

    # Cash Flow Statement Identity
    cf = {
        "operating_cash_flow": 250000.0,
        "investing_cash_flow": -100000.0,
        "financing_cash_flow": -50000.0,
        "net_change_in_cash": 100000.0,
    }
    check_cf = analyzer.verify_accounting_identities(cash_flow=cf)
    assert check_cf["cash_flow_reconciled"] is True


# ─────────────────────────────────────────────────────────────────────────────
# 8. Financial Modeling Scenarios & Sensitivity Analysis
# ─────────────────────────────────────────────────────────────────────────────

def test_financial_modeling_scenarios():
    modeler = FinancialModelingEngine()

    base_model = {
        "revenue": 1000000.0,
        "cogs": 500000.0,
        "operating_expenses": 250000.0,
        "tax_rate": 0.20,
    }

    scenarios = modeler.generate_scenarios(base_model)
    assert "BASE" in scenarios
    assert "BEST" in scenarios
    assert "WORST" in scenarios

    # Best case has higher revenue (+20%) and improved margin
    assert scenarios["BEST"]["revenue"] > scenarios["BASE"]["revenue"]
    assert scenarios["BEST"]["net_income"] > scenarios["BASE"]["net_income"]

    # Worst case has lower revenue (-20%) and lower net income
    assert scenarios["WORST"]["revenue"] < scenarios["BASE"]["revenue"]
    assert scenarios["WORST"]["net_income"] < scenarios["BASE"]["net_income"]

    # 2D Sensitivity Analysis (Revenue changes vs COGS changes)
    sens_matrix = modeler.sensitivity_analysis(
        base_revenue=1000000.0,
        base_cogs=500000.0,
        revenue_variations=[-0.10, 0.0, 0.10],
        cogs_variations=[-0.05, 0.0, 0.05],
    )
    assert "matrix" in sens_matrix
    assert len(sens_matrix["matrix"]) == 3  # 3 revenue levels
    assert len(sens_matrix["matrix"][0]["cols"]) == 3  # 3 cogs levels


# ─────────────────────────────────────────────────────────────────────────────
# 9. Anomaly Detection: Duplicate Transactions
# ─────────────────────────────────────────────────────────────────────────────

def test_anomaly_detection_duplicate_transactions():
    detector = FinancialAnomalyDetector()

    txs = [
        {"tx_id": "tx1", "vendor": "AWS Cloud", "amount": 1250.0, "date": "2026-09-01T10:00:00Z"},
        {"tx_id": "tx2", "vendor": "Slack Tech", "amount": 800.0, "date": "2026-09-01T11:00:00Z"},
        # Duplicate AWS payment within 2 hours
        {"tx_id": "tx3", "vendor": "AWS Cloud", "amount": 1250.0, "date": "2026-09-01T11:45:00Z"},
        {"tx_id": "tx4", "vendor": "Office Supplies", "amount": 150.0, "date": "2026-09-02T09:00:00Z"},
    ]

    duplicates = detector.detect_duplicate_transactions(txs)
    assert len(duplicates) >= 1
    dup = duplicates[0]
    assert dup["vendor"] == "AWS Cloud"
    assert dup["amount"] == 1250.0
    assert "potential duplicate detected" in dup["reason"].lower()


# ─────────────────────────────────────────────────────────────────────────────
# 10. Anomaly Detection: Statistical Amount Spikes (> 3 Std Dev)
# ─────────────────────────────────────────────────────────────────────────────

def test_anomaly_detection_unusual_amount_spikes():
    detector = FinancialAnomalyDetector()

    # Normal recurring transactions around 100-200 with one massive 9,500 spike
    txs = [
        {"tx_id": f"t_{i}", "vendor": "Vendor Normal", "amount": 150.0 + (i % 5) * 10}
        for i in range(30)
    ]
    txs.append({"tx_id": "t_spike", "vendor": "Surprise Vendor", "amount": 9500.0})

    outliers = detector.detect_amount_outliers(txs, std_threshold=3.0)
    assert len(outliers) == 1
    assert outliers[0]["tx_id"] == "t_spike"
    assert outliers[0]["amount"] == 9500.0
    assert "statistical outlier" in outliers[0]["reason"].lower()


# ─────────────────────────────────────────────────────────────────────────────
# 11. Document Invoice Extraction
# ─────────────────────────────────────────────────────────────────────────────

def test_document_invoice_extraction():
    analyzer = FinancialDocumentAnalyzer()

    sample_invoice = """
    INVOICE #INV-2026-8941
    Date: 2026-08-15
    Vendor: Acme Enterprise Cloud Services Inc.
    Billing To: Nova Global Corp

    Item 1: Server Compute Cluster - 1,200.00
    Item 2: Database Replication Storage - 400.00
    Item 3: Enterprise Dedicated Support - 400.00

    Subtotal: 2,000.00
    Tax (10%): 200.00
    Total Amount: 2,200.00
    Currency: USD
    """

    extracted = analyzer.extract_invoice(sample_invoice)
    assert extracted["invoice_number"] == "INV-2026-8941"
    assert "Acme Enterprise" in extracted["vendor"]
    assert extracted["subtotal"] == 2000.0
    assert extracted["tax"] == 200.0
    assert extracted["total"] == 2200.0
    assert extracted["currency"] == "USD"
    assert len(extracted["line_items"]) >= 3


# ─────────────────────────────────────────────────────────────────────────────
# 12. Invoice Arithmetic Cross-Check
# ─────────────────────────────────────────────────────────────────────────────

def test_invoice_arithmetic_cross_check():
    analyzer = FinancialDocumentAnalyzer()

    # 1. Correct arithmetic invoice
    valid_inv = {
        "subtotal": 2000.0,
        "tax": 200.0,
        "total": 2200.0,
        "line_items": [{"amount": 1200.0}, {"amount": 400.0}, {"amount": 400.0}],
    }
    valid_res = analyzer.verify_invoice_arithmetic(valid_inv)
    assert valid_res["is_arithmetically_valid"] is True
    assert len(valid_res["discrepancies"]) == 0

    # 2. Arithmetic discrepancy invoice (Subtotal 2000 + Tax 200 != Total 2500)
    invalid_inv = {
        "subtotal": 2000.0,
        "tax": 200.0,
        "total": 2500.0,  # 300 mismatch
        "line_items": [{"amount": 1200.0}, {"amount": 400.0}],  # Items sum to 1600 != 2000
    }
    invalid_res = analyzer.verify_invoice_arithmetic(invalid_inv)
    assert invalid_res["is_arithmetically_valid"] is False
    assert len(invalid_res["discrepancies"]) >= 1


# ─────────────────────────────────────────────────────────────────────────────
# 13. Personal Finance Budgeting & Recurring Expense Detection
# ─────────────────────────────────────────────────────────────────────────────

def test_personal_finance_budgeting():
    engine = PersonalFinanceEngine()

    income = 6000.0
    expenses = [
        {"category": "Housing", "amount": 1800.0},
        {"category": "Food & Groceries", "amount": 600.0},
        {"category": "Utilities", "amount": 250.0},
        {"category": "Transportation", "amount": 350.0},
        {"category": "Entertainment", "amount": 400.0},
    ]

    budget_res = engine.analyze_budget(income, expenses)
    assert budget_res["total_income"] == 6000.0
    assert budget_res["total_expenses"] == 3400.0
    assert budget_res["net_savings"] == 2600.0
    assert abs(budget_res["savings_rate"] - (2600.0 / 6000.0)) < 1e-3

    # Recurring expense detection (Netflix, Spotify, Rent appearing across multiple months)
    historical_txs = [
        {"desc": "Netflix Subscription", "amount": 15.99, "month": "2026-06"},
        {"desc": "Netflix Subscription", "amount": 15.99, "month": "2026-07"},
        {"desc": "Netflix Subscription", "amount": 15.99, "month": "2026-08"},
        {"desc": "One-off Dinner", "amount": 120.0, "month": "2026-07"},
    ]
    recurring = engine.detect_recurring_expenses(historical_txs)
    assert len(recurring) == 1
    assert "Netflix" in recurring[0]["description"]
    assert recurring[0]["frequency"] == 3


# ─────────────────────────────────────────────────────────────────────────────
# 14. High-Impact Action Safety Gate
# ─────────────────────────────────────────────────────────────────────────────

def test_high_impact_action_safety_gate(test_db):
    gate = HighImpactActionSafetyGate()

    preview = gate.preview_action(
        action_type="BANK_WIRE_TRANSFER",
        target="Vendor Account #99281-CHASE",
        amount=75000.0,
        currency="USD",
        task_id="task_fin_sec_001",
    )
    assert preview["status"] == ActionStatus.AWAITING_CONFIRMATION
    assert preview["amount"] == 75000.0
    assert preview["requires_explicit_authorization"] is True

    # 1. Attempt execution WITHOUT authorization -> BLOCKED
    unauthorized_exec = gate.evaluate_and_execute(preview, is_authorized=False, db=test_db)
    assert unauthorized_exec["status"] == ActionStatus.BLOCKED
    assert "authorization required" in unauthorized_exec["message"].lower()

    # 2. Attempt execution WITH explicit authorization -> SUCCEEDED
    authorized_exec = gate.evaluate_and_execute(preview, is_authorized=True, db=test_db)
    assert authorized_exec["status"] == ActionStatus.SUCCEEDED
    assert authorized_exec["idempotency_key"] is not None


# ─────────────────────────────────────────────────────────────────────────────
# 15. Duplicate Action Prevention (Idempotency Fingerprinting)
# ─────────────────────────────────────────────────────────────────────────────

def test_duplicate_action_prevention(test_db):
    gate = HighImpactActionSafetyGate()

    preview = gate.preview_action(
        action_type="PAYROLL_DISBURSEMENT",
        target="Employee Batch #08",
        amount=142000.0,
        currency="USD",
        task_id="task_fin_idem_001",
    )

    # First authorized execution succeeds
    first_res = gate.evaluate_and_execute(preview, is_authorized=True, db=test_db)
    assert first_res["status"] == ActionStatus.SUCCEEDED

    # Second execution with exact same preview/idempotency key -> DUPLICATE DETECTED
    second_res = gate.evaluate_and_execute(preview, is_authorized=True, db=test_db)
    assert second_res["status"] == ActionStatus.DUPLICATE_PREVENTED
    assert "duplicate action prevented" in second_res["message"].lower()


# ─────────────────────────────────────────────────────────────────────────────
# 16. Source Provenance Tracking
# ─────────────────────────────────────────────────────────────────────────────

def test_source_provenance_tracking(test_db):
    test_db.save_task(
        task_id="task_source_001",
        user_goal="Research Apple 10-K",
        domain=FinancialDomain.CORPORATE_FINANCE.value,
        currency="USD",
    )

    source_id = test_db.record_source(
        task_id="task_source_001",
        title="Apple Inc. 2025 Form 10-K Annual Report",
        source_type="SEC_EDGAR_FILING",
        location="https://www.sec.gov/edgar/data/320193/aapl-20250927.htm",
        publication_date="2025-10-31",
        confidence=0.99,
        notes="Primary authoritative filing for FY2025 financials",
    )
    assert source_id > 0

    sources = test_db.get_sources("task_source_001")
    assert len(sources) == 1
    assert sources[0]["source_type"] == "SEC_EDGAR_FILING"
    assert sources[0]["confidence"] == 0.99
    assert "Apple Inc." in sources[0]["title"]


# ─────────────────────────────────────────────────────────────────────────────
# 17. Structured Report Generation
# ─────────────────────────────────────────────────────────────────────────────

def test_report_generation():
    generator = FinancialReportGenerator()

    report_md = generator.generate_executive_report(
        task_id="task_rep_001",
        objective="Analyze Enterprise SaaS Unit Economics",
        metrics=[
            {"name": "Gross Margin", "value": "78.5%", "status": "Healthy"},
            {"name": "Net Retention Rate", "value": "124%", "status": "Best-in-class"},
            {"name": "CAC Payback", "value": "11.2 months", "status": "Optimized"},
        ],
        findings=[
            "Subscription revenue expanded 34% YoY with gross margins steady above 78%.",
            "Customer Acquisition Cost decreased 8% due to organic referral growth.",
        ],
        risks=[
            "Customer churn in mid-market tier slightly ticked up by 0.4%.",
        ],
        anomalies=[],
        sources=["Q3 FY2026 Financial Statements", "Stripe Billing Analytics"],
    )

    assert "# FINANCIAL INTELLIGENCE REPORT" in report_md
    assert "Analyze Enterprise SaaS Unit Economics" in report_md
    assert "Gross Margin" in report_md
    assert "78.5%" in report_md
    assert "Customer Acquisition Cost" in report_md
    assert "Q3 FY2026 Financial Statements" in report_md


# ─────────────────────────────────────────────────────────────────────────────
# 18. Task Checkpoint and Resume
# ─────────────────────────────────────────────────────────────────────────────

def test_task_checkpoint_and_resume(test_db):
    agent = FinanceAgent(db=test_db)

    task_id = "task_chk_resume_001"
    test_db.save_task(
        task_id=task_id,
        user_goal="Compute multi-year DCF model",
        domain=FinancialDomain.FINANCIAL_MODELS.value,
        currency="USD",
    )

    # Save checkpoint after ratio analysis step
    test_db.save_checkpoint(
        task_id=task_id,
        step_name="ratio_analysis_complete",
        completed_steps=["data_ingest", "ratios"],
        current_state={"calculated_wacc": 0.085, "terminal_growth": 0.025},
        remaining_steps=["dcf_projection", "sensitivity_table"],
    )

    # Inspect checkpoint retrieval
    chk = test_db.get_checkpoint(task_id)
    assert chk is not None
    assert chk["step_name"] == "ratio_analysis_complete"
    assert "data_ingest" in chk["completed_steps"]
    assert chk["current_state"]["calculated_wacc"] == 0.085

    # Resume task execution
    resume_res = agent.resume_task(task_id)
    assert resume_res.status == "completed"
    assert resume_res.task_id == task_id


# ─────────────────────────────────────────────────────────────────────────────
# 19. Task Cancellation and Resource Cleanup
# ─────────────────────────────────────────────────────────────────────────────

def test_task_cancellation_and_cleanup(test_db):
    agent = FinanceAgent(db=test_db)

    task_id = "task_cancel_001"
    test_db.save_task(
        task_id=task_id,
        user_goal="Long running financial Monte Carlo simulation",
        domain=FinancialDomain.FINANCIAL_MODELS.value,
        currency="USD",
    )

    # Cancel task
    cancelled = agent.cancel_task(task_id)
    assert cancelled is True

    task_record = test_db.get_task(task_id)
    assert task_record["status"] == "cancelled"


# ─────────────────────────────────────────────────────────────────────────────
# 20. Dedicated SQLite Persistence and Schema (13 Tables)
# ─────────────────────────────────────────────────────────────────────────────

def test_sqlite_persistence_and_schema(test_db):
    # Verify all 13 tables exist
    tables = test_db.list_tables()
    expected_tables = {
        "finance_tasks",
        "finance_contexts",
        "finance_sources",
        "financial_metrics",
        "financial_models",
        "financial_reports",
        "financial_transactions",
        "financial_assumptions",
        "financial_scenarios",
        "financial_anomalies",
        "finance_checkpoints",
        "finance_execution_history",
        "finance_memory",
    }
    for table in expected_tables:
        assert table in tables, f"Expected table '{table}' missing from database"

    # Secret Scrubbing test
    test_db.save_task(
        task_id="task_sec_001",
        user_goal="Check payment status with api_key=sk_live_9928172648192847 and token=ghp_abcdef123456",
        domain=FinancialDomain.BUSINESS_FINANCE.value,
        currency="USD",
    )
    retrieved = test_db.get_task("task_sec_001")
    assert "sk_live_9928172648192847" not in retrieved["user_goal"]
    assert "[REDACTED_API_KEY]" in retrieved["user_goal"]
    assert "ghp_abcdef123456" not in retrieved["user_goal"]


# ─────────────────────────────────────────────────────────────────────────────
# 21. Agent Registry Integration (Status ONLINE, Capabilities, Aliases)
# ─────────────────────────────────────────────────────────────────────────────

def test_agent_registry_integration():
    registry = get_agent_registry()

    # Check finance_agent is registered and ONLINE
    descriptor = registry.get_agent("finance_agent")
    assert descriptor is not None
    assert descriptor.status == AgentStatus.ONLINE
    assert AgentCapability.FINANCIAL_ANALYSIS in descriptor.capabilities

    # Check aliases resolution
    assert registry.resolve_agent_name("financial_agent") == "finance_agent"
    assert registry.resolve_agent_name("fin_agent") == "finance_agent"
    assert registry.resolve_agent_name("finance_analyst_agent") == "finance_agent"

    # Check capability engine keyword matching
    selection_engine = get_agent_selection_engine()
    selected = selection_engine.select_agent("Analyze balance sheet, revenue growth and EBITDA margin")
    assert selected == "finance_agent"


# ─────────────────────────────────────────────────────────────────────────────
# 22. Prompt Creator Personalization (4-Step Specialized Finance Plan)
# ─────────────────────────────────────────────────────────────────────────────

def test_prompt_creator_personalization():
    context = {
        "company": "Microsoft Corp",
        "financial_domain": "corporate_finance",
        "currency": "USD",
    }
    plan = AgentPersonalizer.personalize(
        agent_id="finance_agent",
        goal="Perform quarterly corporate finance analysis for Microsoft Corp",
        subgoal="Calculate profitability ratios and cash flow sustainability",
        context=context,
        risk=RiskLevel.LOW,
    )

    assert "instructions" in plan
    assert len(plan["instructions"]) == 4

    step_tools = [s["tool"] for s in plan["instructions"]]
    assert "financial_data_engine" in step_tools
    assert "financial_calculation_engine" in step_tools
    assert "financial_modeling_engine" in step_tools
    assert "cross_check_and_reporting_engine" in step_tools

    # Verification plan assertions
    assert "verification_plan" in plan
    assert "verification_method" in plan["verification_plan"]
    assert "nova_finance_agent.db" in str(plan["verification_plan"]["completion_criteria"])

    # Failure handling
    assert "failure_handling" in plan
    assert "DATA_MISMATCH" in plan["failure_handling"]["error_classification"]
    assert "prohibited_actions" in plan["failure_handling"]["recovery_boundaries"]
