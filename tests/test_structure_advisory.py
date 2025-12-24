"""
Unit tests for Phase 4.1: Hardened Structure Advisory Engine.
Verifies:
- Advisory readiness gate
- Per-structure rejection explanations
- IV source traceability
- Hypothetical mode isolation
- Deterministic outputs
No network access required.
"""

import unittest
from datetime import datetime
from dataclasses import replace

from src.core.structure_advisory import (
    StructureAdvisoryEngine,
    StructureAdvisory,
    StructureEvaluation,
    VolatilityLabel,
    VolatilityContext,
    IVConfidence,
    AdvisoryReadiness,
    classify_volatility,
    build_volatility_context,
    STRUCTURE_CATALOG,
    DEFAULT_MIN_ADVISORY_CONFIDENCE,
    DEFAULT_MAX_ADVISORY_DATA_AGE
)
from src.core.gex import GEXContext
from src.core.eligibility import EligibilityDecision


class TestVolatilityClassification(unittest.TestCase):
    """Test volatility label classification."""
    
    def test_percentile_low(self):
        label = classify_volatility(iv=0.20, iv_percentile=15)
        self.assertEqual(label, VolatilityLabel.LOW)
    
    def test_percentile_normal(self):
        label = classify_volatility(iv=0.20, iv_percentile=35)
        self.assertEqual(label, VolatilityLabel.NORMAL)
    
    def test_percentile_high(self):
        label = classify_volatility(iv=0.20, iv_percentile=65)
        self.assertEqual(label, VolatilityLabel.HIGH)
    
    def test_percentile_extreme(self):
        label = classify_volatility(iv=0.20, iv_percentile=90)
        self.assertEqual(label, VolatilityLabel.EXTREME)
    
    def test_absolute_iv_low(self):
        label = classify_volatility(iv=0.10)
        self.assertEqual(label, VolatilityLabel.LOW)
    
    def test_absolute_iv_normal(self):
        label = classify_volatility(iv=0.25)
        self.assertEqual(label, VolatilityLabel.NORMAL)
    
    def test_absolute_iv_high(self):
        label = classify_volatility(iv=0.40)
        self.assertEqual(label, VolatilityLabel.HIGH)
    
    def test_absolute_iv_extreme(self):
        label = classify_volatility(iv=0.60)
        self.assertEqual(label, VolatilityLabel.EXTREME)
    
    def test_invalid_iv_returns_unknown(self):
        """Invalid IV should return UNKNOWN label."""
        self.assertEqual(classify_volatility(iv=0), VolatilityLabel.UNKNOWN)
        self.assertEqual(classify_volatility(iv=-0.1), VolatilityLabel.UNKNOWN)
        self.assertEqual(classify_volatility(iv=None), VolatilityLabel.UNKNOWN)


class TestIVSourceTraceability(unittest.TestCase):
    """Test IV source traceability and confidence."""
    
    def test_percentile_source_high_confidence(self):
        """IV with percentile should have HIGH confidence."""
        ctx = build_volatility_context(iv=0.25, iv_source="tradier.greeks.mid_iv", iv_percentile=50)
        self.assertEqual(ctx.iv_confidence, IVConfidence.HIGH)
        self.assertEqual(ctx.iv_method, "percentile")
    
    def test_tradier_source_medium_confidence(self):
        """Tradier source without percentile should have MEDIUM confidence."""
        ctx = build_volatility_context(iv=0.25, iv_source="tradier.greeks.mid_iv")
        self.assertEqual(ctx.iv_confidence, IVConfidence.MEDIUM)
        self.assertEqual(ctx.iv_method, "absolute")
    
    def test_fallback_source_low_confidence(self):
        """Fallback source should have LOW confidence."""
        ctx = build_volatility_context(iv=0.25, iv_source="fallback_estimate")
        self.assertEqual(ctx.iv_confidence, IVConfidence.LOW)
        self.assertEqual(ctx.iv_method, "fallback")
    
    def test_unknown_source_low_confidence(self):
        """Unknown source should have LOW confidence."""
        ctx = build_volatility_context(iv=0.25, iv_source="unknown")
        self.assertEqual(ctx.iv_confidence, IVConfidence.LOW)
    
    def test_invalid_iv_downgrades_confidence(self):
        """Invalid IV should downgrade to LOW confidence."""
        ctx = build_volatility_context(iv=0, iv_source="tradier.greeks.mid_iv")
        self.assertEqual(ctx.iv_confidence, IVConfidence.LOW)
        self.assertEqual(ctx.iv_label, VolatilityLabel.UNKNOWN)


