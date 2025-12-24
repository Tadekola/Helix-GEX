"""
Unit tests for Phase 3: Eligibility Engine.
Verifies gate logic, deterministic behavior, and edge cases.
No network access required.
"""

import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock
import pandas as pd
import numpy as np

from src.core.eligibility import EligibilityEngine, EligibilityConfig
from src.core.gex import GEXContext
from src.data.tradier import QuoteData

class TestEligibilityEngine(unittest.TestCase):
    
    def setUp(self):
        """Set up standard test fixtures."""
        self.config = EligibilityConfig(
            min_confidence=0.6,
            max_data_age_seconds=300,
            market_open_buffer_min=15,
            market_close_buffer_min=15
        )
        self.engine = EligibilityEngine(self.config)
        
        # Base Timestamp: 2023-01-01 15:00:00 UTC (10:00 ET - Mid Market)
        self.base_time = datetime(2023, 1, 1, 15, 0, 0)
        
        # Standard GEX Context (Good State)
        self.good_context = GEXContext(
            symbol="SPY",
            expiration="2023-01-02",
            spot=400.0,
            asof_timestamp=self.base_time,
            data_timestamp=self.base_time,
            data_age_seconds=0,
            net_gex_total=1000000,
            call_gex_total=2000000,
            put_gex_total=-1000000,
            regime="Long Gamma",
            regime_confidence="High",
            call_wall_strike=410.0,
            put_wall_strike=390.0,
            flip_strike=405.0,
            flip_method="zero_crossing",
            confidence_score=0.9,
            confidence_components={},
            total_contracts=1000,
            gamma_coverage_pct=0.95,
            oi_weighted_gamma_coverage_pct=0.95,
            warnings=[]
        )
        
        # Standard Quote (Good State)
        self.good_quote = QuoteData(
            symbol="SPY",
            last=400.0,
            bid=399.95,
            ask=400.05,
            volume=1000000,
            timestamp=self.base_time,
            data_timestamp=self.base_time
        )
        
        # Standard Chain (Good State)
        # Create a minimal chain with enough OI and valid spreads
        self.good_chain = pd.DataFrame({
            "strike": [395, 400, 405],
            "open_interest": [5000, 10000, 5000],
            "bid": [4.98, 2.98, 1.0],
            "ask": [5.02, 3.02, 1.2],
            "iv": [0.2, 0.2, 0.2]
        })
        
    def test_all_gates_pass_ideal(self):
        """Test that a perfect setup passes all gates."""
        decision = self.engine.evaluate(
            self.good_context,
            self.good_quote,
            self.good_chain,
            self.base_time
        )
        self.assertEqual(decision.eligibility_status, "ELIGIBLE")
        self.assertEqual(len(decision.failed_gates), 0)
        
    def test_gate_1_data_integrity_fail(self):
        """Test failure on unknown regime and low confidence."""
        # Case A: Unknown Regime
        bad_ctx = self.good_context  # shallow copy ref, but dataclass is mutable usually? 
        # Actually GEXContext is defined (in prompt) but let's just make a new one to be safe
        # or modify since we didn't freeze it in setup.
        
        # We need to construct a fresh object to avoid mutating shared state if tests run parallel/async (unlikely here but good practice)
        from dataclasses import replace
        
        # 1. Unknown Regime
        ctx_unknown = replace(self.good_context, regime="UNKNOWN")
        decision = self.engine.evaluate(ctx_unknown, self.good_quote, self.good_chain, self.base_time)
        self.assertIn("Data Integrity", decision.failed_gates)
        
        # 2. Low Confidence
        ctx_low_conf = replace(self.good_context, confidence_score=0.4)
        decision = self.engine.evaluate(ctx_low_conf, self.good_quote, self.good_chain, self.base_time)
        self.assertIn("Data Integrity", decision.failed_gates)
        
        # 3. Old Data
        old_time = self.base_time - timedelta(minutes=10)
        ctx_old = replace(self.good_context, asof_timestamp=old_time)
        decision = self.engine.evaluate(ctx_old, self.good_quote, self.good_chain, self.base_time)
        self.assertIn("Data Integrity", decision.failed_gates)

    def test_gate_2_time_of_day(self):
        """Test market hours logic (assuming UTC input)."""
        # 1. Market Open Buffer (e.g., 9:35 ET)
        # 9:30 ET is 14:30 UTC. Buffer is 15 min -> 14:45 UTC.
        # Let's test 14:35 UTC (9:35 ET) -> Should Fail
        open_fail_time = datetime(2023, 1, 1, 14, 35, 0)
        decision = self.engine.evaluate(self.good_context, self.good_quote, self.good_chain, open_fail_time)
        self.assertIn("Time of Day", decision.failed_gates)
        
        # 2. Valid Time (15:00 UTC / 10:00 ET) -> Pass
        valid_time = datetime(2023, 1, 1, 15, 0, 0)
        decision = self.engine.evaluate(self.good_context, self.good_quote, self.good_chain, valid_time)
        self.assertNotIn("Time of Day", decision.failed_gates)
        
        # 3. Market Close Buffer (e.g., 15:55 ET)
        # 16:00 ET is 21:00 UTC. Buffer 15 min -> 20:45 UTC.
        # Test 20:50 UTC (15:50 ET) -> Fail
        close_fail_time = datetime(2023, 1, 1, 20, 50, 0)
        decision = self.engine.evaluate(self.good_context, self.good_quote, self.good_chain, close_fail_time)
        self.assertIn("Time of Day", decision.failed_gates)

    def test_gate_3_distance_to_wall(self):
        """Test pin risk logic."""
        # Spot at 400. Call Wall at 400.5 (Very close, < 0.25%)
        # 0.5 / 400 = 0.00125 (0.125%) < 0.25% min
        from dataclasses import replace
        
        ctx_pin_risk = replace(self.good_context, call_wall_strike=400.5)
        decision = self.engine.evaluate(ctx_pin_risk, self.good_quote, self.good_chain, self.base_time)
        self.assertIn("Distance to Wall", decision.failed_gates)
        
        # Too far from walls
        # Spot 400. Call Wall 450 (12.5%), Put Wall 350 (12.5%) -> Both > 3%
        ctx_far = replace(self.good_context, call_wall_strike=450.0, put_wall_strike=350.0)
        decision = self.engine.evaluate(ctx_far, self.good_quote, self.good_chain, self.base_time)
        self.assertIn("Distance to Wall", decision.failed_gates)
        self.assertIn("Weak GEX influence", str(decision.warnings))

    def test_gate_4_volatility_regime(self):
        """Test IV validation against regime."""
        # Long Gamma but Low IV
        from dataclasses import replace
        
        # Set chain IV to very low
        low_iv_chain = self.good_chain.copy()
        low_iv_chain['iv'] = 0.01 # 1% IV
        
        ctx_long = replace(self.good_context, regime="Long Gamma")
        decision = self.engine.evaluate(ctx_long, self.good_quote, low_iv_chain, self.base_time)
        self.assertIn("Volatility Regime", decision.failed_gates)
        
        # Short Gamma but High IV
        high_iv_chain = self.good_chain.copy()
        high_iv_chain['iv'] = 2.0 # 200% IV
        
        ctx_short = replace(self.good_context, regime="Short Gamma")
        decision = self.engine.evaluate(ctx_short, self.good_quote, high_iv_chain, self.base_time)
        self.assertIn("Volatility Regime", decision.failed_gates)

    def test_gate_5_event_risk(self):
        """Test event lockout."""
        # Event in 1 hour (Buffer is 2 hours)
        event_time = self.base_time + timedelta(hours=1)
        events = [{"name": "CPI", "time": event_time}]
        
        decision = self.engine.evaluate(
            self.good_context, 
            self.good_quote, 
            self.good_chain, 
            self.base_time, 
            manual_events=events
        )
        self.assertIn("Event Risk", decision.failed_gates)
        
        # Event in 5 hours -> Pass
        event_time_far = self.base_time + timedelta(hours=5)
        events_safe = [{"name": "CPI", "time": event_time_far}]
        
        decision_safe = self.engine.evaluate(
            self.good_context, 
            self.good_quote, 
            self.good_chain, 
            self.base_time, 
            manual_events=events_safe
        )
        self.assertNotIn("Event Risk", decision_safe.failed_gates)

    def test_gate_6_liquidity(self):
        """Test spread and OI checks."""
        # 1. Low Total OI
        low_oi_chain = self.good_chain.copy()
        low_oi_chain['open_interest'] = 100 # Total 300 < 10000
        decision = self.engine.evaluate(self.good_context, self.good_quote, low_oi_chain, self.base_time)
        self.assertIn("Liquidity", decision.failed_gates)
        
        # 2. Wide Spreads
        # Bid 2.0, Ask 4.0 -> Mid 3.0, Spread 2.0. Pct = 66% > 1.5%
        wide_chain = self.good_chain.copy()
        wide_chain['bid'] = 2.0
        wide_chain['ask'] = 4.0
        decision = self.engine.evaluate(self.good_context, self.good_quote, wide_chain, self.base_time)
        self.assertIn("Liquidity", decision.failed_gates)

if __name__ == '__main__':
    unittest.main()
