class GammaEngine:
    """
    Computes GEX (Gamma Exposure) profiles and identifies market regimes.
    """
    
    @staticmethod
    def compute_gex(chain_df):
        """
        Takes a dataframe with 'gamma', 'openInterest', 'optionType', 'strike', 'spotPrice'.
        Returns the dataframe with a 'GEX' column.
        """
        if chain_df is None or chain_df.empty:
            return None
        
        # Check for missing OI data (common yfinance issue outside market hours)
        total_oi = chain_df['openInterest'].sum()
        if total_oi == 0:
            print("WARNING: Open Interest is 0 - GEX will be blank. "
                  "yfinance may not have OI data outside market hours.")
            
        # GEX Formula: Gamma * OI * 100 * Spot * (+1 for Call, -1 for Put)
        # Note: Some models don't multiply by Spot, but Spot-weighted GEX is standard for dollar-notional impact.
        
        chain_df['GEX'] = chain_df['gamma'] * chain_df['openInterest'] * 100 * chain_df['spotPrice']
        
        # Apply Sign
        chain_df.loc[chain_df['optionType'] == 'put', 'GEX'] *= -1
        
        return chain_df

    @staticmethod
    def analyze_gex_profile(chain_df):
        """
        Aggregates GEX by strike and identifies key levels.
        """
        if chain_df is None: return None
        
        # Group by Strike
        gex_by_strike = chain_df.groupby('strike')['GEX'].sum().sort_index()
        
        # Key Levels
        call_wall_strike = chain_df[chain_df['optionType'] == 'call'].groupby('strike')['openInterest'].sum().idxmax()
        put_wall_strike = chain_df[chain_df['optionType'] == 'put'].groupby('strike')['openInterest'].sum().idxmax()
        
        # Largest GEX Bars
        max_gex_strike = gex_by_strike.idxmax() # Top Resistance (usually)
        min_gex_strike = gex_by_strike.idxmin() # Top Support (usually) or Acceleration Zone
        
        # Net GEX
        net_gex = gex_by_strike.sum()
        
        # Flip Point (Zero Gamma)
        # Find where cumulative GEX crosses zero? 
        # Or simply the strike where GEX flips from neg to pos?
        # A better Flip approximation: 
        # Iterate strikes, find where the 'Net GEX' sign changes?
        # Actually, 'Flip' usually refers to the spot price level where Net Gamma changes sign.
        # We can approximate this by finding the strike where the local GEX summation shifts.
        # For simplicity in this script, we'll report the "Zero GEX Level" if it exists between spot range.
        
        return {
            "net_gex": net_gex,
            "max_gex_strike": max_gex_strike, # Resistance
            "min_gex_strike": min_gex_strike, # Volatility Magnet
            "call_wall": call_wall_strike,
            "put_wall": put_wall_strike,
            "regime": "Low Volatility (Long Gamma)" if net_gex > 0 else "High Volatility (Short Gamma)",
            "profile": gex_by_strike
        }