class TestStructureAdvisoryEngine(unittest.TestCase):
    """Test structure advisory logic (Phase 4.1 enhanced)."""
    
    def setUp(self):
        """Set up standard test fixtures."""
        self.engine = StructureAdvisoryEngine(
            min_advisory_confidence=0.65,
            max_advisory_data_age=300,
            min_regime_fit_score=0.50
        )
        
        self.base_time = datetime(2023, 1, 1, 15, 0, 0)
        
        # Long Gamma Context (Good for income structures)
        self.long_gamma_context = GEXContext(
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
            call_wall_strike=410.0,  # 2.5% away
            put_wall_strike=390.0,   # 2.5% away
            flip_strike=405.0,
            flip_method="zero_crossing",
            confidence_score=0.90,
            confidence_components={},
            total_contracts=1000,
            gamma_coverage_pct=0.95,
            oi_weighted_gamma_coverage_pct=0.95,
            warnings=[]
        )
        
        # Short Gamma Context (Good for directional structures)
        self.short_gamma_context = replace(
            self.long_gamma_context,
            regime="Short Gamma",
            net_gex_total=-1000000
        )
        
        # Neutral Context (Should recommend nothing)
        self.neutral_context = replace(
            self.long_gamma_context,
            regime="Neutral",
            net_gex_total=0,
            confidence_score=0.80
        )
        
        # Eligible Decision
        self.eligible_decision = EligibilityDecision(
            symbol="SPY",
            timestamp=self.base_time,
            eligibility_status="ELIGIBLE",
            failed_gates=[],
            passed_gates=["Data Integrity", "Time of Day", "Distance to Wall",
                         "Volatility Regime", "Event Risk", "Liquidity"],
            risk_summary={},
            warnings=[]
        )
        
        # Not Eligible Decision
        self.not_eligible = replace(
            self.eligible_decision,
            eligibility_status="NO TRADE",
            failed_gates=["Time of Day"],
            passed_gates=["Data Integrity", "Distance to Wall"]
        )
    
    def test_rejects_when_not_eligible(self):
        """Advisory should return NO_STRUCTURE if eligibility failed."""
        advisory = self.engine.advise(
            eligibility=self.not_eligible,
            gex_context=self.long_gamma_context,
            iv=0.20,
            iv_source="tradier.greeks.mid_iv"
        )
        
        self.assertEqual(advisory.status, "NO_STRUCTURE")
        self.assertFalse(advisory.advisory_ready)
        self.assertTrue(any("Eligibility" in r for r in advisory.blocking_reasons))
    
    def test_long_gamma_recommends_income_structures(self):
        """Long Gamma regime should recommend income structures."""
        advisory = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=self.long_gamma_context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv"
        )
        
        self.assertEqual(advisory.status, "RECOMMENDED")
        accepted_names = [s.name for s in advisory.accepted_structures]
        
        # Should include income structures
        self.assertIn("Iron Condor", accepted_names)
        
        # Long Straddle should be rejected (not considered for Long Gamma)
        not_considered = [s.name for s in advisory.not_considered_structures]
        self.assertIn("Long Straddle", not_considered)
        self.assertIn("Long Strangle", not_considered)
    
    def test_short_gamma_recommends_directional_structures(self):
        """Short Gamma regime should recommend directional structures."""
        advisory = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=self.short_gamma_context,
            iv=0.20,
            iv_source="tradier.greeks.mid_iv"
        )
        
        self.assertEqual(advisory.status, "RECOMMENDED")
        accepted_names = [s.name for s in advisory.accepted_structures]
        
        # Should include directional structures
        self.assertIn("Broken Wing Butterfly", accepted_names)
        self.assertIn("Long Call Spread", accepted_names)
        self.assertIn("Long Put Spread", accepted_names)
        
        # Income structures should not be considered
        not_considered = [s.name for s in advisory.not_considered_structures]
        self.assertIn("Iron Condor", not_considered)
        self.assertIn("Iron Fly", not_considered)
    
    def test_neutral_regime_no_structure(self):
        """Neutral regime should return NO_STRUCTURE."""
        advisory = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=self.neutral_context,
            iv=0.20,
            iv_source="tradier.greeks.mid_iv"
        )
        
        self.assertEqual(advisory.status, "NO_STRUCTURE")
        self.assertTrue(any("Neutral" in r for r in advisory.blocking_reasons))
    
    def test_low_confidence_no_structure(self):
        """Low confidence should return NO_STRUCTURE even if eligible."""
        low_conf_context = replace(self.long_gamma_context, confidence_score=0.50)
        
        advisory = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=low_conf_context,
            iv=0.20,
            iv_source="tradier.greeks.mid_iv"
        )
        
        self.assertEqual(advisory.status, "NO_STRUCTURE")
        self.assertFalse(advisory.advisory_ready)
        self.assertTrue(any("confidence" in r.lower() for r in advisory.blocking_reasons))
    
    def test_extreme_iv_rejects_straddles(self):
        """Extreme IV should reject long straddle/strangle."""
        advisory = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=self.short_gamma_context,
            iv=0.60,
            iv_source="tradier.greeks.mid_iv"
        )
        
        # Find straddle/strangle in rejected
        rejected = advisory.rejected_structures
        rejected_names = [s.name for s in rejected]
        self.assertIn("Long Straddle", rejected_names)
        self.assertIn("Long Strangle", rejected_names)
        
        # Verify rejection reasons
        for s in rejected:
            if s.name in ["Long Straddle", "Long Strangle"]:
                self.assertTrue(any("IV too high" in r for r in s.rejection_reasons))
    
    def test_deterministic_output(self):
        """Same inputs should produce same outputs."""
        advisory1 = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=self.long_gamma_context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv"
        )
        
        advisory2 = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=self.long_gamma_context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv"
        )
        
        # Same structures in same order
        names1 = [s.name for s in advisory1.accepted_structures]
        names2 = [s.name for s in advisory2.accepted_structures]
        self.assertEqual(names1, names2)
        
        # Same fit scores
        scores1 = [s.fit_score for s in advisory1.accepted_structures]
        scores2 = [s.fit_score for s in advisory2.accepted_structures]
        self.assertEqual(scores1, scores2)
    
    def test_context_summary_populated(self):
        """Context summary should contain all required fields."""
        advisory = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=self.long_gamma_context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv",
            iv_percentile=45
        )
        
        ctx = advisory.context_summary
        self.assertEqual(ctx["symbol"], "SPY")
        self.assertEqual(ctx["regime"], "Long Gamma")
        self.assertIn("call_wall", ctx["wall_context"])
        self.assertIn("put_wall", ctx["wall_context"])
        
        # Volatility context is separate now
        vol = advisory.volatility_context
        self.assertEqual(vol.iv_value, 0.25)
        self.assertEqual(vol.iv_percentile, 45)
        self.assertEqual(vol.iv_label, VolatilityLabel.NORMAL)
    
    def test_structure_has_required_fields(self):
        """Each structure evaluation should have all required fields."""
        advisory = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=self.long_gamma_context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv"
        )
        
        self.assertGreater(len(advisory.structures), 0)
        
        for s in advisory.structures:
            self.assertTrue(s.name)
            self.assertIsInstance(s.considered, bool)
            self.assertIsInstance(s.accepted, bool)
            self.assertIsInstance(s.fit_score, float)
            self.assertIsInstance(s.rejection_reasons, list)
            self.assertIsInstance(s.key_risks, list)
            self.assertTrue(s.risk_profile)
            self.assertTrue(s.category)
    
    def test_wall_proximity_blocks_income_structures(self):
        """Spot too close to wall should block income structures."""
        close_to_wall = replace(
            self.long_gamma_context,
            call_wall_strike=401.0  # 0.25% away - too close
        )
        
        advisory = self.engine.advise(
            eligibility=self.eligible_decision,
            gex_context=close_to_wall,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv"
        )
        
        # Income structures should be rejected due to proximity
        rejected = advisory.rejected_structures
        iron_condor = next((s for s in rejected if s.name == "Iron Condor"), None)
        self.assertIsNotNone(iron_condor)
        self.assertTrue(any("wall" in r.lower() for r in iron_condor.rejection_reasons))


