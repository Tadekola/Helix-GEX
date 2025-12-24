class StrategyBuilder:
    """
    Alpha Strategy Engine:
    Combines GEX (Micro-Structure) + Technicals (Trend) + Volatility (Macro)
    to generate professional-grade trade signals for Monthly and Weekly cycles.
    """

    @staticmethod
    def get_smart_width(spot_price):
        """
        Determines optimal spread width based on stock price to ensure
        capital efficiency and reasonable R:R.
        """
        if spot_price > 500: return 10
        if spot_price > 200: return 5
        return 2.5

    @staticmethod
    def _calculate_confidence(alpha_context, gex_analysis, strategy_bias):
        """
        Calculates a Confidence Score (0-100) for the trade setup.
        Returns: (score, rating)
        """
        score = 50 # Base Score
        
        # 1. Trend Alignment
        trend = alpha_context['trend']
        if strategy_bias == trend:
            score += 20
        elif strategy_bias == "Neutral" and trend == "Neutral":
            score += 20
        elif strategy_bias == "Neutral" and trend != "Neutral":
            score += 5 # Neutral in trend is okay but not optimal
        elif strategy_bias == "Volatile": # For Straddles
            score += 10
        else:
            score -= 10 # Fighting the trend
            
        # 2. Volatility Clarity
        # Extreme vol (High or Low) gives better edge than "Normal"
        vol_rank = alpha_context.get('vol_rank', 50)
        if vol_rank > 70 or vol_rank < 30:
            score += 15
        elif vol_rank > 40 and vol_rank < 60:
            score -= 5 # Muddy water
            
        # 3. GEX Alignment
        net_gex = gex_analysis['net_gex']
        # If Bullish and Net GEX > 0 (Supportive): Good
        # If Bearish and Net GEX < 0 (Accelerant): Good
        if strategy_bias == "Bullish" and net_gex > 0:
            score += 15
        elif strategy_bias == "Bearish" and net_gex < 0:
            score += 15
        elif strategy_bias == "Neutral" and net_gex > 0:
            score += 15 # Pinning helps neutral
        elif strategy_bias == "Volatile" and net_gex < 0:
            score += 15 # Instability helps straddles
            
        # Cap
        score = min(100, max(0, score))
        
        # Rating
        if score >= 80: rating = "Excellent"
        elif score >= 65: rating = "Good"
        elif score >= 50: rating = "Fair"
        else: rating = "Poor"
        
        return score, rating

    @staticmethod
    def generate_signals(ticker, spot_price, gex_analysis, chain_df, alpha_context):
        strategies = []
        
        # Context
        trend = alpha_context['trend']
        vol_regime = alpha_context['vol_regime']
        net_gex = gex_analysis['net_gex']
        expiry = chain_df['expirationDate'].iloc[0] if not chain_df.empty else "N/A"
        
        # Smart Width
        width = StrategyBuilder.get_smart_width(spot_price)
        
        # Determine Cycle Type (Weekly vs Monthly)
        from datetime import datetime
        try:
            dte = (datetime.strptime(expiry, "%Y-%m-%d") - datetime.now()).days
        except:
            dte = 7
            
        is_monthly = dte > 20
        
        # ==========================================
        # 1. MONTHLY CYCLE (Core Positions)
        # Focus: Trend Following & Vega Management
        # ==========================================
        if is_monthly:
            
            # A. BULLISH TREND
            if trend == "Bullish":
                if "Low" in vol_regime:
                    # Buy Calls (Cheap Vol) -> Debit Spread
                    # Buy ATM / Sell OTM (Defined Risk, High Delta)
                    long_strike = round(spot_price)
                    short_strike = long_strike + width
                    
                    strategies.append({
                        "type": "Bull Call Spread (Trend)",
                        "rank": 1,
                        "bias": "Bullish",
                        "setup": f"Trend is Bullish & Vol is Low. Buying ATM Vertical.",
                        "justification": "Low Volatility makes option premiums cheap. A Debit Spread allows us to rent upside exposure for a low cost, capitalizing on the strong trend without overpaying for Vega.",
                        "legs": [
                            f"Buy {long_strike} Call (Exp: {expiry})",
                            f"Sell {short_strike} Call (Exp: {expiry})"
                        ],
                        "pop": "50%", 
                        "cost_type": "Debit",
                        "target": "Trend Continuation"
                    })

                    # Expert: Long Call Diagonal (PMCC)
                    # Buy Long Term ITM / Sell Short Term OTM
                    strategies.append({
                        "type": "Long Call Diagonal (Expert)",
                        "rank": 2,
                        "bias": "Bullish",
                        "setup": "Low Vol Trend. Leverages time decay differential.",
                        "justification": "Expert Play: We buy a deep ITM call in the BACK month (proxy for stock) and sell an OTM call in the FRONT month. This reduces cost basis while giving us long deltas.",
                        "legs": [
                            f"Buy {round(spot_price * 0.90)} Call (Exp: Next Month+)",
                            f"Sell {short_strike} Call (Exp: {expiry})"
                        ],
                        "pop": "60%",
                        "cost_type": "Debit",
                        "target": "Trend + Theta"
                    })

                else:
                    # Sell Puts (Expensive Vol) -> Credit Spread
                    # Sell OTM Put (Support) / Buy Wing
                    short_strike = round(spot_price * 0.96) # 4% OTM
                    long_strike = short_strike - width
                    
                    strategies.append({
                        "type": "Bull Put Spread (Income)",
                        "rank": 1,
                        "bias": "Bullish",
                        "setup": f"Trend is Bullish but Vol is High. Selling OTM Puts.",
                        "justification": "High Volatility has inflated option prices. Instead of buying expensive calls, we sell expensive puts. We profit if the stock stays flat or goes up, using the high premium as a buffer.",
                        "legs": [
                            f"Sell {short_strike} Put (Exp: {expiry})",
                            f"Buy {long_strike} Put (Exp: {expiry})"
                        ],
                        "pop": "70%", 
                        "cost_type": "Credit",
                        "target": "Expiry/Decay"
                    })

                    # Expert: Broken Wing Butterfly (The "Sniper")
                    # Structure: Buy 1 ATM Call / Sell 2 OTM Calls / Buy 1 Far OTM Call
                    # We widen the outer wing to make this trade near zero cost.
                    wing_width = width * 2
                    body_strike = long_strike + wing_width
                    wing_strike = body_strike + wing_width + (width) # Broken (Wider)
                    
                    strategies.append({
                        "type": "Broken Wing Call Fly (Expert)",
                        "rank": 2,
                        "bias": "Bullish",
                        "setup": "High Vol Directional. Zero Cost Shot.",
                        "justification": "Expert Play: We modify a standard Butterfly by widening the upper wing. This allows us to enter for Zero Cost or a small Credit. If the stock crashes, we lose nothing. If it rallies to our shorts, we win big.",
                        "legs": [
                            f"Buy 1x {long_strike} Call",
                            f"Sell 2x {body_strike} Call",
                            f"Buy 1x {wing_strike} Call"
                        ],
                        "pop": "60%",
                        "cost_type": "Zero/Credit",
                        "target": f"Pin {body_strike}"
                    })
                    
                    # Expert: Risk Reversal (Synthetic Long)
                    strategies.append({
                        "type": "Bull Risk Reversal (Institutional)",
                        "rank": 3,
                        "bias": "Bullish",
                        "setup": "Bullish Trend. Willing to buy stock.",
                        "justification": "Expert Play: We sell an OTM Put to finance the purchase of an OTM Call. This creates a 'free' look at the upside. Pure delta play financed by volatility.",
                        "legs": [
                            f"Sell {round(spot_price * 0.95)} Put",
                            f"Buy {round(spot_price * 1.05)} Call"
                        ],
                        "pop": "50%",
                        "cost_type": "Zero Cost",
                        "target": "Trend Run"
                    })

            # B. BEARISH TREND
            elif trend == "Bearish":
                if "Low" in vol_regime:
                    # Buy Puts -> Debit Spread
                    long_strike = round(spot_price)
                    short_strike = long_strike - width
                    
                    strategies.append({
                        "type": "Bear Put Spread (Trend)",
                        "rank": 1,
                        "bias": "Bearish",
                        "setup": f"Trend is Bearish & Vol is Cheap. Buying ATM Puts.",
                        "justification": "Volatility is cheap, making put options affordable. We enter a defined-risk debit spread to profit from the downtrend without being crushed if volatility expands.",
                        "legs": [
                            f"Buy {long_strike} Put (Exp: {expiry})",
                            f"Sell {short_strike} Put (Exp: {expiry})"
                        ],
                        "pop": "50%", 
                        "cost_type": "Debit",
                        "target": "Trend Continuation"
                    })

                    # Expert: Long Put Diagonal
                    strategies.append({
                        "type": "Long Put Diagonal (Expert)",
                        "rank": 2,
                        "bias": "Bearish",
                        "setup": "Low Vol Bear Trend.",
                        "justification": "Expert Play: Buy Deep ITM Put in Back Month, Sell OTM Put in Front Month. Profiting from directional move + theta decay on the short leg.",
                        "legs": [
                            f"Buy {round(spot_price * 1.10)} Put (Exp: Next Month+)",
                            f"Sell {short_strike} Put (Exp: {expiry})"
                        ],
                        "pop": "60%",
                        "cost_type": "Debit",
                        "target": "Trend + Theta"
                    })

                else:
                    # Sell Calls -> Credit Spread
                    short_strike = round(spot_price * 1.04) # 4% OTM
                    long_strike = short_strike + width
                    
                    strategies.append({
                        "type": "Bear Call Spread (Income)",
                        "rank": 1,
                        "bias": "Bearish",
                        "setup": f"Trend is Bearish & Vol is High. Selling OTM Calls.",
                        "justification": "Premiums are rich due to high volatility. We sell call spreads to collect this income. As long as the stock doesn't rally aggressively, we keep the full credit.",
                        "legs": [
                            f"Sell {short_strike} Call (Exp: {expiry})",
                            f"Buy {long_strike} Call (Exp: {expiry})"
                        ],
                        "pop": "70%", 
                        "cost_type": "Credit",
                        "target": "Expiry/Decay"
                    })
                    
                    # Expert: Broken Wing Put Fly (The "Sniper")
                    wing_width = width * 2
                    body_strike = short_strike - wing_width
                    wing_strike = body_strike - wing_width - width # Broken (Wider)
                    
                    strategies.append({
                        "type": "Broken Wing Put Fly (Expert)",
                        "rank": 2,
                        "bias": "Bearish",
                        "setup": "High Vol Crash Protection. Zero Cost.",
                        "justification": "Expert Play: A Put Butterfly with a wider lower wing. We enter for Zero Cost. If the market crashes to our short strikes, we make max profit. If it rallies, we lose nothing.",
                        "legs": [
                            f"Buy 1x {short_strike} Put",
                            f"Sell 2x {body_strike} Put",
                            f"Buy 1x {wing_strike} Put"
                        ],
                        "pop": "60%",
                        "cost_type": "Zero/Credit",
                        "target": f"Pin {body_strike}"
                    })

                    # Expert: Bear Risk Reversal
                    strategies.append({
                        "type": "Bear Risk Reversal (Institutional)",
                        "rank": 3,
                        "bias": "Bearish",
                        "setup": "Bearish Trend. Hedging.",
                        "justification": "Expert Play: Sell OTM Call to finance OTM Put. Free downside protection funded by the bulls.",
                        "legs": [
                            f"Sell {round(spot_price * 1.05)} Call",
                            f"Buy {round(spot_price * 0.95)} Put"
                        ],
                        "pop": "50%",
                        "cost_type": "Zero Cost",
                        "target": "Crash"
                    })

            # C. NEUTRAL TREND
            else:
                if "High" in vol_regime:
                    # Iron Condor
                    # Wings adjusted for efficiency
                    put_short = round(spot_price * 0.96)
                    put_long = put_short - width
                    call_short = round(spot_price * 1.04)
                    call_long = call_short + width
                    
                    strategies.append({
                        "type": "Iron Condor (Monthly Income)",
                        "rank": 1,
                        "bias": "Neutral",
                        "setup": f"Rangebound & High Vol. Collecting Theta.",
                        "justification": "The market has no clear direction, and options are expensive. We sell both sides (Calls and Puts) to surround the price. We profit from time decay (Theta) as long as the price stays within the range.",
                        "legs": [
                            f"Sell {put_short} Put (Exp: {expiry})",
                            f"Buy {put_long} Put (Exp: {expiry})",
                            f"Sell {call_short} Call (Exp: {expiry})",
                            f"Buy {call_long} Call (Exp: {expiry})"
                        ],
                        "pop": "65-75%",
                        "cost_type": "Credit",
                        "target": "Expiry"
                    })

                    # Expert: Iron Butterfly
                    strategies.append({
                        "type": "Iron Butterfly (Expert)",
                        "rank": 2,
                        "bias": "Neutral",
                        "setup": "High Vol Pin. Maximum Credit.",
                        "justification": "Expert Play: Similar to Iron Condor but we sell the ATM Straddle to collect massive premium. Breakevens are tighter, but profit potential is higher. Best if you expect the price to STICK to the current level.",
                        "legs": [
                            f"Sell {round(spot_price)} Put (Exp: {expiry})",
                            f"Buy {round(spot_price) - width*2} Put (Exp: {expiry})",
                            f"Sell {round(spot_price)} Call (Exp: {expiry})",
                            f"Buy {round(spot_price) + width*2} Call (Exp: {expiry})"
                        ],
                        "pop": "50%",
                        "cost_type": "Credit",
                        "target": "Pin ATM"
                    })

                else:
                    # Calendar (Long Vega)
                    strategies.append({
                        "type": "Calendar Spread (Low Vol)",
                        "rank": 1,
                        "bias": "Neutral",
                        "setup": f"Vol is too low to sell. Betting on Vol Expansion.",
                        "justification": "Volatility is at rock bottom and likely to rise. We buy a longer-term option and sell a shorter-term one. If Volatility explodes, our long position gains value faster than the short.",
                        "legs": [
                            f"Sell {round(spot_price)} Call (Exp: {expiry})",
                            f"Buy {round(spot_price)} Call (Next Month)"
                        ],
                        "pop": "55%",
                        "cost_type": "Debit",
                        "target": "Vol Expansion"
                    })

        # ==========================================
        # 2. WEEKLY CYCLE (Tactical / Gamma)
        # Focus: Walls & Pinning
        # ==========================================
        else:
            call_wall = gex_analysis['call_wall']
            put_wall = gex_analysis['put_wall']
            
            # If Net GEX is Positive -> Iron Condor (Pin)
            if net_gex > 0:
                 # Smart Strike Logic for Weekly
                put_short = put_wall
                if (spot_price - put_wall)/spot_price > 0.03: put_short = round(spot_price * 0.97)
                
                call_short = call_wall
                if (call_wall - spot_price)/spot_price > 0.03: call_short = round(spot_price * 1.03)
                
                # Use Smart Width for Wings
                put_long = put_short - width
                call_long = call_short + width
                
                strategies.append({
                    "type": "Weekly Iron Condor (Gamma Pin)",
                    "rank": 1,
                    "bias": "Neutral",
                    "setup": f"Weekly GEX is Positive. Expect pinning between {put_wall} and {call_wall}.",
                    "justification": f"The market is in a 'Long Gamma' regime, meaning dealers are actively suppressing volatility. The massive Open Interest at {put_wall} and {call_wall} acts as a magnet, likely pinning the price for a theta burn.",
                    "legs": [
                        f"Sell {put_short} Put (Exp: {expiry})",
                        f"Buy {put_long} Put (Exp: {expiry})",
                        f"Sell {call_short} Call (Exp: {expiry})",
                        f"Buy {call_long} Call (Exp: {expiry})"
                    ],
                    "pop": "70%",
                    "cost_type": "Credit",
                    "target": "Friday Close"
                })
            
            # If Net GEX is Negative -> Gamma Scalp
            else:
                strategies.append({
                    "type": "Long Straddle (Weekly Vol)",
                    "rank": 1,
                    "bias": "Volatile",
                    "setup": "Negative Gamma Regime. Expect acceleration/breakout.",
                    "justification": "The market is in a 'Short Gamma' regime. Dealers are hedging by trading WITH the trend, which accelerates moves. Stability is gone; we buy a straddle to profit from a violent move in EITHER direction.",
                    "legs": [
                        f"Buy {round(spot_price)} Straddle (Exp: {expiry})"
                    ],
                    "pop": "40%",
                    "cost_type": "Debit",
                    "target": "Big Move"
                })

        # Score Calculation
        for strat in strategies:
            score, rating = StrategyBuilder._calculate_confidence(alpha_context, gex_analysis, strat['bias'])
            strat['confidence_score'] = score
            strat['rating'] = rating
            
        return strategies
