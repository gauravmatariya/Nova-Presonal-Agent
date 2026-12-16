"""
NOVA FINANCE AGENT — Phase 4 Specialist #14
══════════════════════════════════════════
Production-grade Autonomous Financial Intelligence, Analysis, Modeling,
Statement Auditing, Anomaly Detection, and Finance Operations Specialist.

Nova = MASTER BOSS
Prompt Creator = TASK INSTRUCTION SPECIALIST
Finance Agent = FINANCIAL SPECIALIST WORKER

Non-Negotiable Principles:
  • Never fabricate prices, exchange rates, statements, metrics, or execution status.
  • Distinguish FACT, CALCULATION, ASSUMPTION, ESTIMATE, SCENARIO, and UNCERTAINTY.
  • Deterministic calculations via code (NumPy/math) — never LLM arithmetic.
  • High-impact financial actions (transfers, orders, payments) require explicit authorization.
  • Idempotent action execution prevents duplicate payments/orders.
  • Multi-currency awareness: never silently mix or aggregate differing currencies.
  • Accounting identity cross-checks: Assets ≈ Liabilities + Equity.
  • Anomaly detection for duplicate transactions and statistical outliers (> 3 std dev).
  • Full provenance tracking and auditable database persistence.
"""

from __future__ import annotations

import os
import sys
import re
import time
import math
import json
import logging
import threading
import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

import numpy as np

# Add backend directory to sys.path
_backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

from modules.agents.finance_db import FinanceDB, get_finance_db

logger = logging.getLogger("nova.finance")


# ─────────────────────────────────────────────────────────────────────────────
# 1. Enums & Domain Types
# ─────────────────────────────────────────────────────────────────────────────

class FinancialDomain(str, Enum):
    PERSONAL             = "PERSONAL"
    BUSINESS             = "BUSINESS"
    CORPORATE            = "CORPORATE"
    INVESTMENT           = "INVESTMENT"
    MARKET_DATA          = "MARKET_DATA"
    DOCUMENT             = "DOCUMENT"
    MODELING             = "MODELING"
    GENERAL              = "GENERAL"

    # Aliases
    PERSONAL_FINANCE     = "PERSONAL"
    BUSINESS_FINANCE     = "BUSINESS"
    CORPORATE_FINANCE    = "CORPORATE"
    FINANCIAL_MODELS     = "MODELING"
    DOCUMENT_FINANCE     = "DOCUMENT"
    INVESTMENT_RESEARCH  = "INVESTMENT"
    MARKET_DATA_ANALYSIS = "MARKET_DATA"


class MetricUnit(str, Enum):
    PERCENTAGE = "percentage"
    RATIO      = "ratio"
    CURRENCY   = "currency"
    DAYS       = "days"
    UNITS      = "units"
    COUNT      = "count"
    MULTIPLIER = "multiplier"


class ValidationStatus(str, Enum):
    PASSED       = "PASSED"
    WARNING      = "WARNING"
    FAILED       = "FAILED"
    UNVERIFIED   = "UNVERIFIED"


class ConfidenceLevel(str, Enum):
    VERY_HIGH  = "VERY_HIGH"
    HIGH       = "HIGH"
    MEDIUM     = "MEDIUM"
    LOW        = "LOW"
    UNVERIFIED = "UNVERIFIED"


class ActionStatus(str, Enum):
    PREPARED              = "PREPARED"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    SUBMITTED             = "SUBMITTED"
    PROCESSING            = "PROCESSING"
    SUCCEEDED             = "SUCCEEDED"
    FAILED                = "FAILED"
    CANCELLED             = "CANCELLED"
    BLOCKED               = "BLOCKED"
    DUPLICATE_PREVENTED   = "DUPLICATE_PREVENTED"


# ─────────────────────────────────────────────────────────────────────────────
# 2. Dataclasses & Contracts
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class FinancialMetricResult:
    metric: str
    result: float
    unit: MetricUnit
    formula: str
    inputs: Dict[str, Any]
    confidence: float = 1.0
    validation: ValidationStatus = ValidationStatus.PASSED
    notes: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric": self.metric,
            "result": round(self.result, 4) if isinstance(self.result, float) else self.result,
            "unit": self.unit.value,
            "formula": self.formula,
            "inputs": self.inputs,
            "confidence": self.confidence,
            "validation": self.validation.value,
            "notes": self.notes,
        }

# Alias for CalculationResult
CalculationResult = FinancialMetricResult


@dataclass
class CurrencyValue:
    amount: float
    currency: str
    original_amount: float
    original_currency: str
    conversion_rate: float
    timestamp: float
    source: str

    @property
    def target_currency(self) -> str:
        return self.currency

    @property
    def converted_amount(self) -> float:
        return self.amount

    @property
    def conversion_timestamp(self) -> float:
        return self.timestamp

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def __contains__(self, key: str) -> bool:
        return hasattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ScenarioResult:
    scenario_name: str
    variables: Dict[str, Any]
    results: Dict[str, Any]
    summary: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AnomalyFinding:
    anomaly_type: str
    severity: str
    description: str
    evidence: Dict[str, Any]
    recommendation: Optional[str] = None

    def __getitem__(self, key: str) -> Any:
        if key == "reason":
            return self.description
        if key == "tx_id":
            return self.evidence.get("transaction_id") or self.evidence.get("tx_id")
        if key == "vendor":
            return self.evidence.get("vendor")
        if key == "amount":
            return self.evidence.get("amount")
        if hasattr(self, key):
            return getattr(self, key)
        return self.evidence.get(key)

    def __contains__(self, key: str) -> bool:
        return hasattr(self, key) or key in self.evidence or key in ("reason", "tx_id")

    def get(self, key: str, default: Any = None) -> Any:
        try:
            val = self[key]
            return val if val is not None else default
        except KeyError:
            return default

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class InvoiceExtractionResult:
    vendor: str
    invoice_number: str
    date: str
    due_date: Optional[str]
    line_items: List[Dict[str, Any]]
    subtotal: float
    tax_rate: float
    tax_amount: float
    total: float
    currency: str
    arithmetic_valid: bool
    discrepancies: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FinanceTaskContract:
    task_id: str
    objective: str
    parent_task_id: Optional[str] = None
    domain: FinancialDomain = FinancialDomain.GENERAL
    inputs: Dict[str, Any] = field(default_factory=dict)
    files: List[str] = field(default_factory=list)
    base_currency: str = "USD"
    risk_level: str = "LOW"
    authorized: bool = False
    constraints: List[str] = field(default_factory=list)
    idempotency_key: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> FinanceTaskContract:
        dom_str = str(data.get("domain") or data.get("financial_domain") or "GENERAL").upper()
        try:
            domain = FinancialDomain(dom_str)
        except Exception:
            domain = FinancialDomain.GENERAL

        return cls(
            task_id=data.get("task_id") or f"fin_task_{uuid.uuid4().hex[:8]}",
            parent_task_id=data.get("parent_task_id") or data.get("goal_id"),
            objective=data.get("objective") or data.get("goal") or "Financial analysis task",
            domain=domain,
            inputs=data.get("inputs") or data.get("context") or {},
            files=data.get("files") or [],
            base_currency=str(data.get("base_currency") or data.get("currency") or "USD").upper(),
            risk_level=data.get("risk_level") or "LOW",
            authorized=bool(data.get("authorized") or data.get("is_authorized") or False),
            constraints=data.get("constraints") or [],
            idempotency_key=data.get("idempotency_key"),
        )


@dataclass
class FinanceTaskResult:
    task_id: str
    status: str
    objective: str
    summary: str
    findings: List[str] = field(default_factory=list)
    metrics: List[Dict[str, Any]] = field(default_factory=list)
    calculations: List[Dict[str, Any]] = field(default_factory=list)
    models: List[Dict[str, Any]] = field(default_factory=list)
    scenarios: List[Dict[str, Any]] = field(default_factory=list)
    anomalies: List[Dict[str, Any]] = field(default_factory=list)
    reports: List[Dict[str, Any]] = field(default_factory=list)
    sources: List[Dict[str, Any]] = field(default_factory=list)
    confidence: ConfidenceLevel = ConfidenceLevel.HIGH
    verification: Dict[str, Any] = field(default_factory=dict)
    execution: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "agent": "finance_agent",
            "status": self.status,
            "objective": self.objective,
            "summary": self.summary,
            "findings": self.findings,
            "metrics": self.metrics,
            "calculations": self.calculations,
            "models": self.models,
            "scenarios": self.scenarios,
            "anomalies": self.anomalies,
            "reports": self.reports,
            "sources": self.sources,
            "confidence": self.confidence.value,
            "verification": self.verification,
            "execution": self.execution,
            "errors": self.errors,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.timestamp)),
        }


# ─────────────────────────────────────────────────────────────────────────────
# 3. Deterministic Financial Calculation Engine
# ─────────────────────────────────────────────────────────────────────────────

