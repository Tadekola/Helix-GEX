import pandas as pd
import numpy as np

class AlphaEngine:
    """
    Analyzes broader market context: Trend, Volatility Regime, and Momentum.
    """
    
    @staticmethod
    def analyze_context(history_df):
        """
        Returns a dict:
        {
            'trend': 'Bullish' | 'Bearish' | 'Neutral',
            'vol_regime': 'High' | 'Low' | 'Normal',
            'rsi': float
        }
        """
        if history_df.empty or len(history_df) < 50:
            return {'trend': 'Neutral', 'vol_regime': 'Normal', 'rsi': 50}
            
        # 1. Trend Analysis (SMA Crossover)
        sma20 = history_df['Close'].rolling(window=20).mean().iloc[-1]
        sma50 = history_df['Close'].rolling(window=50).mean().iloc[-1]
        price = history_df['Close'].iloc[-1]
        
        if price > sma20 and sma20 > sma50:
            trend = "Bullish"
        elif price < sma20 and sma20 < sma50:
            trend = "Bearish"
        else:
            trend = "Neutral"
            
        # 2. Volatility Regime (HV Rank)
        # Calculate Historical Volatility (30-day annualized)
        history_df['log_ret'] = np.log(history_df['Close'] / history_df['Close'].shift(1))
        hv_current = history_df['log_ret'].rolling(window=30).std().iloc[-1] * np.sqrt(252)
        
        # Compare to 1-year HV range
        hv_series = history_df['log_ret'].rolling(window=30).std() * np.sqrt(252)
        hv_min = hv_series.min()
        hv_max = hv_series.max()
        
        # Avoid div by zero
        if hv_max == hv_min:
            vol_rank = 50
        else:
            vol_rank = ((hv_current - hv_min) / (hv_max - hv_min)) * 100
            
        if vol_rank > 70:
            vol_regime = "High (Sell Premium)"
        elif vol_rank < 30:
            vol_regime = "Low (Buy Premium)"
        else:
            vol_regime = "Normal"

        return {
            'trend': trend,
            'vol_regime': vol_regime,
            'vol_rank': vol_rank,
            'sma20': sma20,
            'sma50': sma50
        }
