"""
Unit tests for GEX computation engine.

Tests cover:
- Wall detection on synthetic data
- Flip strike detection
- Confidence score bounds
- Missing gamma handling
- Regime classification

All tests use synthetic data - no network required.
"""

import unittest
from datetime import datetime

import numpy as np
import pandas as pd

from src.core.gex import GEXEngine, GEXContext


class TestGEXEngine(unittest.TestCase):
    """Test suite for GEXEngine."""
    
    def setUp(self):
        """Initialize engine with default settings."""
        self.engine = GEXEngine(
            contract_multiplier=100,
            min_gamma_oi_coverage=0.80,
            regime_neutral_threshold=0.10,
            spot_proximity_pct=0.05
        )
        self.spot = 500.0
    
    def _create_synthetic_chain(
        self,
        strikes: list,
        call_gamma: list,
        put_gamma: list,
        call_oi: list,
        put_oi: list
    ) -> pd.DataFrame:
        """Create synthetic options chain for testing."""
        records = []
        
        for i, strike in enumerate(strikes):
            # Call
            records.append({
                "symbol": f"TEST{strike}C",
                "underlying": "TEST",
                "expiration": "2024-12-27",
                "strike": strike,
                "option_type": "call",
                "gamma": call_gamma[i] if i < len(call_gamma) else None,
                "open_interest": call_oi[i] if i < len(call_oi) else 0,
                "delta": 0.5,
                "theta": -0.05,
                "vega": 0.10,
                "iv": 0.25,
                "bid": 2.00,
                "ask": 2.10,
                "mid": 2.05,
                "data_timestamp": datetime.utcnow()
            })
            # Put
            records.append({
                "symbol": f"TEST{strike}P",
                "underlying": "TEST",
                "expiration": "2024-12-27",
                "strike": strike,
                "option_type": "put",
                "gamma": put_gamma[i] if i < len(put_gamma) else None,
                "open_interest": put_oi[i] if i < len(put_oi) else 0,
                "delta": -0.5,
                "theta": -0.05,
                "vega": 0.10,
                "iv": 0.25,
                "bid": 2.00,
                "ask": 2.10,
                "mid": 2.05,
                "data_timestamp": datetime.utcnow()
            })
        
        return pd.DataFrame(records)
    
    def test_call_wall_detection(self):
        """Test that call wall is correctly identified as max call GEX."""
        strikes = [480, 490, 500, 510, 520]
        # 510 should be call wall (highest gamma * OI for calls)
        call_gamma = [0.01, 0.02, 0.03, 0.05, 0.02]
        call_oi = [1000, 2000, 3000, 5000, 1000]
        put_gamma = [0.01, 0.01, 0.01, 0.01, 0.01]
        put_oi = [500, 500, 500, 500, 500]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        call_wall = self.engine.find_call_wall(strike_df)
        
        self.assertEqual(call_wall, 510.0)
    
    def test_put_wall_detection(self):
        """Test that put wall is correctly identified as max absolute put GEX."""
        strikes = [480, 490, 500, 510, 520]
        call_gamma = [0.01, 0.01, 0.01, 0.01, 0.01]
        call_oi = [500, 500, 500, 500, 500]
        # 490 should be put wall (highest gamma * OI for puts)
        put_gamma = [0.02, 0.06, 0.03, 0.01, 0.01]
        put_oi = [2000, 8000, 2000, 1000, 500]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        put_wall = self.engine.find_put_wall(strike_df)
        
        self.assertEqual(put_wall, 490.0)
    
    def test_flip_strike_zero_crossing(self):
        """Test flip strike detection when net GEX crosses zero."""
        strikes = [480, 490, 500, 510, 520]
        # Create scenario where net GEX crosses zero around 500
        # Below 500: put-heavy (negative net GEX)
        # Above 500: call-heavy (positive net GEX)
        call_gamma = [0.01, 0.02, 0.03, 0.05, 0.05]
        call_oi = [500, 1000, 2000, 5000, 5000]
        put_gamma = [0.05, 0.05, 0.03, 0.02, 0.01]
        put_oi = [5000, 5000, 2000, 1000, 500]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        flip_strike, method = self.engine.find_flip_strike(strike_df, self.spot)
        
        self.assertIsNotNone(flip_strike)
        # Should be between 490 and 510 where crossing happens
        self.assertGreaterEqual(flip_strike, 490)
        self.assertLessEqual(flip_strike, 510)
    
    def test_flip_strike_nearest_zero(self):
        """Test flip strike fallback when no zero crossing exists."""
        strikes = [480, 490, 500, 510, 520]
        # All positive net GEX (no crossing)
        call_gamma = [0.05, 0.05, 0.05, 0.05, 0.05]
        call_oi = [5000, 5000, 5000, 5000, 5000]
        put_gamma = [0.01, 0.01, 0.01, 0.01, 0.01]
        put_oi = [500, 500, 500, 500, 500]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        flip_strike, method = self.engine.find_flip_strike(strike_df, self.spot)
        
        self.assertIsNotNone(flip_strike)
        self.assertEqual(method, "nearest_zero")
    
    def test_confidence_score_bounds(self):
        """Test that confidence score is always between 0 and 1."""
        strikes = [480, 490, 500, 510, 520]
        call_gamma = [0.03, 0.03, 0.03, 0.03, 0.03]
        put_gamma = [0.03, 0.03, 0.03, 0.03, 0.03]
        call_oi = [1000, 1000, 1000, 1000, 1000]
        put_oi = [1000, 1000, 1000, 1000, 1000]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        score, components = self.engine.compute_confidence(df, strike_df, self.spot)
        
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)
        
        for comp_name, comp_val in components.items():
            self.assertGreaterEqual(comp_val, 0.0, f"{comp_name} below 0")
            self.assertLessEqual(comp_val, 1.0, f"{comp_name} above 1")
    
    def test_missing_gamma_handling(self):
        """Test that missing gamma values are handled gracefully."""
        strikes = [480, 490, 500, 510, 520]
        # Some gamma values are None
        call_gamma = [0.03, None, 0.03, None, 0.03]
        put_gamma = [None, 0.03, None, 0.03, None]
        call_oi = [1000, 1000, 1000, 1000, 1000]
        put_oi = [1000, 1000, 1000, 1000, 1000]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        
        # Should not raise exception
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        self.assertEqual(len(strike_df), 5)
        # Check that some GEX values are computed (non-NaN rows contribute)
        self.assertGreater(strike_df["call_gex"].abs().sum(), 0)
    
    def test_regime_long_gamma(self):
        """Test regime classification for Long Gamma scenario."""
        strikes = [480, 490, 500, 510, 520]
        # Dominant call gamma = positive net GEX = Long Gamma
        call_gamma = [0.05, 0.05, 0.05, 0.05, 0.05]
        call_oi = [5000, 5000, 5000, 5000, 5000]
        put_gamma = [0.01, 0.01, 0.01, 0.01, 0.01]
        put_oi = [500, 500, 500, 500, 500]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        net_gex = strike_df["net_gex"].sum()
        regime, confidence = self.engine.classify_regime(net_gex, strike_df, 1.0)
        
        self.assertEqual(regime, "Long Gamma")
    
    def test_regime_short_gamma(self):
        """Test regime classification for Short Gamma scenario."""
        strikes = [480, 490, 500, 510, 520]
        # Dominant put gamma = negative net GEX = Short Gamma
        call_gamma = [0.01, 0.01, 0.01, 0.01, 0.01]
        call_oi = [500, 500, 500, 500, 500]
        put_gamma = [0.05, 0.05, 0.05, 0.05, 0.05]
        put_oi = [5000, 5000, 5000, 5000, 5000]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        net_gex = strike_df["net_gex"].sum()
        regime, confidence = self.engine.classify_regime(net_gex, strike_df, 1.0)
        
        self.assertEqual(regime, "Short Gamma")
    
    def test_regime_unknown_low_coverage(self):
        """Test regime returns UNKNOWN when gamma coverage is too low."""
        strikes = [480, 490, 500, 510, 520]
        call_gamma = [0.03, 0.03, 0.03, 0.03, 0.03]
        put_gamma = [0.03, 0.03, 0.03, 0.03, 0.03]
        call_oi = [1000, 1000, 1000, 1000, 1000]
        put_oi = [1000, 1000, 1000, 1000, 1000]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        net_gex = strike_df["net_gex"].sum()
        # Pass very low gamma coverage
        regime, confidence = self.engine.classify_regime(net_gex, strike_df, 0.50)
        
        self.assertEqual(regime, "UNKNOWN")
    
    def test_full_analysis_pipeline(self):
        """Test complete analyze() pipeline produces valid output."""
        strikes = [480, 490, 500, 510, 520]
        call_gamma = [0.02, 0.03, 0.04, 0.03, 0.02]
        put_gamma = [0.02, 0.03, 0.04, 0.03, 0.02]
        call_oi = [1000, 2000, 3000, 2000, 1000]
        put_oi = [1000, 2000, 3000, 2000, 1000]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        
        strike_df, context = self.engine.analyze(
            df=df,
            spot=self.spot,
            symbol="TEST",
            expiration="2024-12-27",
            data_timestamp=datetime.utcnow()
        )
        
        # Verify output types
        self.assertIsInstance(strike_df, pd.DataFrame)
        self.assertIsInstance(context, GEXContext)
        
        # Verify context fields populated
        self.assertEqual(context.symbol, "TEST")
        self.assertEqual(context.spot, self.spot)
        self.assertIsNotNone(context.net_gex_total)
        self.assertIn(context.regime, ["Long Gamma", "Short Gamma", "Neutral", "UNKNOWN"])
        self.assertGreaterEqual(context.confidence_score, 0)
        self.assertLessEqual(context.confidence_score, 1)
    
    def test_gex_formula_values(self):
        """Verify GEX formula produces expected values."""
        strikes = [500]
        call_gamma = [0.01]  # gamma per share
        put_gamma = [0.01]
        call_oi = [1000]  # contracts
        put_oi = [1000]
        
        df = self._create_synthetic_chain(strikes, call_gamma, put_gamma, call_oi, put_oi)
        strike_df = self.engine.compute_strike_gex(df, self.spot)
        
        # Expected: gamma * S^2 * multiplier * OI
        # Call: 0.01 * 500^2 * 100 * 1000 = 250,000,000
        # Put: -0.01 * 500^2 * 100 * 1000 = -250,000,000
        expected_call_gex = 0.01 * (500 ** 2) * 100 * 1000
        expected_put_gex = -0.01 * (500 ** 2) * 100 * 1000
        
        self.assertAlmostEqual(
            strike_df.loc[0, "call_gex"], 
            expected_call_gex, 
            places=0
        )
        self.assertAlmostEqual(
            strike_df.loc[0, "put_gex"], 
            expected_put_gex, 
            places=0
        )
    
    def test_empty_dataframe_handling(self):
        """Test that empty DataFrame raises appropriate error."""
        df = pd.DataFrame()
        
        with self.assertRaises(ValueError):
            self.engine.analyze(
                df=df,
                spot=self.spot,
                symbol="TEST",
                expiration="2024-12-27"
            )


class TestGEXContext(unittest.TestCase):
    """Test suite for GEXContext dataclass."""
    
    def test_to_dict_serialization(self):
        """Test that GEXContext serializes to dict correctly."""
        context = GEXContext(
            symbol="TEST",
            expiration="2024-12-27",
            spot=500.0,
            asof_timestamp=datetime.utcnow(),
            data_timestamp=datetime.utcnow(),
            data_age_seconds=5.0,
            net_gex_total=1000000,
            call_gex_total=2000000,
            put_gex_total=-1000000,
            regime="Long Gamma",
            regime_confidence="High",
            call_wall_strike=510.0,
            put_wall_strike=490.0,
            flip_strike=500.0,
            flip_method="zero_crossing",
            confidence_score=0.85,
            confidence_components={"gamma_coverage": 0.95},
            total_contracts=100,
            gamma_coverage_pct=0.95,
            oi_weighted_gamma_coverage_pct=0.92,
            warnings=[]
        )
        
        result = context.to_dict()
        
        self.assertIsInstance(result, dict)
        self.assertEqual(result["symbol"], "TEST")
        self.assertEqual(result["regime"], "Long Gamma")
        self.assertEqual(result["call_wall_strike"], 510.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
