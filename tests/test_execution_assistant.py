"""
Unit tests for Phase 5: Execution Assistant.

Tests:
- Charter enforcement
- Precondition failures
- Draft order generation
- Limit price logic
- Kill switch triggers
- Abort paths

NO LIVE ORDERS in tests.
"""

import unittest
from datetime import datetime
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any

from src.execution.execution_assistant import (
    ExecutionAssistant,
    ExecutionConfig,
    DraftOrder,
    OrderLeg,
    ExecutionResult,
    ExecutionStatus,
    KillSwitchState,
    KillSwitchReason,
    OrderSide,
    OptionType,
    CHARTERED_STRUCTURES
)


# ============================================================================
# MOCK CLASSES
# ============================================================================

@dataclass
class MockStructureEvaluation:
    """Mock structure evaluation for testing."""
    name: str
    considered: bool = True
    accepted: bool = True
    fit_score: float = 0.75
    rejection_reasons: List[str] = field(default_factory=list)
    rationale: str = "Test rationale"
    key_risks: List[str] = field(default_factory=list)
    risk_profile: str = "Limited"
    category: str = "Test"


@dataclass
class MockAdvisory:
    """Mock advisory for testing."""
    advisory_ready: bool = True
    status: str = "RECOMMENDED"
    blocking_reasons: List[str] = field(default_factory=list)
    structures: List[MockStructureEvaluation] = field(default_factory=list)
    context_summary: Dict[str, Any] = field(default_factory=dict)
    is_hypothetical: bool = False
    
    @property
    def accepted_structures(self) -> List[MockStructureEvaluation]:
        return [s for s in self.structures if s.accepted]
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "advisory_ready": self.advisory_ready,
            "status": self.status,
            "structures": [{"name": s.name} for s in self.structures]
        }


@dataclass
class MockEligibility:
    """Mock eligibility decision for testing."""
    eligibility_status: str = "ELIGIBLE"
    failed_gates: List[str] = field(default_factory=list)
    passed_gates: List[str] = field(default_factory=list)


# ============================================================================
# TEST CLASSES
# ============================================================================

class TestCharterEnforcement(unittest.TestCase):
    """Test Strategy Charter enforcement."""
    
    def setUp(self):
        self.assistant = ExecutionAssistant()
    
    def test_chartered_structures_match_catalog(self):
        """CHARTERED_STRUCTURES must match Strategy Charter §3."""
        expected = {
            "Iron Condor",
            "Iron Fly",
            "Call Ratio (Defined-Risk)",
            "Put Ratio (Defined-Risk)",
            "Broken Wing Butterfly",
            "Long Call Spread",
            "Long Put Spread",
            "Long Straddle",
            "Long Strangle",
            "Calendar Spread",
            "Diagonal Spread"
        }
        self.assertEqual(CHARTERED_STRUCTURES, expected)
    
    def test_valid_charter_structure(self):
        """Chartered structures should pass validation."""
        for structure in CHARTERED_STRUCTURES:
            valid, reason = self.assistant.validate_charter(structure)
            self.assertTrue(valid, f"{structure} should be valid")
            self.assertIn("§3 Allowed Strategies", reason)
    
    def test_invalid_charter_structure(self):
        """Non-chartered structures must fail validation."""
        forbidden = [
            "Naked Call",
            "Naked Put",
            "Short Straddle",
            "Short Strangle",
            "Synthetic Long",
            "Box Spread",
            "Random Strategy"
        ]
        
        for structure in forbidden:
            valid, reason = self.assistant.validate_charter(structure)
            self.assertFalse(valid, f"{structure} should be INVALID")
            self.assertIn("CHARTER VIOLATION", reason)
    
    def test_charter_is_immutable(self):
        """CHARTERED_STRUCTURES should be a frozenset (immutable)."""
        self.assertIsInstance(CHARTERED_STRUCTURES, frozenset)


