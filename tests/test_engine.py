import unittest
import sys
import os
import pandas as pd
import numpy as np

# Add src to path
sys.path.append(os.path.join(os.path.dirname(__file__), '../src'))

from core.pricing import BlackScholes
from core.gamma import GammaEngine
from strategy.builder import StrategyBuilder

class TestHelixGEX(unittest.TestCase):

    def test_black_scholes_atm(self):
        """
        Test that ATM options have ~0.50 Delta and valid Gamma.
        """
        S = 100
        K = 100
        T = 30/365 # 30 Days
        r = 0.05
        sigma = 0.20 # 20% IV
        
        d_call = BlackScholes.delta(S, K, T, r, sigma, 'call')
        d_put = BlackScholes.delta(S, K, T, r, sigma, 'put')
        gamma = BlackScholes.gamma(S, K, T, r, sigma)
        
        print(f"\n[BSM Check] ATM Call Delta: {d_call:.4f} (Exp ~0.5)")
        print(f"[BSM Check] ATM Gamma: {gamma:.4f}")
        
        self.assertTrue(0.45 < d_call < 0.65, "ATM Call Delta should be approx 0.5")
        self.assertTrue(-0.65 < d_put < -0.35, "ATM Put Delta should be approx -0.5")
        self.assertTrue(gamma > 0, "Gamma must be positive")

    def test_gex_calculation(self):
        """
        Test GEX calculation logic:
        - Call OI adds Positive GEX
        - Put OI adds Negative GEX
        """
        data = {
            'strike': [100, 100],
            'openInterest': [1000, 1000],
            'optionType': ['call', 'put'],
            'gamma': [0.05, 0.05],
            'spotPrice': [100, 100]
        }
        df = pd.DataFrame(data)
        
        # Run GEX Compute
        res = GammaEngine.compute_gex(df)
        
        call_gex = res.iloc[0]['GEX']
        put_gex = res.iloc[1]['GEX']
        
        print(f"\n[GEX Check] Call GEX: ${call_gex:,.2f} (Expected Positive)")
        print(f"[GEX Check] Put GEX: ${put_gex:,.2f} (Expected Negative)")
        
        self.assertTrue(call_gex > 0, "Call GEX should be positive")
        self.assertTrue(put_gex < 0, "Put GEX should be negative (Short Gamma)")
        
        # Net GEX should be 0 (Symmetric)
        net = res['GEX'].sum()
        self.assertTrue(net == 0, "Symmetric Call/Put OI should result in 0 Net GEX")

    def test_strategy_generation(self):
        """
        Test that the Strategy Engine outputs valid JSON structures.
        """
        # Mock Inputs
        gex_analysis = {
            'call_wall': 110,
            'put_wall': 90,
            'net_gex': 1000000, # Long Gamma
            'regime': 'Long Gamma',
            'max_gex_strike': 110,
            'min_gex_strike': 90
        }
        spot = 100
        
        # Mock Alpha Context
        alpha_context = {
            'trend': 'Neutral',
            'vol_regime': 'Normal',
            'vol_rank': 50
        }
        
        # Mock Chain DF with a Weekly expiration (short term)
        # This forces the "Weekly" logic path in builder.py
        chain_df = pd.DataFrame({
            'expirationDate': ['2025-01-01'], # Date doesn't matter if we don't assert on it, but let's keep it simple
            'strike': [100],
            'optionType': ['call']
        })
        
        strategies = StrategyBuilder.generate_signals('TEST', spot, gex_analysis, chain_df, alpha_context)
        
        print(f"\n[Strategy Check] Generated {len(strategies)} strategies for Long Gamma regime.")
        
        self.assertTrue(len(strategies) > 0, "Should generate at least one strategy")
        
        # In builder.py, "Weekly" logic with Net GEX > 0 produces "Weekly Iron Condor (Gamma Pin)"
        self.assertEqual(strategies[0]['type'], "Weekly Iron Condor (Gamma Pin)", "Long Gamma Weekly should default to Weekly Iron Condor")

if __name__ == '__main__':
    unittest.main()
