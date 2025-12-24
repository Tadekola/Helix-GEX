"""
Validation script for Phase 4.1: Hardened Structure Advisory Engine.

Runs the full pipeline:
1. Tradier Data Fetch (Phase 1)
2. GEX Analysis (Phase 2)
3. Eligibility Check (Phase 3)
4. Structure Advisory with Readiness Gate (Phase 4.1)

Supports:
- IV source traceability
- Per-structure rejection explanations
- Advisory readiness gate
- Hypothetical mode (--hypothetical flag)
"""

import sys
import os
import argparse
import logging
from datetime import datetime, timedelta

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.data.tradier import TradierClient, setup_logging
from src.core.gex import GEXEngine
from src.core.eligibility import EligibilityEngine, EligibilityDecision
from src.core.structure_advisory import (
    StructureAdvisoryEngine, 
    format_advisory_report,
    build_volatility_context
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Validate Phase 4.1 Structure Advisory Engine"
    )
    parser.add_argument(
        "--hypothetical",
        action="store_true",
        help="Enable hypothetical mode to show what would be recommended if eligible"
    )
    parser.add_argument(
        "--symbol",
        type=str,
        default="SPY",
        help="Symbol to analyze (default: SPY)"
    )
    return parser.parse_args()


def main():
    args = parse_args()
    setup_logging(level=logging.INFO)
    logger = logging.getLogger(__name__)
    
    SYMBOL = args.symbol
    HYPOTHETICAL_MODE = args.hypothetical
    
    try:
        # 1. Initialize Engines
        client = TradierClient()
        gex_engine = GEXEngine()
        eligibility_engine = EligibilityEngine()
        advisory_engine = StructureAdvisoryEngine()
        
        logger.info(f"Starting Phase 4.1 validation for {SYMBOL}...")
        if HYPOTHETICAL_MODE:
            logger.info("HYPOTHETICAL MODE ENABLED")
        
        # 2. Fetch Data (Phase 1)
        expirations = client.get_option_expirations(SYMBOL)
        selected_exp = expirations[0]
        for exp in expirations[:5]:
            exp_date = datetime.strptime(exp, "%Y-%m-%d").date()
            days_out = (exp_date - datetime.now().date()).days
            if 2 <= days_out <= 7:
                selected_exp = exp
                break
        
        logger.info(f"Selected Expiration: {selected_exp}")
        
        # Fetch Quote and Chain
        quote, chain = client.get_full_option_chain(SYMBOL, selected_exp)
        
        if chain.empty:
            logger.error("No option chain retrieved.")
            return
        
        # 3. Run GEX Analysis (Phase 2)
        strike_df, gex_context = gex_engine.analyze(
            df=chain,
            spot=quote.last,
            symbol=SYMBOL,
            expiration=selected_exp,
            data_timestamp=quote.data_timestamp
        )
        
        print("\n" + "=" * 75)
        print(" PHASE 2: GEX CONTEXT SUMMARY")
        print("=" * 75)
        print(f"  Symbol:          {gex_context.symbol}")
        print(f"  Spot:            ${gex_context.spot:.2f}")
        print(f"  Regime:          {gex_context.regime}")
        print(f"  Confidence:      {gex_context.confidence_score:.2f}")
        print(f"  Call Wall:       {gex_context.call_wall_strike}")
        print(f"  Put Wall:        {gex_context.put_wall_strike}")
        print(f"  Flip Strike:     {gex_context.flip_strike}")
        print(f"  Data Age:        {gex_context.data_age_seconds:.0f}s")
        if gex_context.warnings:
            print(f"  Warnings:        {len(gex_context.warnings)}")
            for w in gex_context.warnings[:3]:
                print(f"    - {w}")
        
        # 4. Run Eligibility Check (Phase 3)
        manual_events = [
            {"name": "FOMC Meeting", "time": datetime.utcnow() + timedelta(days=5)}
        ]
        
        eligibility = eligibility_engine.evaluate(
            gex_context=gex_context,
            quote=quote,
            option_chain=chain,
            current_time=datetime.utcnow(),
            manual_events=manual_events
        )
        
        print("\n" + "=" * 75)
        print(" PHASE 3: ELIGIBILITY DECISION")
        print("=" * 75)
        print(f"  Status:          {eligibility.eligibility_status}")
        print(f"  Passed Gates:    {', '.join(eligibility.passed_gates)}")
        print(f"  Failed Gates:    {', '.join(eligibility.failed_gates) or 'None'}")
        
        # 5. Extract ATM IV with source traceability
        spot = quote.last
        atm_options = chain.iloc[(chain['strike'] - spot).abs().argsort()[:4]]
        atm_iv = atm_options['iv'].mean()
        
        # Determine IV source based on data availability
        iv_source = "tradier.greeks.mid_iv"
        if atm_options['iv'].isna().any():
            iv_source = "tradier.greeks.mid_iv (partial)"
        if atm_options['iv'].isna().all():
            iv_source = "fallback_estimate"
            atm_iv = 0.20  # Fallback
        
        # Build volatility context for display
        vol_context = build_volatility_context(atm_iv, iv_source, iv_percentile=None)
        
        print("\n" + "=" * 75)
        print(" IV TRACEABILITY")
        print("=" * 75)
        print(f"  IV Value:        {vol_context.iv_value:.2%}")
        print(f"  IV Source:       {vol_context.iv_source}")
        print(f"  IV Method:       {vol_context.iv_method}")
        print(f"  IV Label:        {vol_context.iv_label.value}")
        print(f"  IV Confidence:   {vol_context.iv_confidence.value}")
        
        # 6. Run Structure Advisory (Phase 4.1)
        print("\n" + "=" * 75)
        print(" PHASE 4.1: STRUCTURE ADVISORY")
        print("=" * 75)
        
        advisory = advisory_engine.advise(
            eligibility=eligibility,
            gex_context=gex_context,
            iv=atm_iv,
            iv_source=iv_source,
            iv_percentile=None,
            hypothetical=False
        )
        
        print(format_advisory_report(advisory))
        
        # 7. Hypothetical Mode (if enabled and not already ready)
        if HYPOTHETICAL_MODE and not advisory.advisory_ready:
            print("\n" + "!" * 75)
            print(" [HYPOTHETICAL MODE] - NOT FOR LIVE TRADING")
            print("!" * 75)
            
            # Create mock eligible decision
            mock_eligible = EligibilityDecision(
                symbol=SYMBOL,
                timestamp=datetime.utcnow(),
                eligibility_status="ELIGIBLE",
                failed_gates=[],
                passed_gates=["Data Integrity", "Time of Day", "Distance to Wall", 
                             "Volatility Regime", "Event Risk", "Liquidity"],
                risk_summary=eligibility.risk_summary,
                warnings=[]
            )
            
            hypothetical = advisory_engine.advise(
                eligibility=mock_eligible,
                gex_context=gex_context,
                iv=atm_iv,
                iv_source=iv_source,
                iv_percentile=None,
                hypothetical=True
            )
            
            print(format_advisory_report(hypothetical))

    except Exception as e:
        logger.error(f"Validation failed: {e}", exc_info=True)


if __name__ == "__main__":
    main()