class TestAdvisoryReadiness(unittest.TestCase):
    """Test advisory readiness gate (Phase 4.1)."""
    
    def setUp(self):
        """Set up test fixtures."""
        self.engine = StructureAdvisoryEngine(
            min_advisory_confidence=0.70,
            max_advisory_data_age=300,
            min_regime_fit_score=0.50
        )
        
        self.base_time = datetime(2023, 1, 1, 15, 0, 0)
        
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
            confidence_score=0.90,
            confidence_components={},
            total_contracts=1000,
            gamma_coverage_pct=0.95,
            oi_weighted_gamma_coverage_pct=0.95,
            warnings=[]
        )
        
        self.eligible = EligibilityDecision(
            symbol="SPY",
            timestamp=self.base_time,
            eligibility_status="ELIGIBLE",
            failed_gates=[],
            passed_gates=["All Gates"],
            risk_summary={},
            warnings=[]
        )
    
    def test_readiness_fails_missing_call_wall(self):
        """Advisory should fail if call wall is missing."""
        no_call_wall = replace(self.good_context, call_wall_strike=None)
        vol_ctx = build_volatility_context(0.25, "tradier.greeks.mid_iv")
        
        readiness = self.engine.check_advisory_readiness(no_call_wall, vol_ctx, self.eligible)
        
        self.assertFalse(readiness.ready)
        self.assertTrue(any("Call wall" in r for r in readiness.blocking_reasons))
    
    def test_readiness_fails_missing_put_wall(self):
        """Advisory should fail if put wall is missing."""
        no_put_wall = replace(self.good_context, put_wall_strike=None)
        vol_ctx = build_volatility_context(0.25, "tradier.greeks.mid_iv")
        
        readiness = self.engine.check_advisory_readiness(no_put_wall, vol_ctx, self.eligible)
        
        self.assertFalse(readiness.ready)
        self.assertTrue(any("Put wall" in r for r in readiness.blocking_reasons))
    
    def test_readiness_fails_missing_flip_strike(self):
        """Advisory should fail if flip strike is missing."""
        no_flip = replace(self.good_context, flip_strike=None)
        vol_ctx = build_volatility_context(0.25, "tradier.greeks.mid_iv")
        
        readiness = self.engine.check_advisory_readiness(no_flip, vol_ctx, self.eligible)
        
        self.assertFalse(readiness.ready)
        self.assertTrue(any("Flip strike" in r for r in readiness.blocking_reasons))
    
    def test_readiness_fails_stale_data(self):
        """Advisory should fail if data is too old."""
        stale_data = replace(self.good_context, data_age_seconds=500)
        vol_ctx = build_volatility_context(0.25, "tradier.greeks.mid_iv")
        
        readiness = self.engine.check_advisory_readiness(stale_data, vol_ctx, self.eligible)
        
        self.assertFalse(readiness.ready)
        self.assertTrue(any("Data too old" in r for r in readiness.blocking_reasons))
    
    def test_readiness_fails_low_iv_confidence(self):
        """Advisory should fail if IV confidence is LOW."""
        vol_ctx = build_volatility_context(0.25, "fallback_estimate")  # LOW confidence
        
        readiness = self.engine.check_advisory_readiness(self.good_context, vol_ctx, self.eligible)
        
        self.assertFalse(readiness.ready)
        self.assertTrue(any("IV confidence LOW" in r for r in readiness.blocking_reasons))
    
    def test_readiness_fails_unknown_regime(self):
        """Advisory should fail if regime is UNKNOWN."""
        unknown_regime = replace(self.good_context, regime="UNKNOWN")
        vol_ctx = build_volatility_context(0.25, "tradier.greeks.mid_iv")
        
        readiness = self.engine.check_advisory_readiness(unknown_regime, vol_ctx, self.eligible)
        
        self.assertFalse(readiness.ready)
        self.assertTrue(any("UNKNOWN" in r for r in readiness.blocking_reasons))
    
    def test_readiness_fails_critical_warnings(self):
        """Advisory should fail if there are critical warnings."""
        with_warnings = replace(self.good_context, warnings=["Regime UNKNOWN due to data gap"])
        vol_ctx = build_volatility_context(0.25, "tradier.greeks.mid_iv")
        
        readiness = self.engine.check_advisory_readiness(with_warnings, vol_ctx, self.eligible)
        
        self.assertFalse(readiness.ready)
        self.assertTrue(any("Critical warning" in r for r in readiness.blocking_reasons))
    
    def test_readiness_passes_all_checks(self):
        """Advisory should pass when all checks are met."""
        vol_ctx = build_volatility_context(0.25, "tradier.greeks.mid_iv")
        
        readiness = self.engine.check_advisory_readiness(self.good_context, vol_ctx, self.eligible)
        
        self.assertTrue(readiness.ready)
        self.assertEqual(len(readiness.blocking_reasons), 0)