class TestPreconditionChecks(unittest.TestCase):
    """Test pre-execution safety checks."""
    
    def setUp(self):
        self.assistant = ExecutionAssistant()
        
        self.good_eligibility = MockEligibility(
            eligibility_status="ELIGIBLE",
            passed_gates=["All Gates"]
        )
        
        self.good_advisory = MockAdvisory(
            advisory_ready=True,
            status="RECOMMENDED",
            structures=[
                MockStructureEvaluation(name="Iron Condor", accepted=True)
            ],
            context_summary={
                "symbol": "SPY",
                "regime": "Long Gamma",
                "data_age_seconds": 30,
                "expiration": "2025-01-17"
            }
        )
    
    def test_all_preconditions_pass(self):
        """All valid inputs should pass preconditions."""
        passed, failures = self.assistant.check_preconditions(
            eligibility=self.good_eligibility,
            advisory=self.good_advisory,
            selected_structure="Iron Condor",
            market_open=True
        )
        
        self.assertTrue(passed)
        self.assertEqual(len(failures), 0)
    
    def test_fails_when_not_eligible(self):
        """Should fail when eligibility is not ELIGIBLE."""
        bad_eligibility = MockEligibility(eligibility_status="NO TRADE")
        
        passed, failures = self.assistant.check_preconditions(
            eligibility=bad_eligibility,
            advisory=self.good_advisory,
            selected_structure="Iron Condor",
            market_open=True
        )
        
        self.assertFalse(passed)
        self.assertTrue(any("ELIGIBLE" in f for f in failures))
    
    def test_fails_when_advisory_not_ready(self):
        """Should fail when advisory is not ready."""
        bad_advisory = MockAdvisory(
            advisory_ready=False,
            blocking_reasons=["Test blocking reason"]
        )
        
        passed, failures = self.assistant.check_preconditions(
            eligibility=self.good_eligibility,
            advisory=bad_advisory,
            selected_structure="Iron Condor",
            market_open=True
        )
        
        self.assertFalse(passed)
        self.assertTrue(any("not ready" in f for f in failures))
    
    def test_fails_when_structure_not_recommended(self):
        """Should fail when selected structure is not in recommendations."""
        passed, failures = self.assistant.check_preconditions(
            eligibility=self.good_eligibility,
            advisory=self.good_advisory,
            selected_structure="Long Straddle",  # Not in accepted
            market_open=True
        )
        
        self.assertFalse(passed)
        self.assertTrue(any("not in recommended" in f for f in failures))
    
    def test_fails_when_non_chartered_structure(self):
        """Should fail for non-chartered structures."""
        passed, failures = self.assistant.check_preconditions(
            eligibility=self.good_eligibility,
            advisory=self.good_advisory,
            selected_structure="Naked Call",  # Not chartered
            market_open=True
        )
        
        self.assertFalse(passed)
        self.assertTrue(any("CHARTER VIOLATION" in f for f in failures))
    
    def test_fails_when_market_closed(self):
        """Should fail when market is closed."""
        passed, failures = self.assistant.check_preconditions(
            eligibility=self.good_eligibility,
            advisory=self.good_advisory,
            selected_structure="Iron Condor",
            market_open=False
        )
        
        self.assertFalse(passed)
        self.assertTrue(any("CLOSED" in f for f in failures))
    
    def test_fails_when_kill_switch_active(self):
        """Should fail when kill switch is active."""
        self.assistant.kill_switch.emergency_stop = True
        
        passed, failures = self.assistant.check_preconditions(
            eligibility=self.good_eligibility,
            advisory=self.good_advisory,
            selected_structure="Iron Condor",
            market_open=True
        )
        
        self.assertFalse(passed)
        self.assertTrue(any("Kill switch ACTIVE" in f for f in failures))


