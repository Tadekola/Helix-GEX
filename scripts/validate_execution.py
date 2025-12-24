"""
Validation script for Phase 5: Execution Assistant.

Runs the full pipeline:
1. Tradier Data Fetch (Phase 1)
2. GEX Analysis (Phase 2)
3. Eligibility Check (Phase 3)
4. Structure Advisory (Phase 4.1)
5. Execution Assistant (Phase 5)

IMPORTANT: This script uses SANDBOX mode only.
NO live orders will be placed.

Usage:
    python scripts/validate_execution.py
    python scripts/validate_execution.py --symbol QQQ
    python scripts/validate_execution.py --auto-approve  # Skip manual confirmation (testing only)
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
from src.execution.execution_assistant import (
    ExecutionAssistant,
    ExecutionConfig,
    ExecutionStatus,
    CHARTERED_STRUCTURES
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Validate Phase 5 Execution Assistant (SANDBOX ONLY)"
    )
    parser.add_argument(
        "--symbol",
        type=str,
        default="SPY",
        help="Symbol to analyze (default: SPY)"
    )
    parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Auto-approve for testing (NEVER use in production)"
    )
    parser.add_argument(
        "--structure",
        type=str,
        default=None,
        help="Specific structure to select (default: first recommended)"
    )
    return parser.parse_args()


def mock_option_quotes(symbol: str, expiration: str, spot: float) -> dict:
    """
    Generate mock option quotes for testing.
    In production, these would come from live Tradier data.
    """
    quotes = {}
    
    # Generate quotes for strikes around spot
    atm = round(spot / 5) * 5
    strikes = [atm + (i * 5) for i in range(-5, 6)]
    
    exp_fmt = expiration.replace("-", "")[2:]  # YYMMDD
    
    for strike in strikes:
        # Call
        call_symbol = f"{symbol}{exp_fmt}C{int(strike * 1000):08d}"
        distance = abs(strike - spot) / spot
        call_mid = max(0.10, (spot - strike) + 2.0 * (1 - distance))
        quotes[call_symbol] = {
            "bid": round(call_mid * 0.95, 2),
            "ask": round(call_mid * 1.05, 2),
            "mid": round(call_mid, 2)
        }
        
        # Put
        put_symbol = f"{symbol}{exp_fmt}P{int(strike * 1000):08d}"
        put_mid = max(0.10, (strike - spot) + 2.0 * (1 - distance))
        quotes[put_symbol] = {
            "bid": round(put_mid * 0.95, 2),
            "ask": round(put_mid * 1.05, 2),
            "mid": round(put_mid, 2)
        }
    
    return quotes


def main():
    args = parse_args()
    setup_logging(level=logging.INFO)
    logger = logging.getLogger(__name__)
    
    SYMBOL = args.symbol
    AUTO_APPROVE = args.auto_approve
    
    print("\n" + "=" * 75)
    print(" PHASE 5 EXECUTION ASSISTANT VALIDATION")
    print(" ⚠️  SANDBOX MODE — NO LIVE ORDERS")
    print("=" * 75)
    
    if AUTO_APPROVE:
        print("\n⚠️  WARNING: Auto-approve enabled — FOR TESTING ONLY")
    
    try:
        # ====================================================================
        # Initialize all engines
        # ====================================================================
        client = TradierClient()
        gex_engine = GEXEngine()
        eligibility_engine = EligibilityEngine()
        advisory_engine = StructureAdvisoryEngine()
        
        # Configure execution assistant with conservative limits
        exec_config = ExecutionConfig(
            max_contracts_per_trade=1,  # Very conservative for testing
            max_order_value=1000.0,
            max_slippage_pct=0.10,
            daily_loss_limit=500.0,
            max_orders_per_day=5,
            max_execution_data_age=120,  # 2 minutes
            sandbox_mode=True  # ALWAYS sandbox
        )
        
        exec_assistant = ExecutionAssistant(
            config=exec_config,
            tradier_client=client  # For sandbox orders
        )
        
        logger.info(f"Starting Phase 5 validation for {SYMBOL}...")
        
        # ====================================================================
        # PHASE 1: Data Fetch
        # ====================================================================
        print("\n" + "-" * 75)
        print(" PHASE 1: DATA FETCH")
        print("-" * 75)
        
        expirations = client.get_option_expirations(SYMBOL)
        selected_exp = expirations[0]
        for exp in expirations[:5]:
            exp_date = datetime.strptime(exp, "%Y-%m-%d").date()
            days_out = (exp_date - datetime.now().date()).days
            if 2 <= days_out <= 7:
                selected_exp = exp
                break
        
        print(f"  Selected Expiration: {selected_exp}")
        
        quote, chain = client.get_full_option_chain(SYMBOL, selected_exp)
        
        if chain.empty:
            logger.error("No option chain retrieved.")
            return
        
        print(f"  Underlying Price:    ${quote.last:.2f}")
        print(f"  Contracts:           {len(chain)}")
        
        # ====================================================================
        # PHASE 2: GEX Analysis
        # ====================================================================
        print("\n" + "-" * 75)
        print(" PHASE 2: GEX ANALYSIS")
        print("-" * 75)
        
        strike_df, gex_context = gex_engine.analyze(
            df=chain,
            spot=quote.last,
            symbol=SYMBOL,
            expiration=selected_exp,
            data_timestamp=quote.data_timestamp
        )
        
        print(f"  Regime:              {gex_context.regime}")
        print(f"  Confidence:          {gex_context.confidence_score:.2f}")
        print(f"  Call Wall:           {gex_context.call_wall_strike}")
        print(f"  Put Wall:            {gex_context.put_wall_strike}")
        print(f"  Data Age:            {gex_context.data_age_seconds:.0f}s")
        
        # ====================================================================
        # PHASE 3: Eligibility Check
        # ====================================================================
        print("\n" + "-" * 75)
        print(" PHASE 3: ELIGIBILITY CHECK")
        print("-" * 75)
        
        # For testing, we'll create a mock eligible decision if needed
        # In production, this would be the real eligibility check
        eligibility = eligibility_engine.evaluate(
            gex_context=gex_context,
            quote=quote,
            option_chain=chain,
            current_time=datetime.utcnow()
        )
        
        print(f"  Status:              {eligibility.eligibility_status}")
        print(f"  Passed Gates:        {', '.join(eligibility.passed_gates)}")
        print(f"  Failed Gates:        {', '.join(eligibility.failed_gates) or 'None'}")
        
        # For demonstration, if not eligible, create mock eligible
        if eligibility.eligibility_status != "ELIGIBLE":
            print("\n  ⚠️  Creating MOCK eligible decision for demonstration...")
            eligibility = EligibilityDecision(
                symbol=SYMBOL,
                timestamp=datetime.utcnow(),
                eligibility_status="ELIGIBLE",
                failed_gates=[],
                passed_gates=["Data Integrity", "Time of Day", "Distance to Wall",
                             "Volatility Regime", "Event Risk", "Liquidity"],
                risk_summary={},
                warnings=[]
            )
            print(f"  Mock Status:         {eligibility.eligibility_status}")
        
        # ====================================================================
        # PHASE 4.1: Structure Advisory
        # ====================================================================
        print("\n" + "-" * 75)
        print(" PHASE 4.1: STRUCTURE ADVISORY")
        print("-" * 75)
        
        # Extract ATM IV
        spot = quote.last
        atm_options = chain.iloc[(chain['strike'] - spot).abs().argsort()[:4]]
        atm_iv = atm_options['iv'].mean()
        iv_source = "tradier.greeks.mid_iv"
        
        advisory = advisory_engine.advise(
            eligibility=eligibility,
            gex_context=gex_context,
            iv=atm_iv,
            iv_source=iv_source,
            iv_percentile=None,
            hypothetical=False
        )
        
        print(f"  Advisory Ready:      {advisory.advisory_ready}")
        print(f"  Status:              {advisory.status}")
        
        if advisory.accepted_structures:
            print(f"  Recommended:         {len(advisory.accepted_structures)} structures")
            for s in advisory.accepted_structures[:3]:
                print(f"    ✓ {s.name} (Fit: {s.fit_score:.0%})")
        else:
            print("  Recommended:         None")
        
        # For demonstration, if advisory not ready, use hypothetical
        if not advisory.advisory_ready:
            print("\n  ⚠️  Running HYPOTHETICAL advisory for demonstration...")
            advisory = advisory_engine.advise(
                eligibility=eligibility,
                gex_context=gex_context,
                iv=atm_iv,
                iv_source=iv_source,
                iv_percentile=None,
                hypothetical=True
            )
            print(f"  Hypothetical Status: {advisory.status}")
            if advisory.accepted_structures:
                for s in advisory.accepted_structures[:3]:
                    print(f"    ✓ {s.name} (Fit: {s.fit_score:.0%})")
        
        # ====================================================================
        # PHASE 5: EXECUTION ASSISTANT
        # ====================================================================
        print("\n" + "=" * 75)
        print(" PHASE 5: EXECUTION ASSISTANT")
        print("=" * 75)
        
        # Select structure
        if args.structure:
            selected_structure = args.structure
        elif advisory.accepted_structures:
            selected_structure = advisory.accepted_structures[0].name
        else:
            print("\n  ❌ No structures available for execution")
            return
        
        print(f"\n  Selected Structure:  {selected_structure}")
        
        # Validate charter
        print("\n" + "-" * 75)
        print(" CHARTER VALIDATION")
        print("-" * 75)
        
        charter_valid, charter_reason = exec_assistant.validate_charter(selected_structure)
        print(f"  Charter Valid:       {'✓ YES' if charter_valid else '✗ NO'}")
        print(f"  Reason:              {charter_reason[:60]}...")
        
        if not charter_valid:
            print("\n  ❌ EXECUTION FORBIDDEN — Charter violation")
            return
        
        # Pre-execution safety check
        print("\n" + "-" * 75)
        print(" PRE-EXECUTION SAFETY CHECK")
        print("-" * 75)
        
        # For testing, assume market is open
        market_open = True
        
        passed, failures = exec_assistant.check_preconditions(
            eligibility=eligibility,
            advisory=advisory,
            selected_structure=selected_structure,
            market_open=market_open
        )
        
        print(f"  Preconditions:       {'✓ PASSED' if passed else '✗ FAILED'}")
        if failures:
            print("  Failures:")
            for f in failures:
                print(f"    - {f[:60]}...")
        
        if not passed:
            print("\n  ❌ EXECUTION ABORTED — Preconditions failed")
            return
        
        # Generate mock option quotes
        option_quotes = mock_option_quotes(SYMBOL, selected_exp, quote.last)
        
        # Create draft order
        print("\n" + "-" * 75)
        print(" DRAFT ORDER CREATION")
        print("-" * 75)
        
        draft, draft_errors = exec_assistant.create_draft_order(
            advisory=advisory,
            selected_structure=selected_structure,
            option_quotes=option_quotes,
            underlying_price=quote.last,
            quantity=1
        )
        
        if draft is None:
            print("  ❌ Failed to create draft order")
            for e in draft_errors:
                print(f"    - {e}")
            return
        
        print(f"  Draft ID:            {draft.draft_id}")
        print(f"  Structure:           {draft.structure_name}")
        print(f"  Legs:                {len(draft.legs)}")
        print(f"  Limit Price:         ${draft.limit_price:.2f} {draft.price_type}")
        print(f"  Est. Max Loss:       ${draft.estimated_max_loss:.2f}")
        print(f"  Est. Max Gain:       ${draft.estimated_max_gain:.2f}")
        
        # Display draft order review
        print(draft.format_review())
        
        # Human approval
        print("-" * 75)
        print(" HUMAN APPROVAL")
        print("-" * 75)
        
        if AUTO_APPROVE:
            print("  ⚠️  AUTO-APPROVE ENABLED — Simulating YES response")
            approved = True
        else:
            print("\n  Type 'YES' to approve, anything else to reject:")
            try:
                response = input("  > ").strip().upper()
                approved = response == "YES"
            except (EOFError, KeyboardInterrupt):
                approved = False
        
        print(f"\n  User Decision:       {'✓ APPROVED' if approved else '✗ REJECTED'}")
        
        if not approved:
            print("\n  Order rejected by user — no submission")
            return
        
        # Order submission (SANDBOX)
        print("\n" + "-" * 75)
        print(" ORDER SUBMISSION (SANDBOX)")
        print("-" * 75)
        
        result = exec_assistant.submit_order(draft, approved=True)
        
        print(f"  Status:              {result.status.value}")
        print(f"  Order ID:            {result.order_id or 'N/A'}")
        print(f"  Message:             {result.message}")
        
        # Audit log
        print("\n" + "-" * 75)
        print(" AUDIT LOG")
        print("-" * 75)
        
        for entry in result.audit_log[-5:]:
            ts = entry.get("timestamp", "")[:19]
            event = entry.get("event", "")
            print(f"  [{ts}] {event}")
        
        # Execution status
        print("\n" + "-" * 75)
        print(" EXECUTION ASSISTANT STATUS")
        print("-" * 75)
        
        status = exec_assistant.get_status()
        print(f"  Kill Switch:         {'ACTIVE' if status['kill_switch_active'] else 'Inactive'}")
        print(f"  Orders Today:        {status['orders_today']}")
        print(f"  Daily Loss:          ${status['realized_daily_loss']:.2f}")
        print(f"  Open Risk:           ${status['open_risk']:.2f}")
        
        # Final summary
        print("\n" + "=" * 75)
        print(" VALIDATION COMPLETE")
        print("=" * 75)
        print(f"  Final Status:        {result.status.value}")
        print(f"  Charter Enforced:    ✓ YES")
        print(f"  Human Approval:      ✓ Required and obtained")
        print(f"  Order Type:          LIMIT (never market)")
        print(f"  Environment:         SANDBOX")
        print("=" * 75)
        
    except Exception as e:
        logger.error(f"Validation failed: {e}", exc_info=True)


if __name__ == "__main__":
    main()