class TestHypotheticalMode(unittest.TestCase):
    """Test hypothetical mode isolation (Phase 4.1)."""
    
    def setUp(self):
        """Set up test fixtures."""
        self.engine = StructureAdvisoryEngine()
        self.base_time = datetime(2023, 1, 1, 15, 0, 0)
        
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
            confidence_score=0.90,
            confidence_components={},
            total_contracts=1000,
            gamma_coverage_pct=0.95,
            oi_weighted_gamma_coverage_pct=0.95,
            warnings=[]
        )
        
        self.not_eligible = EligibilityDecision(
            symbol="SPY",
            timestamp=self.base_time,
            eligibility_status="NO TRADE",
            failed_gates=["Time of Day"],
            passed_gates=["Data Integrity"],
            risk_summary={},
            warnings=[]
        )
    
    def test_hypothetical_mode_bypasses_eligibility(self):
        """Hypothetical mode should evaluate even when not eligible."""
        advisory = self.engine.advise(
            eligibility=self.not_eligible,
            gex_context=self.good_context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv",
            hypothetical=True
        )
        
        self.assertTrue(advisory.is_hypothetical)
        # Should still evaluate structures
        self.assertGreater(len(advisory.structures), 0)
    
    def test_hypothetical_output_clearly_labeled(self):
        """Hypothetical output must be clearly marked."""
        advisory = self.engine.advise(
            eligibility=self.not_eligible,
            gex_context=self.good_context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv",
            hypothetical=True
        )
        
        self.assertTrue(advisory.is_hypothetical)
        result = advisory.to_dict()
        self.assertTrue(result["is_hypothetical"])
    
    def test_non_hypothetical_respects_eligibility(self):
        """Non-hypothetical mode should respect eligibility."""
        advisory = self.engine.advise(
            eligibility=self.not_eligible,
            gex_context=self.good_context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv",
            hypothetical=False
        )
        
        self.assertFalse(advisory.is_hypothetical)
        self.assertFalse(advisory.advisory_ready)
        self.assertEqual(advisory.status, "NO_STRUCTURE")


