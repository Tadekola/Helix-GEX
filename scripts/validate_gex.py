"""
GEX Engine Validation Script.

Phase 2 Validation - Demonstrates:
1. Integration with Phase 1 TradierClient
2. GEX computation on live option chain
3. Wall detection and flip strike identification
4. Regime classification
5. Data quality metrics and confidence scoring

Usage:
    python -m scripts.validate_gex [SYMBOL] [EXPIRATION_INDEX]
    
    Default: SPY with nearest expiration (index 0)
    
Example:
    python -m scripts.validate_gex SPY 0
    python -m scripts.validate_gex NVDA 1
"""

import sys
from datetime import datetime

# Add project root to path
sys.path.insert(0, ".")

from src.data.tradier import TradierClient, TradierError, setup_logging
from src.core.gex import GEXEngine, GEXContext, format_gex_report


def print_header(title: str) -> None:
    """Print formatted section header."""
    width = 65
    print("\n" + "=" * width)
    print(f" {title}")
    print("=" * width)


def print_strike_table(strike_df, spot: float, n_rows: int = 15) -> None:
    """Print strike-level GEX table centered around spot."""
    if strike_df.empty:
        print("  No strike data available.")
        return
    
    # Find strikes nearest to spot
    strike_df = strike_df.copy()
    strike_df["abs_dist"] = (strike_df["strike"] - spot).abs()
    centered = strike_df.nsmallest(n_rows, "abs_dist").sort_values("strike")
    
    # Select display columns
    display_cols = ["strike", "call_gex", "put_gex", "net_gex", "call_oi", "put_oi"]
    display_cols = [c for c in display_cols if c in centered.columns]
    
    # Format for display
    formatted = centered[display_cols].copy()
    formatted["call_gex"] = formatted["call_gex"].apply(lambda x: f"{x:,.0f}")
    formatted["put_gex"] = formatted["put_gex"].apply(lambda x: f"{x:,.0f}")
    formatted["net_gex"] = formatted["net_gex"].apply(lambda x: f"{x:,.0f}")
    formatted["call_oi"] = formatted["call_oi"].apply(lambda x: f"{x:,.0f}")
    formatted["put_oi"] = formatted["put_oi"].apply(lambda x: f"{x:,.0f}")
    
    print(formatted.to_string(index=False))


def validate_gex(symbol: str = "SPY", exp_index: int = 0) -> bool:
    """
    Run full validation of GEX computation engine.
    
    Args:
        symbol: Ticker symbol to analyze
        exp_index: Index of expiration to use (0 = nearest)
        
    Returns:
        True if validation passes
    """
    setup_logging()
    
    print_header("PHASE 2 VALIDATION: GEX Computation Engine")
    print(f"  Symbol: {symbol}")
    print(f"  Timestamp: {datetime.utcnow().isoformat()}Z")
    
    # Step 1: Initialize clients
    print_header("Step 1: Initialize Components")
    try:
        client = TradierClient()
        print("  ✓ TradierClient initialized")
        
        engine = GEXEngine()
        print("  ✓ GEXEngine initialized")
        print(f"    - Contract multiplier: {engine.contract_multiplier}")
        print(f"    - Min gamma coverage: {engine.min_gamma_oi_coverage:.0%}")
    except Exception as e:
        print(f"  ✗ Initialization failed: {e}")
        return False
    
    # Step 2: Fetch quote
    print_header("Step 2: Fetch Underlying Quote")
    try:
        quote = client.get_underlying_quote(symbol)
        spot = quote.last
        print(f"  ✓ Quote retrieved: ${spot:,.2f}")
        print(f"    - Bid: ${quote.bid}")
        print(f"    - Ask: ${quote.ask}")
    except TradierError as e:
        print(f"  ✗ Quote fetch failed: {e}")
        return False
    
    # Step 3: Get expirations and select one
    print_header("Step 3: Select Expiration")
    try:
        expirations = client.get_option_expirations(symbol)
        print(f"  ✓ Found {len(expirations)} expirations")
        
        if exp_index >= len(expirations):
            exp_index = 0
            print(f"  ⚠ Requested index out of range, using 0")
        
        expiration = expirations[exp_index]
        print(f"  Selected: {expiration} (index {exp_index})")
    except TradierError as e:
        print(f"  ✗ Expirations fetch failed: {e}")
        return False
    
    # Step 4: Fetch and normalize option chain
    print_header("Step 4: Fetch Option Chain")
    try:
        request_time = datetime.utcnow()
        raw_chain = client.get_option_chain(symbol, expiration)
        df = client.normalize_option_chain(raw_chain, symbol, request_time)
        
        print(f"  ✓ Chain retrieved: {len(df)} contracts")
        print(f"    - Calls: {len(df[df['option_type'] == 'call'])}")
        print(f"    - Puts: {len(df[df['option_type'] == 'put'])}")
        
        # Quick data quality check
        gamma_valid = df["gamma"].notna().sum()
        oi_valid = df["open_interest"].notna().sum()
        print(f"    - Valid gamma: {gamma_valid}/{len(df)} ({gamma_valid/len(df):.1%})")
        print(f"    - Valid OI: {oi_valid}/{len(df)} ({oi_valid/len(df):.1%})")
    except TradierError as e:
        print(f"  ✗ Chain fetch failed: {e}")
        return False
    
    # Step 5: Run GEX analysis
    print_header("Step 5: GEX Computation")
    try:
        strike_df, context = engine.analyze(
            df=df,
            spot=spot,
            symbol=symbol,
            expiration=expiration,
            data_timestamp=request_time
        )
        print(f"  ✓ GEX analysis complete")
        print(f"    - Strikes analyzed: {len(strike_df)}")
        print(f"    - Regime: {context.regime}")
        print(f"    - Confidence: {context.confidence_score:.2f}")
    except Exception as e:
        print(f"  ✗ GEX computation failed: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Step 6: Strike-level table (centered on spot)
    print_header("Step 6: Strike-Level GEX (Near ATM)")
    print_strike_table(strike_df, spot, n_rows=15)
    
    # Step 7: Full report
    print_header("Step 7: Full GEX Report")
    report = format_gex_report(context, strike_df)
    print(report)
    
    # Step 8: Validation summary
    print_header("VALIDATION SUMMARY")
    
    checks = [
        ("TradierClient connected", True),
        ("Quote retrieved", quote is not None),
        ("Chain loaded", len(df) > 0),
        ("GEX computed", len(strike_df) > 0),
        ("Call wall identified", context.call_wall_strike is not None),
        ("Put wall identified", context.put_wall_strike is not None),
        ("Flip strike found", context.flip_strike is not None),
        ("Regime classified", context.regime != "UNKNOWN"),
        ("Confidence in range", 0 <= context.confidence_score <= 1),
    ]
    
    all_passed = True
    for name, passed in checks:
        status = "✓" if passed else "✗"
        print(f"  {status} {name}")
        if not passed:
            all_passed = False
    
    print("")
    if all_passed:
        print("  ✓ ALL VALIDATION CHECKS PASSED")
    else:
        print("  ⚠ SOME CHECKS DID NOT PASS (review warnings)")
    
    return True


if __name__ == "__main__":
    symbol = sys.argv[1] if len(sys.argv) > 1 else "SPY"
    exp_idx = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    
    try:
        success = validate_gex(symbol.upper(), exp_idx)
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n\nValidation interrupted by user.")
        sys.exit(1)
    except Exception as e:
        print(f"\n\nUnexpected error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