class TestKillSwitches(unittest.TestCase):
    """Test kill switch functionality."""
    
    def setUp(self):
        self.assistant = ExecutionAssistant(
            config=ExecutionConfig(
                daily_loss_limit=1000.0,
                max_orders_per_day=5
            )
        )
    
    def test_emergency_stop(self):
        """Emergency stop should halt execution."""
        self.assertFalse(self.assistant.kill_switch.is_active)
        
        self.assistant.emergency_stop("Test emergency")
        
        self.assertTrue(self.assistant.kill_switch.is_active)
        self.assertTrue(self.assistant.kill_switch.emergency_stop)
        self.assertIn(
            KillSwitchReason.MANUAL_EMERGENCY_STOP.value,
            self.assistant.kill_switch.active_reasons
        )
    
    def test_reset_emergency_stop(self):
        """Reset should clear emergency stop."""
        self.assistant.emergency_stop("Test")
        self.assertTrue(self.assistant.kill_switch.emergency_stop)
        
        self.assistant.reset_emergency_stop()
        self.assertFalse(self.assistant.kill_switch.emergency_stop)
    
    def test_daily_loss_trigger(self):
        """Daily loss limit should trigger kill switch."""
        ks = self.assistant.kill_switch
        
        ks.trigger(
            KillSwitchReason.DAILY_LOSS_LIMIT,
            "Exceeded daily limit"
        )
        
        self.assertTrue(ks.is_active)
        self.assertTrue(ks.daily_loss_exceeded)
    
    def test_max_orders_trigger(self):
        """Max orders per day should trigger kill switch."""
        ks = self.assistant.kill_switch
        
        ks.trigger(
            KillSwitchReason.MAX_ORDERS_PER_DAY,
            "Exceeded order limit"
        )
        
        self.assertTrue(ks.is_active)
        self.assertTrue(ks.max_orders_exceeded)
    
    def test_daily_reset(self):
        """Daily reset should clear daily counters."""
        ks = self.assistant.kill_switch
        ks.daily_loss_exceeded = True
        ks.max_orders_exceeded = True
        ks.realized_daily_loss = 500.0
        ks.orders_today = 10
        
        ks.reset_daily()
        
        self.assertFalse(ks.daily_loss_exceeded)
        self.assertFalse(ks.max_orders_exceeded)
        self.assertEqual(ks.realized_daily_loss, 0.0)
        self.assertEqual(ks.orders_today, 0)
    
    def test_trigger_history_recorded(self):
        """All triggers should be recorded in history."""
        ks = self.assistant.kill_switch
        
        ks.trigger(KillSwitchReason.DAILY_LOSS_LIMIT, "Test 1")
        ks.trigger(KillSwitchReason.ORDER_TIMEOUT, "Test 2")
        
        self.assertEqual(len(ks.triggers), 2)
        self.assertEqual(ks.triggers[0]["reason"], "DAILY_LOSS_LIMIT")
        self.assertEqual(ks.triggers[1]["reason"], "ORDER_TIMEOUT")


class TestDraftOrderGeneration(unittest.TestCase):
    """Test draft order ticket generation."""
    
    def setUp(self):
        self.assistant = ExecutionAssistant(
            config=ExecutionConfig(
                max_contracts_per_trade=5,
                max_order_value=5000.0
            )
        )
        
        self.advisory = MockAdvisory(
            advisory_ready=True,
            status="RECOMMENDED",
            structures=[
                MockStructureEvaluation(name="Iron Condor", accepted=True),
                MockStructureEvaluation(name="Long Call Spread", accepted=True)
            ],
            context_summary={
                "symbol": "SPY",
                "regime": "Long Gamma",
                "data_age_seconds": 30,
                "expiration": "2025-01-17",
                "wall_context": {
                    "call_wall": 610.0,
                    "put_wall": 580.0
                }
            }
        )
        
        self.mock_quotes = self._generate_mock_quotes()
    
    def _generate_mock_quotes(self):
        """Generate mock option quotes."""
        quotes = {}
        spot = 595.0
        
        for strike in range(570, 630, 5):
            for opt_type in ["C", "P"]:
                symbol = f"SPY250117{opt_type}{strike * 1000:08d}"
                mid = max(0.5, abs(595 - strike) * 0.3)
                quotes[symbol] = {
                    "bid": round(mid * 0.95, 2),
                    "ask": round(mid * 1.05, 2),
                    "mid": round(mid, 2)
                }
        
        return quotes
    
    def test_creates_draft_order(self):
        """Should create a valid draft order."""
        draft, errors = self.assistant.create_draft_order(
            advisory=self.advisory,
            selected_structure="Iron Condor",
            option_quotes=self.mock_quotes,
            underlying_price=595.0,
            quantity=1
        )
        
        self.assertIsNotNone(draft)
        self.assertEqual(draft.structure_name, "Iron Condor")
        self.assertEqual(draft.symbol, "SPY")
        self.assertTrue(draft.charter_validated)
        self.assertTrue(draft.preconditions_met)
    
    def test_draft_has_legs(self):
        """Draft order should have correct legs."""
        draft, errors = self.assistant.create_draft_order(
            advisory=self.advisory,
            selected_structure="Iron Condor",
            option_quotes=self.mock_quotes,
            underlying_price=595.0,
            quantity=1
        )
        
        self.assertIsNotNone(draft)
        self.assertEqual(len(draft.legs), 4)  # Iron Condor = 4 legs
        
        # Check leg properties
        for leg in draft.legs:
            self.assertIsInstance(leg, OrderLeg)
            self.assertEqual(leg.quantity, 1)
            self.assertIsNotNone(leg.strike)
    
    def test_quantity_capped(self):
        """Quantity should be capped by config."""
        draft, errors = self.assistant.create_draft_order(
            advisory=self.advisory,
            selected_structure="Iron Condor",
            option_quotes=self.mock_quotes,
            underlying_price=595.0,
            quantity=100  # Way over limit
        )
        
        self.assertIsNotNone(draft)
        for leg in draft.legs:
            self.assertLessEqual(leg.quantity, 5)  # Config max
    
    def test_draft_has_risk_estimates(self):
        """Draft should include risk estimates."""
        draft, errors = self.assistant.create_draft_order(
            advisory=self.advisory,
            selected_structure="Iron Condor",
            option_quotes=self.mock_quotes,
            underlying_price=595.0,
            quantity=1
        )
        
        self.assertIsNotNone(draft)
        self.assertIsNotNone(draft.estimated_max_loss)
        self.assertIsNotNone(draft.estimated_max_gain)
        self.assertIsNotNone(draft.worst_case_slippage)
        self.assertGreaterEqual(draft.estimated_max_loss, 0)


