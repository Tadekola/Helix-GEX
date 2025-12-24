"""
Validation script for Phase 3: Eligibility Engine.

Runs the full pipeline:
1. Tradier Data Fetch (Real-time)
2. GEX Analysis (Phase 2)
3. Eligibility Check (Phase 3)
"""

import sys
import os
import logging
from datetime import datetime, timedelta

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.data.tradier import TradierClient, setup_logging
from src.core.gex import GEXEngine, format_gex_report
from src.core.eligibility import EligibilityEngine, EligibilityConfig

def main():
    setup_logging(level=logging.INFO)
    logger = logging.getLogger(__name__)
    
    # Configuration
    SYMBOL = "SPY"
    # Try to find a near-term expiration
    target_date = (datetime.now() + timedelta(days=2)).date() 
    
    try:
        # 1. Initialize Clients
        client = TradierClient()
        gex_engine = GEXEngine()
        eligibility_engine = EligibilityEngine()
        
        logger.info(f"Starting validation for {SYMBOL}...")
        
        # 2. Fetch Data
        # Get expirations first to find a valid one
        expirations = client.get_option_expirations(SYMBOL)
        # Pick the nearest expiration at least 1 day out
        selected_exp = expirations[0]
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
        
        # Print GEX Report
        print("\n" + format_gex_report(gex_context))
        
        # 4. Run Eligibility Check (Phase 3)
        # Mock manual events for testing
        manual_events = [
            {"name": "FOMC Meeting", "time": datetime.utcnow() + timedelta(days=5)},
            {"name": "CPI Release", "time": datetime.utcnow() + timedelta(days=10)}
        ]
        
        decision = eligibility_engine.evaluate(
            gex_context=gex_context,
            quote=quote,
            option_chain=chain,
            current_time=datetime.utcnow(),
            manual_events=manual_events
        )
        
        # 5. Print Eligibility Report
        print("\n" + "="*65)
        print(" ELIGIBILITY DECISION REPORT")
        print("="*65)
        print(f"  Status:          {decision.eligibility_status}")
        print(f"  Symbol:          {decision.symbol}")
        print(f"  Timestamp:       {decision.timestamp.strftime('%Y-%m-%d %H:%M:%S')} UTC")
        print("-" * 65)
        
        print(" GATE RESULTS:")
        all_gates = decision.passed_gates + decision.failed_gates
        for gate in sorted(all_gates):
            mark = "✓" if gate in decision.passed_gates else "✗"
            print(f"  {mark} {gate}")
            
        if decision.warnings:
            print("-" * 65)
            print(" WARNINGS / REASONS:")
            for w in decision.warnings:
                print(f"  ! {w}")
                
        print("-" * 65)
        print(" RISK SNAPSHOT:")
        for k, v in decision.risk_summary.items():
            if isinstance(v, dict):
                print(f"  {k}:")
                for sub_k, sub_v in v.items():
                    print(f"    - {sub_k}: {sub_v}")
            else:
                print(f"  {k}: {v}")
        print("="*65 + "\n")

    except Exception as e:
        logger.error(f"Validation failed: {e}", exc_info=True)

if __name__ == "__main__":
    main()