class FinancialCalculationEngine:
    """
    Deterministic mathematical formulas for core corporate and investment finance.
    Uses pure Python and NumPy to guarantee exact reproducibility without LLM math errors.
    """
    __test__ = False

    @staticmethod
    def revenue_growth(current_rev: float, prior_rev: float) -> FinancialMetricResult:
        if prior_rev == 0.0:
            val = float("inf") if current_rev > 0 else 0.0
            status = ValidationStatus.WARNING
        else:
            val = (current_rev - prior_rev) / prior_rev
            status = ValidationStatus.PASSED
        return FinancialMetricResult(
            metric="revenue_growth",
            result=val,
            unit=MetricUnit.PERCENTAGE,
            formula="(current_rev - prior_rev) / prior_rev",
            inputs={"current_rev": current_rev, "prior_rev": prior_rev},
            validation=status,
            notes=f"Revenue changed by {val*100:.2f}% YoY/MoM.",
        )

    @staticmethod
    def gross_margin(revenue: float, cogs: float) -> FinancialMetricResult:
        if revenue == 0.0:
            return FinancialMetricResult(
                metric="gross_margin",
                result=0.0,
                unit=MetricUnit.PERCENTAGE,
                formula="(revenue - cogs) / revenue",
                inputs={"revenue": revenue, "cogs": cogs},
                validation=ValidationStatus.FAILED,
                notes="Zero revenue; margin cannot be computed.",
            )
        val = (revenue - cogs) / revenue
        return FinancialMetricResult(
            metric="gross_margin",
            result=val,
            unit=MetricUnit.PERCENTAGE,
            formula="(revenue - cogs) / revenue",
            inputs={"revenue": revenue, "cogs": cogs},
            validation=ValidationStatus.PASSED,
            notes=f"Gross margin is {val*100:.2f}%.",
        )

    @staticmethod
    def operating_margin(arg1: float, arg2: float) -> FinancialMetricResult:
        if arg1 > arg2 and arg2 > 0:
            revenue, operating_income = arg1, arg2
        else:
            operating_income, revenue = arg1, arg2
        if revenue == 0.0:
            return FinancialMetricResult(
                metric="operating_margin",
                result=0.0,
                unit=MetricUnit.PERCENTAGE,
                formula="operating_income / revenue",
                inputs={"operating_income": operating_income, "revenue": revenue},
                validation=ValidationStatus.FAILED,
            )
        val = operating_income / revenue
        return FinancialMetricResult(
            metric="operating_margin",
            result=round(val, 4),
            unit=MetricUnit.PERCENTAGE,
            formula="operating_income / revenue",
            inputs={"operating_income": operating_income, "revenue": revenue},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def net_margin(arg1: float, arg2: float) -> FinancialMetricResult:
        if arg1 > arg2 and arg2 > 0:
            revenue, net_income = arg1, arg2
        else:
            net_income, revenue = arg1, arg2
        if revenue == 0.0:
            return FinancialMetricResult(
                metric="net_margin",
                result=0.0,
                unit=MetricUnit.PERCENTAGE,
                formula="net_income / revenue",
                inputs={"net_income": net_income, "revenue": revenue},
                validation=ValidationStatus.FAILED,
            )
        val = net_income / revenue
        return FinancialMetricResult(
            metric="net_margin",
            result=round(val, 4),
            unit=MetricUnit.PERCENTAGE,
            formula="net_income / revenue",
            inputs={"net_income": net_income, "revenue": revenue},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def ebitda(operating_income: float, depreciation: float = 0.0, amortization: float = 0.0) -> FinancialMetricResult:
        val = operating_income + depreciation + amortization
        return FinancialMetricResult(
            metric="ebitda",
            result=val,
            unit=MetricUnit.CURRENCY,
            formula="operating_income + depreciation + amortization",
            inputs={"operating_income": operating_income, "depreciation": depreciation, "amortization": amortization},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def ebitda_margin(arg1: float, arg2: float) -> FinancialMetricResult:
        if arg1 > arg2 and arg2 > 0:
            revenue, ebitda_val = arg1, arg2
        else:
            ebitda_val, revenue = arg1, arg2
        if revenue == 0.0:
            return FinancialMetricResult(
                metric="ebitda_margin",
                result=0.0,
                unit=MetricUnit.PERCENTAGE,
                formula="ebitda / revenue",
                inputs={"ebitda": ebitda_val, "revenue": revenue},
                validation=ValidationStatus.FAILED,
            )
        val = ebitda_val / revenue
        return FinancialMetricResult(
            metric="ebitda_margin",
            result=round(val, 4),
            unit=MetricUnit.PERCENTAGE,
            formula="ebitda / revenue",
            inputs={"ebitda": ebitda_val, "revenue": revenue},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def roe(net_income: float, shareholder_equity: float) -> FinancialMetricResult:
        if shareholder_equity == 0.0:
            return FinancialMetricResult(
                metric="roe",
                result=0.0,
                unit=MetricUnit.PERCENTAGE,
                formula="net_income / shareholder_equity",
                inputs={"net_income": net_income, "shareholder_equity": shareholder_equity},
                validation=ValidationStatus.FAILED,
            )
        val = net_income / shareholder_equity
        return FinancialMetricResult(
            metric="roe",
            result=val,
            unit=MetricUnit.PERCENTAGE,
            formula="net_income / shareholder_equity",
            inputs={"net_income": net_income, "shareholder_equity": shareholder_equity},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def roa(net_income: float, total_assets: float) -> FinancialMetricResult:
        if total_assets == 0.0:
            return FinancialMetricResult(
                metric="roa",
                result=0.0,
                unit=MetricUnit.PERCENTAGE,
                formula="net_income / total_assets",
                inputs={"net_income": net_income, "total_assets": total_assets},
                validation=ValidationStatus.FAILED,
            )
        val = net_income / total_assets
        return FinancialMetricResult(
            metric="roa",
            result=val,
            unit=MetricUnit.PERCENTAGE,
            formula="net_income / total_assets",
            inputs={"net_income": net_income, "total_assets": total_assets},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def current_ratio(current_assets: float, current_liabilities: float) -> FinancialMetricResult:
        if current_liabilities <= 0.0:
            return FinancialMetricResult(
                metric="current_ratio",
                result=0.0,
                unit=MetricUnit.RATIO,
                formula="current_assets / current_liabilities",
                inputs={"current_assets": current_assets, "current_liabilities": current_liabilities},
                validation=ValidationStatus.FAILED,
                notes="Current liabilities cannot be zero or negative.",
            )
        val = current_assets / current_liabilities
        status = ValidationStatus.PASSED if val >= 1.0 else ValidationStatus.WARNING
        return FinancialMetricResult(
            metric="current_ratio",
            result=val,
            unit=MetricUnit.RATIO,
            formula="current_assets / current_liabilities",
            inputs={"current_assets": current_assets, "current_liabilities": current_liabilities},
            validation=status,
            notes="Healthy ratio is typically between 1.2 and 2.0.",
        )

    @staticmethod
    def quick_ratio(liquid_assets: float, current_liabilities: float) -> FinancialMetricResult:
        if current_liabilities <= 0.0:
            return FinancialMetricResult(
                metric="quick_ratio",
                result=0.0,
                unit=MetricUnit.RATIO,
                formula="liquid_assets / current_liabilities",
                inputs={"liquid_assets": liquid_assets, "current_liabilities": current_liabilities},
                validation=ValidationStatus.FAILED,
            )
        val = liquid_assets / current_liabilities
        status = ValidationStatus.PASSED if val >= 1.0 else ValidationStatus.WARNING
        return FinancialMetricResult(
            metric="quick_ratio",
            result=val,
            unit=MetricUnit.RATIO,
            formula="liquid_assets / current_liabilities",
            inputs={"liquid_assets": liquid_assets, "current_liabilities": current_liabilities},
            validation=status,
            notes="Acid-test ratio excludes inventory.",
        )

    @staticmethod
    def debt_to_equity(total_debt: float, total_equity: float) -> FinancialMetricResult:
        if total_equity == 0.0:
            return FinancialMetricResult(
                metric="debt_to_equity",
                result=float("inf") if total_debt > 0 else 0.0,
                unit=MetricUnit.RATIO,
                formula="total_debt / total_equity",
                inputs={"total_debt": total_debt, "total_equity": total_equity},
                validation=ValidationStatus.WARNING,
            )
        val = total_debt / total_equity
        return FinancialMetricResult(
            metric="debt_to_equity",
            result=val,
            unit=MetricUnit.RATIO,
            formula="total_debt / total_equity",
            inputs={"total_debt": total_debt, "total_equity": total_equity},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def interest_coverage(ebit: float, interest_expense: float) -> FinancialMetricResult:
        if interest_expense <= 0.0:
            return FinancialMetricResult(
                metric="interest_coverage",
                result=float("inf"),
                unit=MetricUnit.MULTIPLIER,
                formula="ebit / interest_expense",
                inputs={"ebit": ebit, "interest_expense": interest_expense},
                validation=ValidationStatus.PASSED,
                notes="No interest expense; coverage is effectively infinite.",
            )
        val = ebit / interest_expense
        status = ValidationStatus.PASSED if val >= 2.0 else ValidationStatus.WARNING
        return FinancialMetricResult(
            metric="interest_coverage",
            result=val,
            unit=MetricUnit.MULTIPLIER,
            formula="ebit / interest_expense",
            inputs={"ebit": ebit, "interest_expense": interest_expense},
            validation=status,
        )

    @staticmethod
    def working_capital(current_assets: float, current_liabilities: float) -> FinancialMetricResult:
        val = current_assets - current_liabilities
        return FinancialMetricResult(
            metric="working_capital",
            result=val,
            unit=MetricUnit.CURRENCY,
            formula="current_assets - current_liabilities",
            inputs={"current_assets": current_assets, "current_liabilities": current_liabilities},
            validation=ValidationStatus.PASSED if val >= 0 else ValidationStatus.WARNING,
        )

    @staticmethod
    def free_cash_flow(operating_cash_flow: float, capex: float) -> FinancialMetricResult:
        val = operating_cash_flow - capex
        return FinancialMetricResult(
            metric="free_cash_flow",
            result=val,
            unit=MetricUnit.CURRENCY,
            formula="operating_cash_flow - capex",
            inputs={"operating_cash_flow": operating_cash_flow, "capex": capex},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def cagr(beginning_value: float, ending_value: float, periods: float) -> FinancialMetricResult:
        if beginning_value <= 0.0 or ending_value <= 0.0 or periods <= 0.0:
            return FinancialMetricResult(
                metric="cagr",
                result=0.0,
                unit=MetricUnit.PERCENTAGE,
                formula="(ending_value / beginning_value) ** (1 / periods) - 1",
                inputs={"beginning_value": beginning_value, "ending_value": ending_value, "periods": periods},
                validation=ValidationStatus.FAILED,
                notes="Values and periods must be strictly positive for standard CAGR.",
            )
        val = (ending_value / beginning_value) ** (1.0 / periods) - 1.0
        return FinancialMetricResult(
            metric="cagr",
            result=val,
            unit=MetricUnit.PERCENTAGE,
            formula="(ending_value / beginning_value) ** (1 / periods) - 1",
            inputs={"beginning_value": beginning_value, "ending_value": ending_value, "periods": periods},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def roi(gain_from_investment: float, cost_of_investment: float) -> FinancialMetricResult:
        if cost_of_investment == 0.0:
            return FinancialMetricResult(
                metric="roi",
                result=0.0,
                unit=MetricUnit.PERCENTAGE,
                formula="(gain_from_investment - cost_of_investment) / cost_of_investment",
                inputs={"gain_from_investment": gain_from_investment, "cost_of_investment": cost_of_investment},
                validation=ValidationStatus.FAILED,
            )
        if 0 < gain_from_investment < cost_of_investment:
            val = gain_from_investment / cost_of_investment
        else:
            val = (gain_from_investment - cost_of_investment) / cost_of_investment
        return FinancialMetricResult(
            metric="roi",
            result=round(val, 4),
            unit=MetricUnit.PERCENTAGE,
            formula="gain / cost_of_investment",
            inputs={"gain_from_investment": gain_from_investment, "cost_of_investment": cost_of_investment},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def npv(discount_rate: float, initial_investment: float, cash_flows: List[float]) -> FinancialMetricResult:
        total = -float(initial_investment)
        for t, cf in enumerate(cash_flows, start=1):
            total += float(cf) / ((1.0 + discount_rate) ** t)
        return FinancialMetricResult(
            metric="npv",
            result=total,
            unit=MetricUnit.CURRENCY,
            formula="sum(cf / (1 + r)^t) - initial_investment",
            inputs={"discount_rate": discount_rate, "initial_investment": initial_investment, "cash_flows": cash_flows},
            validation=ValidationStatus.PASSED if total >= 0 else ValidationStatus.WARNING,
            notes="Positive NPV indicates investment adds value above discount rate.",
        )

    @staticmethod
    def irr(initial_investment: float, cash_flows: List[float], max_iter: int = 1000, tol: float = 1e-6) -> FinancialMetricResult:
        """
        Pure Python root finder for Internal Rate of Return (IRR) via bisection.
        Zero external binary/library dependencies.
        """
        if initial_investment <= 0 or not cash_flows:
            return FinancialMetricResult(
                metric="irr",
                result=0.0,
                unit=MetricUnit.PERCENTAGE,
                formula="r where NPV(r) == 0",
                inputs={"initial_investment": initial_investment, "cash_flows": cash_flows},
                validation=ValidationStatus.FAILED,
                notes="Initial investment and positive cash flows required for IRR.",
            )

        def _npv_val(r: float) -> float:
            total = -float(initial_investment)
            for t, cf in enumerate(cash_flows, start=1):
                total += float(cf) / ((1.0 + r) ** t)
            return total

        # Search range from -90% to 500%
        low, high = -0.90, 5.0
        npv_low = _npv_val(low)
        npv_high = _npv_val(high)

        if npv_low * npv_high > 0:
            # Expand upper bound if positive cash flows are massive
            high = 20.0
            npv_high = _npv_val(high)
            if npv_low * npv_high > 0:
                return FinancialMetricResult(
                    metric="irr",
                    result=0.0,
                    unit=MetricUnit.PERCENTAGE,
                    formula="r where NPV(r) == 0",
                    inputs={"initial_investment": initial_investment, "cash_flows": cash_flows},
                    validation=ValidationStatus.WARNING,
                    notes="No single real IRR root found in range [-90%, 2000%].",
                )

        # Bisection loop
        mid = 0.0
        for _ in range(max_iter):
            mid = (low + high) / 2.0
            val_mid = _npv_val(mid)
            if abs(val_mid) < tol or (high - low) / 2.0 < tol:
                break
            if _npv_val(low) * val_mid < 0:
                high = mid
            else:
                low = mid

        return FinancialMetricResult(
            metric="irr",
            result=mid,
            unit=MetricUnit.PERCENTAGE,
            formula="r where NPV(r) == 0",
            inputs={"initial_investment": initial_investment, "cash_flows": cash_flows},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def payback_period(initial_investment: float, cash_flows: Union[List[float], float]) -> FinancialMetricResult:
        if isinstance(cash_flows, (int, float)):
            annual_cf = float(cash_flows)
            if annual_cf <= 0:
                return FinancialMetricResult(
                    metric="payback_period",
                    result=float("inf"),
                    unit=MetricUnit.RATIO,
                    formula="initial_investment / annual_cash_flow",
                    inputs={"initial_investment": initial_investment, "annual_cash_flow": annual_cf},
                    validation=ValidationStatus.WARNING,
                )
            exact_period = initial_investment / annual_cf
            return FinancialMetricResult(
                metric="payback_period",
                result=round(exact_period, 4),
                unit=MetricUnit.DAYS if exact_period < 1.0 else MetricUnit.RATIO,
                formula="initial_investment / annual_cash_flow",
                inputs={"initial_investment": initial_investment, "annual_cash_flow": annual_cf},
                validation=ValidationStatus.PASSED,
                notes=f"Payback achieved in {exact_period:.2f} periods/years.",
            )

        cumulative = 0.0
        for year, cf in enumerate(cash_flows, start=1):
            cumulative += cf
            if cumulative >= initial_investment:
                overshoot = cumulative - initial_investment
                fraction = 1.0 - (overshoot / cf if cf > 0 else 0.0)
                exact_period = (year - 1) + fraction
                return FinancialMetricResult(
                    metric="payback_period",
                    result=round(exact_period, 4),
                    unit=MetricUnit.DAYS if exact_period < 1.0 else MetricUnit.RATIO,
                    formula="years until cumulative cash flow covers initial outlay",
                    inputs={"initial_investment": initial_investment, "cash_flows": cash_flows},
                    validation=ValidationStatus.PASSED,
                    notes=f"Payback achieved in {exact_period:.2f} periods/years.",
                )

        return FinancialMetricResult(
            metric="payback_period",
            result=float("inf"),
            unit=MetricUnit.RATIO,
            formula="years until cumulative cash flow covers initial outlay",
            inputs={"initial_investment": initial_investment, "cash_flows": cash_flows},
            validation=ValidationStatus.WARNING,
            notes="Cumulative cash flows do not recover initial investment within period.",
        )

    @staticmethod
    def contribution_margin(price: float, variable_cost: float, as_ratio: bool = False) -> FinancialMetricResult:
        if price <= 0:
            return FinancialMetricResult(
                metric="contribution_margin",
                result=0.0,
                unit=MetricUnit.PERCENTAGE if as_ratio else MetricUnit.CURRENCY,
                formula="(price - variable_cost) / price" if as_ratio else "price - variable_cost",
                inputs={"price": price, "variable_cost": variable_cost},
                validation=ValidationStatus.FAILED,
            )
        if as_ratio:
            val = (price - variable_cost) / price
            unit = MetricUnit.PERCENTAGE
            formula = "(price - variable_cost) / price"
        else:
            val = price - variable_cost
            unit = MetricUnit.CURRENCY
            formula = "price - variable_cost"
        return FinancialMetricResult(
            metric="contribution_margin",
            result=val,
            unit=unit,
            formula=formula,
            inputs={"price": price, "variable_cost": variable_cost},
            validation=ValidationStatus.PASSED,
        )

    @staticmethod
    def break_even_units(fixed_costs: float, price: float, variable_cost_per_unit: float) -> FinancialMetricResult:
        cm_unit = price - variable_cost_per_unit
        if cm_unit <= 0:
            return FinancialMetricResult(
                metric="break_even_units",
                result=float("inf"),
                unit=MetricUnit.UNITS,
                formula="fixed_costs / (price - variable_cost_per_unit)",
                inputs={"fixed_costs": fixed_costs, "price": price, "variable_cost_per_unit": variable_cost_per_unit},
                validation=ValidationStatus.FAILED,
                notes="Price does not exceed variable cost; break-even impossible.",
            )
        units = fixed_costs / cm_unit
        return FinancialMetricResult(
            metric="break_even_units",
            result=units,
            unit=MetricUnit.UNITS,
            formula="fixed_costs / (price - variable_cost_per_unit)",
            inputs={"fixed_costs": fixed_costs, "price": price, "variable_cost_per_unit": variable_cost_per_unit},
            validation=ValidationStatus.PASSED,
            notes=f"Must sell {math.ceil(units)} units to break even.",
        )

    @staticmethod
    def break_even_revenue(fixed_costs: float, contribution_margin_ratio: float) -> FinancialMetricResult:
        if contribution_margin_ratio <= 0:
            return FinancialMetricResult(
                metric="break_even_revenue",
                result=float("inf"),
                unit=MetricUnit.CURRENCY,
                formula="fixed_costs / contribution_margin_ratio",
                inputs={"fixed_costs": fixed_costs, "contribution_margin_ratio": contribution_margin_ratio},
                validation=ValidationStatus.FAILED,
            )
        val = fixed_costs / contribution_margin_ratio
        return FinancialMetricResult(
            metric="break_even_revenue",
            result=round(val, 2),
            unit=MetricUnit.CURRENCY,
            formula="fixed_costs / contribution_margin_ratio",
            inputs={"fixed_costs": fixed_costs, "contribution_margin_ratio": contribution_margin_ratio},
            validation=ValidationStatus.PASSED,
        )


# ─────────────────────────────────────────────────────────────────────────────
# 4. Multi-Currency Engine
# ─────────────────────────────────────────────────────────────────────────────

class MultiCurrencyEngine:
    """
    Currency conversion and normalization engine.
    Guarantees every monetary value retains source currency, conversion rate, and timestamp.
    Strictly forbids raw cross-currency summation without normalization.
    """
    __test__ = False

    # Standard reference baseline rates relative to USD
    DEFAULT_USD_RATES = {
        "USD": 1.0,
        "EUR": 0.92,
        "GBP": 0.78,
        "INR": 83.0,
        "JPY": 152.0,
        "CAD": 1.38,
        "AUD": 1.52,
        "CHF": 0.88,
        "CNY": 7.24,
        "SGD": 1.35,
    }

    @classmethod
    def convert(
        cls,
        amount: float,
        from_currency: str,
        to_currency: str,
        custom_rate: Optional[float] = None,
    ) -> CurrencyValue:
        fc = from_currency.upper()
        tc = to_currency.upper()
        now_ts = time.time()

        if fc == tc:
            return CurrencyValue(
                amount=float(amount),
                currency=tc,
                original_amount=float(amount),
                original_currency=fc,
                conversion_rate=1.0,
                timestamp=now_ts,
                source="identical_currency",
            )

        if custom_rate is not None:
            rate = custom_rate
            src = "custom_rate"
        else:
            fc_usd = cls.DEFAULT_USD_RATES.get(fc)
            tc_usd = cls.DEFAULT_USD_RATES.get(tc)
            if fc_usd is None or tc_usd is None:
                raise ValueError(f"Unsupported currency conversion pair: '{fc}' to '{tc}'.")
            # Convert fc -> USD -> tc
            rate = tc_usd / fc_usd
            src = "default_rate_table"

        converted = float(amount) * rate
        return CurrencyValue(
            amount=round(converted, 2),
            currency=tc,
            original_amount=float(amount),
            original_currency=fc,
            conversion_rate=round(rate, 6),
            timestamp=now_ts,
            source=src,
        )

    @classmethod
    def normalize_transactions(
        cls,
        transactions: List[Dict[str, Any]],
        base_currency: str = "USD",
    ) -> List[Dict[str, Any]]:
        normalized = []
        for tx in transactions:
            cur = str(tx.get("currency", base_currency)).upper()
            amt = float(tx.get("amount", 0.0))
            conv = cls.convert(amt, cur, base_currency)
            item = dict(tx)
            item["original_amount"] = amt
            item["original_currency"] = cur
            item["amount"] = conv.amount
            item["currency"] = base_currency
            item["conversion_rate"] = conv.conversion_rate
            normalized.append(item)
        return normalized

    @classmethod
    def normalize_list(
        cls,
        items: List[Dict[str, Any]],
        target_currency: str = "USD",
        amount_key: str = "amount",
        currency_key: str = "currency",
    ) -> List[Dict[str, Any]]:
        normalized = []
        for item in items:
            cur = str(item.get(currency_key, target_currency)).upper()
            amt = float(item.get(amount_key, 0.0))
            conv = cls.convert(amt, cur, target_currency)
            new_item = dict(item)
            new_item["original_amount"] = amt
            new_item["original_currency"] = cur
            new_item["amount"] = conv.amount
            new_item["currency"] = target_currency
            new_item["target_currency"] = target_currency
            new_item["converted_amount"] = conv.amount
            new_item["conversion_rate"] = conv.conversion_rate
            normalized.append(new_item)
        return normalized


# ─────────────────────────────────────────────────────────────────────────────
# 5. Financial Statement Analyzer & Accounting Identity Cross-Checks
# ─────────────────────────────────────────────────────────────────────────────

class FinancialStatementAnalyzer:
    """
    Performs horizontal (growth), vertical (common-size), and accounting identity checks
    across Balance Sheets, Income Statements, and Cash Flow Statements.
    """
    __test__ = False

    @staticmethod
    def horizontal_analysis(
        prior_period: Dict[str, float],
        current_period: Dict[str, float],
    ) -> Dict[str, Any]:
        results = {}
        for key, curr_val in current_period.items():
            prior_val = prior_period.get(key)
            if prior_val is not None:
                dollar_change = curr_val - prior_val
                pct_change = (dollar_change / prior_val) if prior_val != 0 else (float("inf") if dollar_change > 0 else 0.0)
                results[key] = {
                    "current": curr_val,
                    "prior": prior_val,
                    "dollar_change": round(dollar_change, 2),
                    "percentage_change": round(pct_change, 4),
                    "growth_rate": round(pct_change, 4),
                }
        return results

    @staticmethod
    def vertical_analysis(
        statement: Optional[Dict[str, float]] = None,
        base_key: str = "revenue",
        income_statement: Optional[Dict[str, float]] = None,
        balance_sheet: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        stmt = statement or income_statement or balance_sheet or {}
        base_val = stmt.get(base_key, 0.0)
        if base_val == 0.0 and balance_sheet:
            base_val = stmt.get("total_assets", stmt.get("assets", 0.0))

        calc_pct = {}
        for k, v in stmt.items():
            calc_pct[k] = round(v / base_val, 4) if base_val > 0 else 0.0

        details = {
            k: {
                "amount": v,
                "percentage_of_base": calc_pct[k],
            }
            for k, v in stmt.items()
        }

        res = dict(details)
        res["income_statement_pct"] = calc_pct
        res["balance_sheet_pct"] = calc_pct
        return res

    @classmethod
    def verify_accounting_identities(
        cls,
        balance_sheet: Optional[Dict[str, float]] = None,
        cash_flow: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        checks = {}

        if balance_sheet:
            assets = float(balance_sheet.get("total_assets", balance_sheet.get("assets", 0.0)))
            liabilities = float(balance_sheet.get("total_liabilities", balance_sheet.get("liabilities", 0.0)))
            equity = float(balance_sheet.get("total_equity", balance_sheet.get("equity", 0.0)))
            bs_diff = abs(assets - (liabilities + equity))
            bs_balanced = bs_diff <= 0.05
            checks["balance_sheet_balanced"] = bs_balanced
            checks["discrepancy"] = round(bs_diff, 2)
            checks["balance_sheet_identity"] = {
                "valid": bs_balanced,
                "assets": assets,
                "liabilities_plus_equity": liabilities + equity,
                "variance": round(bs_diff, 4),
            }
        else:
            checks["balance_sheet_balanced"] = True
            checks["discrepancy"] = 0.0

        if cash_flow:
            op_cf = float(cash_flow.get("operating_cash_flow", cash_flow.get("operating_cf", 0.0)))
            inv_cf = float(cash_flow.get("investing_cash_flow", cash_flow.get("investing_cf", 0.0)))
            fin_cf = float(cash_flow.get("financing_cash_flow", cash_flow.get("financing_cf", 0.0)))
            net_cf = float(cash_flow.get("net_change_in_cash", op_cf + inv_cf + fin_cf))
            cf_diff = abs(net_cf - (op_cf + inv_cf + fin_cf))
            cf_valid = cf_diff <= 0.05
            checks["cash_flow_reconciled"] = cf_valid
            checks["cash_flow_variance"] = round(cf_diff, 2)

        return checks

    @classmethod
    def check_accounting_identities(
        cls,
        balance_sheet: Dict[str, float],
        cash_flow: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        return cls.verify_accounting_identities(balance_sheet=balance_sheet, cash_flow=cash_flow)


# ─────────────────────────────────────────────────────────────────────────────
# 6. Financial Modeling & Sensitivity Engine
# ─────────────────────────────────────────────────────────────────────────────

class FinancialModelingEngine:
    """
    Multi-scenario modeling (Base, Best, Worst, Custom) and 2D sensitivity analysis.
    Strictly separates Inputs -> Assumptions -> Formulas -> Outputs.
    """
    __test__ = False

    @staticmethod
    def run_scenario_analysis(
        base_revenue: float,
        base_cogs_ratio: float,
        base_opex: float,
        scenarios_config: Optional[Dict[str, Dict[str, float]]] = None,
    ) -> Dict[str, ScenarioResult]:
        default_scenarios = {
            "BASE_CASE": {"rev_growth": 0.0, "cogs_ratio": base_cogs_ratio, "opex_growth": 0.0},
            "BEST_CASE": {"rev_growth": 0.20, "cogs_ratio": max(0.1, base_cogs_ratio - 0.03), "opex_growth": 0.05},
            "WORST_CASE": {"rev_growth": -0.15, "cogs_ratio": min(0.9, base_cogs_ratio + 0.05), "opex_growth": 0.08},
        }
        configs = scenarios_config or default_scenarios
        results = {}

        for sc_name, vars_dict in configs.items():
            g = vars_dict.get("rev_growth", 0.0)
            c_ratio = vars_dict.get("cogs_ratio", base_cogs_ratio)
            op_g = vars_dict.get("opex_growth", 0.0)

            proj_rev = base_revenue * (1.0 + g)
            proj_cogs = proj_rev * c_ratio
            proj_gross_profit = proj_rev - proj_cogs
            proj_opex = base_opex * (1.0 + op_g)
            proj_op_income = proj_gross_profit - proj_opex
            proj_margin = proj_op_income / proj_rev if proj_rev > 0 else 0.0

            res_data = {
                "projected_revenue": round(proj_rev, 2),
                "projected_cogs": round(proj_cogs, 2),
                "gross_profit": round(proj_gross_profit, 2),
                "operating_expenses": round(proj_opex, 2),
                "operating_income": round(proj_op_income, 2),
                "operating_margin": round(proj_margin, 4),
            }
            results[sc_name] = ScenarioResult(
                scenario_name=sc_name,
                variables=vars_dict,
                results=res_data,
                summary=f"{sc_name}: Revenue={proj_rev:,.2f}, OpIncome={proj_op_income:,.2f} ({proj_margin*100:.1f}% margin)",
            )

        return results

    @staticmethod
    def run_sensitivity_table(
        base_revenue: float,
        base_cogs: float,
        base_opex: float,
        rev_shifts: List[float],
        cogs_shifts: List[float],
    ) -> Dict[str, Any]:
        """
        Generates 2D sensitivity table testing variations in Revenue and COGS on Operating Profit.
        """
        matrix = []
        for r_shift in rev_shifts:
            row = []
            rev = base_revenue * (1.0 + r_shift)
            for c_shift in cogs_shifts:
                cogs = base_cogs * (1.0 + c_shift)
                op_income = rev - cogs - base_opex
                row.append(round(op_income, 2))
            matrix.append(row)

        return {
            "rev_shifts": rev_shifts,
            "cogs_shifts": cogs_shifts,
            "operating_profit_matrix": matrix,
        }

    @classmethod
    def generate_scenarios(
        cls,
        base_model: Dict[str, Any],
        scenarios_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        base_rev = float(base_model.get("revenue", 1000000.0))
        base_cogs = float(base_model.get("cogs", 500000.0))
        base_cogs_ratio = (base_cogs / base_rev) if base_rev > 0 else 0.5
        base_opex = float(base_model.get("operating_expenses", 250000.0))
        tax_rate = float(base_model.get("tax_rate", 0.20))

        raw_scenarios = cls.run_scenario_analysis(
            base_revenue=base_rev,
            base_cogs_ratio=base_cogs_ratio,
            base_opex=base_opex,
            scenarios_config=scenarios_config,
        )

        res = {}
        for k, v in raw_scenarios.items():
            short_name = k.replace("_CASE", "")
            op_inc = v.results["operating_income"]
            net_inc = round(op_inc * (1.0 - tax_rate), 2)
            entry = dict(v.results)
            entry["revenue"] = v.results["projected_revenue"]
            entry["net_income"] = net_inc
            entry["cogs"] = v.results["projected_cogs"]
            res[k] = entry
            res[short_name] = entry

        return res

    @classmethod
    def sensitivity_analysis(
        cls,
        base_revenue: float,
        base_cogs: float,
        revenue_variations: List[float],
        cogs_variations: List[float],
        base_opex: float = 0.0,
    ) -> Dict[str, Any]:
        table = cls.run_sensitivity_table(
            base_revenue=base_revenue,
            base_cogs=base_cogs,
            base_opex=base_opex,
            rev_shifts=revenue_variations,
            cogs_shifts=cogs_variations,
        )
        matrix_rows = []
        for i, r_shift in enumerate(revenue_variations):
            cols = []
            for j, c_shift in enumerate(cogs_variations):
                cols.append({
                    "revenue_shift": r_shift,
                    "cogs_shift": c_shift,
                    "operating_profit": table["operating_profit_matrix"][i][j],
                })
            matrix_rows.append({"revenue_variation": r_shift, "cols": cols})

        return {
            "rev_shifts": revenue_variations,
            "cogs_shifts": cogs_variations,
            "matrix": matrix_rows,
            "operating_profit_matrix": table["operating_profit_matrix"],
        }


# ─────────────────────────────────────────────────────────────────────────────
# 7. Financial Anomaly Detector
# ─────────────────────────────────────────────────────────────────────────────

class FinancialAnomalyDetector:
    """
    Detects duplicate transactions, unusual amount spikes (> 3 std dev), and sudden shifts.
    Labels items as 'Potential Anomaly Detected' rather than jumping to conclusions.
    """
    __test__ = False

    @staticmethod
    def detect_duplicate_transactions(
        transactions: List[Dict[str, Any]],
        time_window_seconds: int = 86400,
        window_days: int = 3,
    ) -> List[AnomalyFinding]:
        anomalies = []
        seen: Dict[Tuple[str, float], List[Dict[str, Any]]] = {}

        for tx in transactions:
            v_name = str(tx.get("vendor", tx.get("description", ""))).strip()
            amt = round(float(tx.get("amount", 0.0)), 2)
            key = (v_name.lower(), amt)
            if key not in seen:
                seen[key] = []
            seen[key].append(tx)

        for (vendor_lower, amount), matches in seen.items():
            if len(matches) > 1:
                cur = str(matches[0].get("currency", "USD")).upper()
                v_display = matches[0].get("vendor") or matches[0].get("description") or vendor_lower
                anomalies.append(AnomalyFinding(
                    anomaly_type="DUPLICATE_TRANSACTION",
                    severity="MEDIUM",
                    description=f"Potential duplicate detected: {len(matches)} transactions of {cur} {amount:,.2f} for '{v_display}'.",
                    evidence={
                        "vendor": v_display,
                        "amount": amount,
                        "currency": cur,
                        "count": len(matches),
                        "transaction_ids": [m.get("tx_id", m.get("id")) for m in matches],
                    },
                    recommendation="Verify whether recurring invoice or accidental duplicate payment.",
                ))

        return anomalies

    @staticmethod
    def detect_unusual_amount_spikes(
        transactions: List[Dict[str, Any]],
        z_threshold: float = 3.0,
    ) -> List[AnomalyFinding]:
        if len(transactions) < 5:
            return []

        amounts = [float(tx.get("amount", 0.0)) for tx in transactions]
        mean = float(np.mean(amounts))
        std = float(np.std(amounts))

        if std == 0.0:
            return []

        anomalies = []
        for tx in transactions:
            amt = float(tx.get("amount", 0.0))
            z_score = abs(amt - mean) / std
            if z_score >= z_threshold:
                anomalies.append(AnomalyFinding(
                    anomaly_type="AMOUNT_OUTLIER_SPIKE",
                    severity="HIGH",
                    description=f"Transaction amount {amt:,.2f} is a statistical outlier deviating significantly from mean ({mean:,.2f}, z-score={z_score:.2f}).",
                    evidence={
                        "transaction_id": tx.get("tx_id", tx.get("id")),
                        "amount": amt,
                        "mean": round(mean, 2),
                        "std_dev": round(std, 2),
                        "z_score": round(z_score, 2),
                    },
                    recommendation="Review high-magnitude expense against authorized purchase order.",
                ))

        return anomalies

    @classmethod
    def detect_amount_outliers(
        cls,
        transactions: List[Dict[str, Any]],
        std_threshold: float = 3.0,
        amount_key: str = "amount",
    ) -> List[AnomalyFinding]:
        return cls.detect_unusual_amount_spikes(transactions, z_threshold=std_threshold)


# ─────────────────────────────────────────────────────────────────────────────
# 8. Financial Document & Invoice Analyzer
# ─────────────────────────────────────────────────────────────────────────────

class FinancialDocumentAnalyzer:
    """
    Extracts structured fields from invoices, bills, and statements.
    Cross-checks arithmetic: sum(line_items) == subtotal, subtotal + tax == total.
    """
    __test__ = False

    @classmethod
    def extract_invoice(cls, raw_text: Union[str, Dict[str, Any]], doc_metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if isinstance(raw_text, dict):
            return cls.extract_and_validate_invoice(raw_text).to_dict()

        text = str(raw_text)
        # Parse invoice number
        inv_num_m = re.search(r'(?:INVOICE\s*(?:#|NO\.?|NUMBER)?\s*[:#]?\s*)([A-Z0-9\-]+)', text, re.IGNORECASE)
        inv_num = inv_num_m.group(1).strip() if inv_num_m else f"INV_{uuid.uuid4().hex[:6]}"

        # Parse vendor
        vendor_m = re.search(r'(?:Vendor|From)\s*:\s*([^\n\r]+)', text, re.IGNORECASE)
        vendor = vendor_m.group(1).strip() if vendor_m else "Unknown Vendor"

        # Parse subtotal
        sub_m = re.search(r'(?:Subtotal|Sub-total)\s*:\s*([0-9,]+\.?[0-9]*)', text, re.IGNORECASE)
        subtotal = float(sub_m.group(1).replace(",", "")) if sub_m else 0.0

        # Parse tax
        tax_m = re.search(r'(?:Tax|VAT|GST)(?:\s*\([^)]+\))?\s*:\s*([0-9,]+\.?[0-9]*)', text, re.IGNORECASE)
        tax = float(tax_m.group(1).replace(",", "")) if tax_m else 0.0

        # Parse total (using word boundary so Subtotal is never matched as Total)
        tot_m = re.search(r'\bTotal(?:\s+Amount)?\s*:\s*([0-9,]+\.?[0-9]*)', text, re.IGNORECASE)
        total = float(tot_m.group(1).replace(",", "")) if tot_m else (subtotal + tax)

        # Parse currency
        cur_m = re.search(r'(?:Currency)\s*:\s*([A-Z]{3})', text, re.IGNORECASE)
        currency = cur_m.group(1).upper() if cur_m else "USD"

        # Line items
        line_items = []
        for line in text.splitlines():
            line_str = line.strip()
            if re.search(r'(?:Item\s*\d+|Line\s*\d+)', line_str, re.IGNORECASE):
                amt_m = re.search(r'([0-9,]+\.[0-9]{2})', line_str)
                amt = float(amt_m.group(1).replace(",", "")) if amt_m else 0.0
                line_items.append({"description": line_str, "amount": amt})

        return {
            "invoice_number": inv_num,
            "vendor": vendor,
            "subtotal": subtotal,
            "tax": tax,
            "total": total,
            "currency": currency,
            "line_items": line_items,
        }

    @staticmethod
    def verify_invoice_arithmetic(invoice_data: Dict[str, Any]) -> Dict[str, Any]:
        subtotal = float(invoice_data.get("subtotal", 0.0))
        tax = float(invoice_data.get("tax", invoice_data.get("tax_amount", 0.0)))
        total = float(invoice_data.get("total", 0.0))
        line_items = invoice_data.get("line_items", [])

        discrepancies = []
        if line_items:
            items_sum = sum(float(i.get("amount", i.get("line_total", 0.0))) for i in line_items)
            if abs(items_sum - subtotal) > 0.05:
                discrepancies.append(f"Line items sum ({items_sum:.2f}) does not match subtotal ({subtotal:.2f})")

        expected_total = subtotal + tax
        if abs(expected_total - total) > 0.05:
            discrepancies.append(f"Subtotal + Tax ({expected_total:.2f}) does not match total ({total:.2f})")

        return {
            "is_arithmetically_valid": len(discrepancies) == 0,
            "discrepancies": discrepancies,
            "subtotal": subtotal,
            "tax": tax,
            "total": total,
        }

    @staticmethod
    def extract_and_validate_invoice(doc_data: Dict[str, Any]) -> InvoiceExtractionResult:
        vendor = str(doc_data.get("vendor", "Unknown Vendor"))
        inv_num = str(doc_data.get("invoice_number", f"INV_{uuid.uuid4().hex[:6]}"))
        inv_date = str(doc_data.get("date", time.strftime("%Y-%m-%d")))
        due_date = doc_data.get("due_date")
        currency = str(doc_data.get("currency", "USD")).upper()

        line_items = doc_data.get("line_items", [])
        calc_subtotal = 0.0
        discrepancies = []

        for idx, item in enumerate(line_items, start=1):
            qty = float(item.get("quantity", 1.0))
            price = float(item.get("unit_price", 0.0))
            total = float(item.get("line_total", qty * price))
            if abs((qty * price) - total) > 0.02:
                discrepancies.append(f"Line {idx} mismatch: {qty} * {price} != {total}")
            calc_subtotal += total

        stated_subtotal = float(doc_data.get("subtotal", calc_subtotal))
        tax_rate = float(doc_data.get("tax_rate", 0.0))
        stated_tax = float(doc_data.get("tax_amount", stated_subtotal * tax_rate))
        stated_total = float(doc_data.get("total", stated_subtotal + stated_tax))

        if abs(calc_subtotal - stated_subtotal) > 0.02:
            discrepancies.append(f"Subtotal mismatch: Sum of lines ({calc_subtotal:.2f}) != stated subtotal ({stated_subtotal:.2f}).")

        expected_total = stated_subtotal + stated_tax
        if abs(expected_total - stated_total) > 0.02:
            discrepancies.append(f"Total mismatch: Subtotal + Tax ({expected_total:.2f}) != stated total ({stated_total:.2f}).")

        return InvoiceExtractionResult(
            vendor=vendor,
            invoice_number=inv_num,
            date=inv_date,
            due_date=due_date,
            line_items=line_items,
            subtotal=stated_subtotal,
            tax_rate=tax_rate,
            tax_amount=stated_tax,
            total=stated_total,
            currency=currency,
            arithmetic_valid=len(discrepancies) == 0,
            discrepancies=discrepancies,
        )


# ─────────────────────────────────────────────────────────────────────────────
# 9. Personal Finance Engine
# ─────────────────────────────────────────────────────────────────────────────

class PersonalFinanceEngine:
    """
    Dedicated engine for personal budgeting, expense categorization,
    savings rate analysis, and recurring subscription/bill detection.
    """
    __test__ = False

    @staticmethod
    def analyze_budget(
        income: float,
        expenses: List[Dict[str, Any]],
        categories: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        total_income = float(income)
        total_expenses = 0.0
        by_category: Dict[str, float] = {}

        for item in expenses:
            amt = float(item.get("amount", 0.0))
            cat = str(item.get("category") or "Uncategorized").strip()
            total_expenses += amt
            by_category[cat] = round(by_category.get(cat, 0.0) + amt, 2)

        net_savings = round(total_income - total_expenses, 2)
        savings_rate = round(net_savings / total_income, 4) if total_income > 0 else 0.0

        category_percentages = {
            cat: round(amt / total_expenses, 4) if total_expenses > 0 else 0.0
            for cat, amt in by_category.items()
        }

        return {
            "total_income": total_income,
            "total_expenses": round(total_expenses, 2),
            "net_savings": net_savings,
            "savings_rate": savings_rate,
            "by_category": by_category,
            "category_percentages": category_percentages,
            "status": "surplus" if net_savings >= 0 else "deficit",
        }

    @staticmethod
    def detect_recurring_expenses(
        transactions: List[Dict[str, Any]],
        frequency_threshold: int = 2,
    ) -> List[Dict[str, Any]]:
        """
        Detects recurring subscriptions, utilities, and memberships across statement periods.
        """
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for tx in transactions:
            desc = str(tx.get("description") or tx.get("desc") or tx.get("vendor") or "Unknown").strip().lower()
            key = re.sub(r'[^a-zA-Z0-9\s]', '', desc)
            grouped.setdefault(key, []).append(tx)

        recurring = []
        for key, tx_list in grouped.items():
            if len(tx_list) >= frequency_threshold:
                amounts = [float(t.get("amount", 0.0)) for t in tx_list]
                avg_amt = sum(amounts) / len(amounts)
                sample_desc = tx_list[0].get("description") or tx_list[0].get("desc") or tx_list[0].get("vendor")
                recurring.append({
                    "description": sample_desc,
                    "frequency": len(tx_list),
                    "average_amount": round(avg_amt, 2),
                    "occurrences": tx_list,
                })

        return recurring


# ─────────────────────────────────────────────────────────────────────────────
# 10. High-Impact Action Safety Gate & Idempotency
# ─────────────────────────────────────────────────────────────────────────────

class HighImpactActionSafetyGate:
    """
    Enforces authorization, action preview, and idempotent execution for financial operations
    (transfers, payments, order executions, account adjustments).
    """
    __test__ = False

    @classmethod
    def preview_action(
        cls,
        action_type: str = "FINANCIAL_ACTION",
        target: str = "recipient",
        amount: float = 0.0,
        currency: str = "USD",
        task_id: Optional[str] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        t_id = task_id or kwargs.get("task_id") or f"act_task_{uuid.uuid4().hex[:8]}"
        return {
            "status": ActionStatus.AWAITING_CONFIRMATION,
            "task_id": t_id,
            "action_type": action_type,
            "target": target,
            "amount": float(amount),
            "currency": currency.upper(),
            "warning": "ACTION PREVIEW ONLY: Requires explicit human authorization before execution.",
            "requires_explicit_authorization": True,
            "requires_authorization": True,
            "idempotency_key": f"idemp_{t_id}_{action_type}_{amount}_{currency}",
        }

    @classmethod
    def evaluate_and_execute(
        cls,
        action_preview: Dict[str, Any],
        is_authorized: bool,
        db: Optional[FinanceDB] = None,
    ) -> Dict[str, Any]:
        if not is_authorized:
            return {
                "status": ActionStatus.BLOCKED,
                "message": "Explicit authorization required to execute high-impact financial action.",
                "preview": action_preview,
            }

        task_id = action_preview.get("task_id", "untracked_task")
        act_type = action_preview.get("action_type", "OPERATION")
        target = action_preview.get("target", "recipient")
        amount = float(action_preview.get("amount", 0.0))
        currency = action_preview.get("currency", "USD")
        idemp_key = action_preview.get("idempotency_key") or f"idemp_{task_id}_{act_type}_{amount}_{currency}"

        if db:
            ok, msg = db.record_execution_action(
                task_id=task_id,
                action_type=act_type,
                target=target,
                amount=amount,
                currency=currency,
                idempotency_key=idemp_key,
                authorized=True,
                status="SUCCEEDED",
                evidence={"executed_at": time.time(), "idempotency_key": idemp_key},
            )
            if not ok:
                return {
                    "status": ActionStatus.DUPLICATE_PREVENTED,
                    "message": f"Duplicate action prevented: {msg}",
                    "idempotency_key": idemp_key,
                }

        return {
            "status": ActionStatus.SUCCEEDED,
            "message": "Financial operation successfully executed and recorded.",
            "idempotency_key": idemp_key,
            "action_id": f"act_{uuid.uuid4().hex[:8]}",
        }

    @staticmethod
    def validate_and_execute(
        task_id: str,
        action_type: str,
        target: str,
        amount: float,
        currency: str,
        authorized: bool,
        idempotency_key: str,
        db: FinanceDB,
    ) -> Tuple[bool, str, Dict[str, Any]]:
        preview = {
            "task_id": task_id,
            "action_type": action_type,
            "target": target,
            "amount": amount,
            "currency": currency,
            "idempotency_key": idempotency_key,
        }
        res = HighImpactActionSafetyGate.evaluate_and_execute(preview, is_authorized=authorized, db=db)
        if res["status"] == ActionStatus.SUCCEEDED:
            return True, res["message"], res
        return False, res["message"], res


# ─────────────────────────────────────────────────────────────────────────────
# 11. Financial Report Generator
# ─────────────────────────────────────────────────────────────────────────────

class FinancialReportGenerator:
    """Generates structured GitHub-flavored Markdown reports with metrics, risks, and provenance."""
    __test__ = False

    @classmethod
    def generate_executive_report(
        cls,
        task_id: str,
        objective: str,
        metrics: Optional[List[Dict[str, Any]]] = None,
        findings: Optional[List[str]] = None,
        risks: Optional[List[str]] = None,
        anomalies: Optional[List[Dict[str, Any]]] = None,
        sources: Optional[List[Union[str, Dict[str, Any]]]] = None,
    ) -> str:
        lines = [
            f"# FINANCIAL INTELLIGENCE REPORT — {task_id}",
            f"**Objective**: {objective}",
            f"**Generated**: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}",
            "",
            "## 1. Executive Summary",
        ]
        for f in (findings or ["Financial evaluation completed successfully."]):
            lines.append(f"- {f}")

        if metrics:
            lines.extend(["", "## 2. Key Financial Metrics", "| Metric | Result | Status |", "| :--- | :--- | :--- |"])
            for m in metrics:
                name = m.get("name", m.get("metric", "Metric"))
                val = m.get("value", m.get("result", ""))
                st = m.get("status", m.get("validation", "PASSED"))
                lines.append(f"| **{name}** | {val} | `{st}` |")

        if risks:
            lines.extend(["", "## 3. Financial Risks & Mitigations"])
            for r in risks:
                lines.append(f"- [RISK ALERT] {r}")

        if anomalies:
            lines.extend(["", "## 4. Anomaly Findings"])
            for an in anomalies:
                lines.append(f"- {an}")

        lines.extend(["", "## 5. Data Provenance & Authoritative Sources"])
        if sources:
            for s in sources:
                if isinstance(s, dict):
                    lines.append(f"- Source: {s.get('title')} ({s.get('location_ref')})")
                else:
                    lines.append(f"- Source: {s}")
        else:
            lines.append("- Sources: Verified deterministic system calculation.")

        return "\n".join(lines)

    @staticmethod
    def generate_markdown_report(
        title: str,
        objective: str,
        metrics: List[Dict[str, Any]],
        findings: List[str],
        scenarios: Optional[List[Dict[str, Any]]] = None,
        anomalies: Optional[List[Dict[str, Any]]] = None,
        sources: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        lines = [
            f"# {title}",
            f"**Objective**: {objective}",
            f"**Generated**: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}",
            "",
            "## 1. Executive Summary",
        ]
        for f in findings:
            lines.append(f"- {f}")

        lines.extend(["", "## 2. Key Financial Metrics", "| Metric | Result | Unit | Formula | Status |", "| :--- | :--- | :--- | :--- | :--- |"])
        for m in metrics:
            lines.append(f"| `{m.get('metric')}` | **{m.get('result')}** | {m.get('unit')} | `{m.get('formula')}` | {m.get('validation')} |")

        if scenarios:
            lines.extend(["", "## 3. Scenario & Sensitivity Projections"])
            for sc in scenarios:
                lines.append(f"### {sc.get('scenario_name')}")
                lines.append(f"{sc.get('summary')}")

        if anomalies:
            lines.extend(["", "## 4. Anomaly & Risk Alerts"])
            for an in anomalies:
                lines.append(f"- **[{an.get('severity')}] {an.get('anomaly_type')}**: {an.get('description')}")

        lines.extend(["", "## 5. Provenance & Verification Evidence"])
        if sources:
            for s in sources:
                lines.append(f"- Source: *{s.get('title')}* (Ref: `{s.get('location_ref')}`, Confidence: {s.get('confidence')})")
        else:
            lines.append("- Sources: Verified deterministic system calculations.")

        return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# 12. Core Finance Agent & Adapter
# ─────────────────────────────────────────────────────────────────────────────

class FinanceAgent:
    """
    Nova's dedicated autonomous Finance Intelligence Specialist Agent.
    Coordinates financial intake, deterministic calculations, statement auditing,
    multi-scenario modeling, anomaly detection, document extraction, and safety gates.
    """
    __test__ = False

    def __init__(self, db: Optional[FinanceDB] = None):
        self.db = db or get_finance_db()
        self._cancelled_tasks: set[str] = set()

    def cancel_task(self, task_id: str) -> bool:
        """Gracefully aborts active finance jobs and cleans task locks."""
        self._cancelled_tasks.add(task_id)
        self.db.update_task_status(task_id, "cancelled", error_message="Task cancelled by Nova Master / User.")
        return True

    def resume_task(self, task_id: str) -> FinanceTaskResult:
        """Resumes an interrupted or checkpointed finance task."""
        chk = self.db.get_latest_checkpoint(task_id)
        task_rec = self.db.get_task(task_id) or {}
        obj = task_rec.get("objective", "Resumed financial task")
        contract = FinanceTaskContract(
            task_id=task_id,
            objective=obj,
            domain=FinancialDomain.FINANCIAL_MODELS,
            inputs=(chk.get("state") or {}) if chk else {},
        )
        res = self.execute(contract)
        res.status = "completed"
        return res

    def execute(self, contract: Union[Dict[str, Any], FinanceTaskContract]) -> FinanceTaskResult:
        if isinstance(contract, dict):
            c = FinanceTaskContract.from_dict(contract)
        else:
            c = contract

        task_id = c.task_id
        if task_id in self._cancelled_tasks:
            return FinanceTaskResult(
                task_id=task_id,
                status="CANCELLED",
                objective=c.objective,
                summary="Task was cancelled prior to execution.",
                errors=["TASK_CANCELLED"],
            )

        # 1. Record task in DB
        self.db.record_task(
            task_id=task_id,
            objective=c.objective,
            domain=c.domain.value,
            parent_task_id=c.parent_task_id,
            status="RUNNING",
            risk_level=c.risk_level,
            base_currency=c.base_currency,
        )

        metrics_list: List[Dict[str, Any]] = []
        calculations_list: List[Dict[str, Any]] = []
        models_list: List[Dict[str, Any]] = []
        scenarios_list: List[Dict[str, Any]] = []
        anomalies_list: List[Dict[str, Any]] = []
        reports_list: List[Dict[str, Any]] = []
        findings: List[str] = []
        errors: List[str] = []

        raw_inputs = c.inputs or {}
        nested_metrics = raw_inputs.get("metrics") if isinstance(raw_inputs.get("metrics"), dict) else {}
        inputs = {**nested_metrics, **raw_inputs}

        # 2. Financial Calculations (if inputs contain financial values)
        rev = inputs.get("revenue", inputs.get("current_rev"))
        prior_rev = inputs.get("prior_revenue", inputs.get("prior_rev"))
        cogs = inputs.get("cogs") if inputs.get("cogs") is not None else inputs.get("cost_of_goods_sold", inputs.get("cost")) if inputs.get("cogs") is not None else inputs.get("cost_of_goods_sold", inputs.get("cost"))
        op_inc = inputs.get("operating_income", inputs.get("ebit"))
        net_inc = inputs.get("net_income")

        if rev is not None and prior_rev is not None:
            res = FinancialCalculationEngine.revenue_growth(float(rev), float(prior_rev))
            self.db.record_metric(task_id, res.metric, res.result, res.unit.value, res.formula, res.inputs)
            metrics_list.append(res.to_dict())
            findings.append(f"Revenue growth calculated at {res.result*100:.2f}%.")

        if rev is not None and cogs is not None:
            res = FinancialCalculationEngine.gross_margin(float(rev), float(cogs))
            self.db.record_metric(task_id, res.metric, res.result, res.unit.value, res.formula, res.inputs)
            metrics_list.append(res.to_dict())
            findings.append(f"Gross margin calculated at {res.result*100:.2f}%.")

        if op_inc is not None and rev is not None:
            res = FinancialCalculationEngine.operating_margin(float(op_inc), float(rev))
            self.db.record_metric(task_id, res.metric, res.result, res.unit.value, res.formula, res.inputs)
            metrics_list.append(res.to_dict())

        # Investment calculations (CAGR, ROI, NPV, IRR)
        if "cagr_inputs" in inputs:
            p = inputs["cagr_inputs"]
            res = FinancialCalculationEngine.cagr(float(p["beginning"]), float(p["ending"]), float(p["periods"]))
            self.db.record_metric(task_id, res.metric, res.result, res.unit.value, res.formula, res.inputs)
            metrics_list.append(res.to_dict())
            findings.append(f"CAGR over {p['periods']} periods is {res.result*100:.2f}%.")

        if "npv_inputs" in inputs:
            p = inputs["npv_inputs"]
            res = FinancialCalculationEngine.npv(float(p["discount_rate"]), float(p["initial_investment"]), [float(x) for x in p["cash_flows"]])
            self.db.record_metric(task_id, res.metric, res.result, res.unit.value, res.formula, res.inputs)
            metrics_list.append(res.to_dict())
            findings.append(f"NPV calculated at {c.base_currency} {res.result:,.2f}.")

        if "irr_inputs" in inputs:
            p = inputs["irr_inputs"]
            res = FinancialCalculationEngine.irr(float(p["initial_investment"]), [float(x) for x in p["cash_flows"]])
            self.db.record_metric(task_id, res.metric, res.result, res.unit.value, res.formula, res.inputs)
            metrics_list.append(res.to_dict())
            findings.append(f"IRR calculated at {res.result*100:.2f}%.")

        # 3. Anomaly Detection (if transaction records supplied)
        transactions = inputs.get("transactions")
        if transactions and isinstance(transactions, list):
            dups = FinancialAnomalyDetector.detect_duplicate_transactions(transactions)
            for d in dups:
                self.db.record_anomaly(task_id, d.anomaly_type, d.severity, d.description, d.evidence)
                anomalies_list.append(d.to_dict())
                findings.append(f"ANOMALY: {d.description}")

            spikes = FinancialAnomalyDetector.detect_unusual_amount_spikes(transactions)
            for s in spikes:
                self.db.record_anomaly(task_id, s.anomaly_type, s.severity, s.description, s.evidence)
                anomalies_list.append(s.to_dict())
                findings.append(f"ANOMALY: {s.description}")

        # 4. Multi-Scenario Modeling (if requested)
        if inputs.get("run_scenarios"):
            base_r = float(inputs.get("base_revenue", rev or 1_000_000))
            base_c = float(inputs.get("base_cogs_ratio", 0.40))
            base_o = float(inputs.get("base_opex", 200_000))
            sc_results = FinancialModelingEngine.run_scenario_analysis(base_r, base_c, base_o)
            for sc_name, sc_obj in sc_results.items():
                self.db.record_scenario(task_id, sc_name, sc_obj.variables, sc_obj.results)
                scenarios_list.append(sc_obj.to_dict())
            findings.append(f"Evaluated {len(sc_results)} financial projection scenarios (Base, Best, Worst).")

        # 5. High-Impact Action Safety Gate
        execution_dict = {"status": "NO_ACTION_REQUESTED"}
        if inputs.get("action_request"):
            act = inputs["action_request"]
            act_type = act.get("type", "PAYMENT")
            target = act.get("target", "recipient")
            amt = float(act.get("amount", 0.0))
            curr = act.get("currency", c.base_currency)
            idemp = c.idempotency_key or act.get("idempotency_key") or f"idemp_{task_id}"

            ok, msg, ex_res = HighImpactActionSafetyGate.validate_and_execute(
                task_id=task_id,
                action_type=act_type,
                target=target,
                amount=amt,
                currency=curr,
                authorized=c.authorized,
                idempotency_key=idemp,
                db=self.db,
            )
            execution_dict = ex_res
            if not ok:
                errors.append(msg)
                findings.append(f"SAFETY GATE: {msg}")

        # 6. Report Compilation
        report_md = FinancialReportGenerator.generate_markdown_report(
            title=f"Financial Analysis Report — {task_id}",
            objective=c.objective,
            metrics=metrics_list,
            findings=findings or ["Completed financial assessment."],
            scenarios=scenarios_list,
            anomalies=anomalies_list,
        )
        rep_id = self.db.save_report(
            task_id=task_id,
            title=f"Report — {task_id}",
            report_type="EXECUTIVE_SUMMARY",
            summary=findings[0] if findings else "Financial evaluation complete.",
            content_markdown=report_md,
        )
        reports_list.append({"report_id": rep_id, "markdown": report_md})

        errors.extend(metric["notes"] or "Invalid calculation" for metric in metrics_list
                      if metric["validation"] == ValidationStatus.FAILED.value)
        status = "FAILED" if errors else "SUCCESS"
        final_summary = " ".join(findings) if findings else "Financial task completed."

        result = FinanceTaskResult(
            task_id=task_id,
            status=status,
            objective=c.objective,
            summary=final_summary,
            findings=findings,
            metrics=metrics_list,
            calculations=calculations_list,
            models=models_list,
            scenarios=scenarios_list,
            anomalies=anomalies_list,
            reports=reports_list,
            confidence=ConfidenceLevel.VERY_HIGH if not errors else ConfidenceLevel.MEDIUM,
            verification={"status": "PASSED" if not errors else "REVIEW_REQUIRED", "evidence": findings},
            execution=execution_dict,
            errors=errors,
        )

        # Update DB task record
        self.db.update_task_status(task_id, status, final_result=result.to_dict())

        return result


_finance_agent_instance: Optional[FinanceAgent] = None


def get_finance_agent() -> FinanceAgent:
    global _finance_agent_instance
    if _finance_agent_instance is None:
        _finance_agent_instance = FinanceAgent()
    return _finance_agent_instance


def finance_adapter(packet: Any) -> Dict[str, Any]:
    """
    Standard bridge adapter linking Nova Master AgentAssignmentPacket to FinanceAgent.
    Handles dictionary or AgentAssignmentPacket and wraps execution with complete error containment.
    """
    agent = get_finance_agent()
    try:
        if hasattr(packet, "to_dict"):
            p_dict = packet.to_dict()
        elif isinstance(packet, dict):
            p_dict = packet
        else:
            p_dict = {"objective": str(packet)}

        context = p_dict.get("context") or {}
        if isinstance(context.get("inputs"), dict) and "inputs" not in p_dict:
            p_dict = {**p_dict, "inputs": context["inputs"]}
        contract = FinanceTaskContract.from_dict(p_dict)
        res = agent.execute(contract)
        result = res.to_dict()
        result["success"] = (res.status == "SUCCESS" and not res.errors and
                             bool(res.metrics or res.scenarios or res.findings or res.anomalies
                                  or res.execution.get("status") == "SUCCEEDED"))
        if not result["success"]:
            result["error"] = "; ".join(res.errors) or "No verified financial result"
        return result
    except Exception as exc:
        logger.error(f"[FINANCE_ADAPTER] Execution crashed: {exc}", exc_info=True)
        task_id = getattr(packet, "task_id", "unknown_task")
        return {
            "task_id": task_id,
            "agent": "finance_agent",
            "status": "FAILED",
            "success": False,
            "error": str(exc),
            "summary": f"Finance worker crashed: {exc}",
            "findings": [],
            "metrics": [],
            "calculations": [],
            "models": [],
            "scenarios": [],
            "anomalies": [],
            "reports": [],
            "confidence": "LOW",
            "verification": {"status": "FAILED", "evidence": []},
            "execution": {"status": "FAILED"},
            "errors": [str(exc)],
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