class TestLimitPriceLogic(unittest.TestCase):
    """Test limit price calculation."""
    
    def setUp(self):
        self.assistant = ExecutionAssistant(
            config=ExecutionConfig(price_buffer_pct=0.02)
        )
    
    def test_credit_price_conservative(self):
        """Credit price should be reduced by buffer."""
        legs = [
            OrderLeg(
                symbol="TEST1",
                underlying="SPY",
                expiration="2025-01-17",
                strike=590.0,
                option_type=OptionType.PUT,
                side=OrderSide.SELL,
                quantity=1,
                mid=2.00
            ),
            OrderLeg(
                symbol="TEST2",
                underlying="SPY",
                expiration="2025-01-17",
                strike=580.0,
                option_type=OptionType.PUT,
                side=OrderSide.BUY,
                quantity=1,
                mid=1.00
            )
        ]
        
        price, price_type = self.assistant._calculate_limit_price(legs)
        
        self.assertEqual(price_type, "credit")
        # Net credit = 2.00 - 1.00 = 1.00
        # With 2% buffer: 1.00 * 0.98 = 0.98
        self.assertAlmostEqual(price, 0.98, places=2)
    
    def test_debit_price_conservative(self):
        """Debit price should be increased by buffer."""
        legs = [
            OrderLeg(
                symbol="TEST1",
                underlying="SPY",
                expiration="2025-01-17",
                strike=590.0,
                option_type=OptionType.CALL,
                side=OrderSide.BUY,
                quantity=1,
                mid=3.00
            ),
            OrderLeg(
                symbol="TEST2",
                underlying="SPY",
                expiration="2025-01-17",
                strike=600.0,
                option_type=OptionType.CALL,
                side=OrderSide.SELL,
                quantity=1,
                mid=1.00
            )
        ]
        
        price, price_type = self.assistant._calculate_limit_price(legs)
        
        self.assertEqual(price_type, "debit")
        # Net debit = 3.00 - 1.00 = 2.00
        # With 2% buffer: 2.00 * 1.02 = 2.04
        self.assertAlmostEqual(price, 2.04, places=2)


class TestExecutionConfigValidation(unittest.TestCase):
    """Test execution configuration validation."""
    
    def test_valid_config(self):
        """Valid config should pass validation."""
        config = ExecutionConfig(
            max_contracts_per_trade=10,
            max_order_value=5000.0,
            max_slippage_pct=0.05,
            daily_loss_limit=1000.0,
            max_orders_per_day=10,
            max_execution_data_age=60
        )
        
        errors = config.validate()
        self.assertEqual(len(errors), 0)
    
    def test_invalid_contracts(self):
        """Invalid max_contracts should fail."""
        config = ExecutionConfig(max_contracts_per_trade=0)
        errors = config.validate()
        self.assertTrue(any("max_contracts" in e for e in errors))
    
    def test_invalid_slippage(self):
        """Invalid slippage should fail."""
        config = ExecutionConfig(max_slippage_pct=1.5)
        errors = config.validate()
        self.assertTrue(any("slippage" in e for e in errors))
    
    def test_sandbox_default(self):
        """Sandbox mode should default to True."""
        config = ExecutionConfig()
        self.assertTrue(config.sandbox_mode)