class TestPerStructureRejections(unittest.TestCase):
    """Test per-structure rejection explanations (Phase 4.1)."""
    
    def setUp(self):
        """Set up test fixtures."""
        self.engine = StructureAdvisoryEngine()
        self.base_time = datetime(2023, 1, 1, 15, 0, 0)
        
        self.context = GEXContext(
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
            confidence_score=0.90,
            confidence_components={},
            total_contracts=1000,
            gamma_coverage_pct=0.95,
            oi_weighted_gamma_coverage_pct=0.95,
            warnings=[]
        )
        
        self.eligible = EligibilityDecision(
            symbol="SPY",
            timestamp=self.base_time,
            eligibility_status="ELIGIBLE",
            failed_gates=[],
            passed_gates=["All Gates"],
            risk_summary={},
            warnings=[]
        )
    
    def test_all_structures_evaluated(self):
        """All structures in catalog should be evaluated."""
        advisory = self.engine.advise(
            eligibility=self.eligible,
            gex_context=self.context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv"
        )
        
        evaluated_names = {s.name for s in advisory.structures}
        catalog_names = set(STRUCTURE_CATALOG.keys())
        
        self.assertEqual(evaluated_names, catalog_names)
    
    def test_rejected_structures_have_reasons(self):
        """Every rejected structure should have rejection reasons."""
        advisory = self.engine.advise(
            eligibility=self.eligible,
            gex_context=self.context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv"
        )
        
        for s in advisory.rejected_structures:
            self.assertGreater(len(s.rejection_reasons), 0, f"{s.name} has no rejection reasons")
    
    def test_not_considered_structures_have_reasons(self):
        """Every not-considered structure should have a reason."""
        advisory = self.engine.advise(
            eligibility=self.eligible,
            gex_context=self.context,
            iv=0.25,
            iv_source="tradier.greeks.mid_iv"
        )
        
        for s in advisory.not_considered_structures:
            self.assertGreater(len(s.rejection_reasons), 0, f"{s.name} has no rejection reasons")
            self.assertFalse(s.considered)
    
    def test_regime_incompatibility_explanation(self):
        """Regime-incompatible structures should explain why."""
        advisory = self.engine.advise(
            eligibility=self.eligible,
            gex_context=self.context,  # Long Gamma
            iv=0.25,
            iv_source="tradier.greeks.mid_iv"
        )
        
        # Long Straddle is incompatible with Long Gamma
        straddle = next(s for s in advisory.structures if s.name == "Long Straddle")
        self.assertFalse(straddle.considered)
        self.assertTrue(any("Long Gamma" in r for r in straddle.rejection_reasons))


class TestStructureCatalog(unittest.TestCase):
    """Test that structure catalog is properly defined."""
    
    def test_all_structures_have_required_keys(self):
        """Each structure in catalog must have required keys."""
        required_keys = [
            "category", "risk_profile", "description",
            "ideal_regimes", "avoid_regimes", "vol_preference",
            "key_risks", "avoid_conditions"
        ]
        
        for name, spec in STRUCTURE_CATALOG.items():
            for key in required_keys:
                self.assertIn(key, spec, f"{name} missing {key}")
    
    def test_no_undefined_risk_structures(self):
        """Catalog should not contain undefined risk structures."""
        forbidden_names = ["Naked Call", "Naked Put", "Short Straddle", "Short Strangle"]
        
        for name in STRUCTURE_CATALOG.keys():
            self.assertNotIn(name, forbidden_names)


if __name__ == '__main__':
    unittest.main()