class TestAbortPaths(unittest.TestCase):
    """Test execution abort paths."""
    
    def setUp(self):
        self.assistant = ExecutionAssistant()
        
        self.mock_draft = DraftOrder(
            draft_id="TEST-001",
            created_at=datetime.utcnow(),
            structure_name="Iron Condor",
            symbol="SPY",
            expiration="2025-01-17",
            legs=[],
            limit_price=1.25,
            price_type="credit",
            estimated_max_loss=875.0,
            estimated_max_gain=125.0,
            worst_case_slippage=10.0,
            charter_validated=True,
            preconditions_met=True
        )
    
    def test_abort_on_user_rejection(self):
        """Should abort when user rejects."""
        result = self.assistant.submit_order(self.mock_draft, approved=False)
        
        self.assertEqual(result.status, ExecutionStatus.REJECTED_BY_USER)
        self.assertIn("rejected by user", result.message)
    
    def test_abort_on_kill_switch(self):
        """Should abort when kill switch is active."""
        self.assistant.emergency_stop("Test")
        
        result = self.assistant.submit_order(self.mock_draft, approved=True)
        
        self.assertEqual(result.status, ExecutionStatus.ABORTED)
        # Check message or abort_reasons contain kill switch info
        self.assertTrue(
            "kill switch" in result.message.lower() or
            any("MANUAL_EMERGENCY_STOP" in str(r) for r in result.abort_reasons)
        )
    
    def test_abort_on_charter_violation(self):
        """Should abort on charter violation (belt and suspenders)."""
        bad_draft = DraftOrder(
            draft_id="TEST-002",
            created_at=datetime.utcnow(),
            structure_name="Naked Call",  # NOT CHARTERED
            symbol="SPY",
            expiration="2025-01-17",
            legs=[],
            limit_price=1.00,
            price_type="credit",
            estimated_max_loss=0,
            estimated_max_gain=100.0,
            worst_case_slippage=5.0,
            charter_validated=False,
            preconditions_met=False
        )
        
        result = self.assistant.submit_order(bad_draft, approved=True)
        
        self.assertEqual(result.status, ExecutionStatus.ABORTED)
        self.assertTrue(any("CHARTER" in r for r in result.abort_reasons))
    
    def test_abort_on_daily_limit_exceeded(self):
        """Should abort when daily loss limit would be exceeded."""
        self.assistant.config.daily_loss_limit = 500.0
        self.assistant.kill_switch.realized_daily_loss = 400.0
        
        # Draft with max loss that would exceed limit
        draft = DraftOrder(
            draft_id="TEST-003",
            created_at=datetime.utcnow(),
            structure_name="Iron Condor",
            symbol="SPY",
            expiration="2025-01-17",
            legs=[],
            limit_price=1.00,
            price_type="credit",
            estimated_max_loss=200.0,  # 400 + 200 > 500
            estimated_max_gain=100.0,
            worst_case_slippage=5.0,
            charter_validated=True,
            preconditions_met=True
        )
        
        result = self.assistant.submit_order(draft, approved=True)
        
        self.assertEqual(result.status, ExecutionStatus.ABORTED)
        self.assertTrue(any("loss limit" in r.lower() for r in result.abort_reasons))


class TestAuditLogging(unittest.TestCase):
    """Test audit logging functionality."""
    
    def test_execution_result_logs_events(self):
        """ExecutionResult should log events with timestamps."""
        result = ExecutionResult(status=ExecutionStatus.PENDING_SAFETY_CHECK)
        
        result.log_event("TEST_EVENT", {"key": "value"})
        
        self.assertEqual(len(result.audit_log), 1)
        self.assertEqual(result.audit_log[0]["event"], "TEST_EVENT")
        self.assertIn("timestamp", result.audit_log[0])
        self.assertEqual(result.audit_log[0]["details"]["key"], "value")
    
    def test_audit_log_is_serializable(self):
        """Audit log should be JSON serializable."""
        result = ExecutionResult(status=ExecutionStatus.FILLED)
        result.log_event("EVENT_1", {"num": 123})
        result.log_event("EVENT_2", {"str": "test"})
        
        import json
        serialized = json.dumps(result.to_dict())
        self.assertIsInstance(serialized, str)


if __name__ == '__main__':
    unittest.main()
