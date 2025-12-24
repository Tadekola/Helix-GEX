"""
Tradier Data Module Validation Script.

Phase 1 Validation - Demonstrates:
1. Successful authentication via Tradier
2. Retrieval of underlying quote
3. Retrieval of option expirations
4. Retrieval and normalization of full option chain
5. Clear console output with data quality metrics

Usage:
    python -m scripts.validate_tradier [SYMBOL]
    
    Default symbol: SPY
"""

import sys
from datetime import datetime

# Add project root to path
sys.path.insert(0, ".")

from src.data.tradier import (
    TradierClient,
    TradierError,
    setup_logging
)


def print_header(title: str) -> None:
    """Print formatted section header."""
    width = 60
    print("\n" + "=" * width)
    print(f" {title}")
    print("=" * width)


def print_kv(key: str, value, indent: int = 2) -> None:
    """Print key-value pair."""
    print(f"{' ' * indent}{key}: {value}")


def validate_tradier(symbol: str = "SPY") -> bool:
    """
    Run full validation of Tradier data module.
    
    Args:
        symbol: Ticker symbol to test with
        
    Returns:
        True if all validations pass
    """
    setup_logging()
    
    print_header("PHASE 1 VALIDATION: Tradier Data Module")
    print(f"  Symbol: {symbol}")
    print(f"  Timestamp: {datetime.utcnow().isoformat()}Z")
    
    # Step 1: Initialize client (tests authentication)
    print_header("Step 1: Authentication")
    try:
        client = TradierClient()
        print("  ✓ TradierClient initialized successfully")
    except TradierError as e:
        print(f"  ✗ Authentication failed: {e}")
        return False
    
    # Step 1b: Health check
    if client.health_check():
        print("  ✓ API health check passed")
    else:
        print("  ✗ API health check failed")
        return False
    
    # Step 2: Get underlying quote
    print_header("Step 2: Underlying Quote")
    try:
        quote = client.get_underlying_quote(symbol)
        print("  ✓ Quote retrieved successfully")
        print_kv("Symbol", quote.symbol)
        print_kv("Last", quote.last)
        print_kv("Bid", quote.bid)
        print_kv("Ask", quote.ask)
        print_kv("Mid", f"{quote.mid:.2f}" if quote.mid else "N/A")
        print_kv("Volume", f"{quote.volume:,}" if quote.volume else "N/A")
        print_kv("Request Time", quote.timestamp.isoformat())
        print_kv("Data Time", quote.data_timestamp.isoformat() if quote.data_timestamp else "N/A")
    except TradierError as e:
        print(f"  ✗ Quote retrieval failed: {e}")
        return False
    
    # Step 3: Get option expirations
    print_header("Step 3: Option Expirations")
    try:
        expirations = client.get_option_expirations(symbol)
        print(f"  ✓ Found {len(expirations)} expiration dates")
        print(f"  First 5: {expirations[:5]}")
        print(f"  Last 5:  {expirations[-5:]}")
        
        # Select nearest expiration for chain test
        test_expiration = expirations[0]
        print(f"  Using for chain test: {test_expiration}")
    except TradierError as e:
        print(f"  ✗ Expirations retrieval failed: {e}")
        return False
    
    # Step 4: Get and normalize option chain
    print_header("Step 4: Option Chain Retrieval & Normalization")
    try:
        raw_chain = client.get_option_chain(symbol, test_expiration)
        options_data = raw_chain.get("options", {})
        raw_count = len(options_data.get("option", []))
        print(f"  ✓ Raw chain retrieved: {raw_count} contracts")
        
        # Normalize
        df = client.normalize_option_chain(raw_chain, symbol)
        print(f"  ✓ Normalized DataFrame: {len(df)} rows x {len(df.columns)} columns")
    except TradierError as e:
        print(f"  ✗ Option chain retrieval failed: {e}")
        return False
    
    # Step 5: Data quality report
    print_header("Step 5: Data Quality Report")
    
    # Column completeness
    print("\n  Column Completeness:")
    for col in ["delta", "gamma", "theta", "vega", "iv", "open_interest", "volume"]:
        if col in df.columns:
            non_null = df[col].notna().sum()
            pct = (non_null / len(df)) * 100
            status = "✓" if pct > 90 else "⚠" if pct > 50 else "✗"
            print(f"    {status} {col}: {non_null}/{len(df)} ({pct:.1f}%)")
    
    # Option type breakdown
    print("\n  Option Type Breakdown:")
    if "option_type" in df.columns:
        type_counts = df["option_type"].value_counts()
        for opt_type, count in type_counts.items():
            print(f"    {opt_type}: {count}")
    
    # Strike range
    print("\n  Strike Range:")
    if "strike" in df.columns:
        print(f"    Min: {df['strike'].min()}")
        print(f"    Max: {df['strike'].max()}")
        print(f"    ATM (~{quote.last:.0f}): {df[df['strike'].between(quote.last * 0.98, quote.last * 1.02)].shape[0]} contracts")
    
    # Step 6: DataFrame preview
    print_header("Step 6: DataFrame Preview (head)")
    
    # Select key columns for display
    display_cols = [
        "symbol", "strike", "option_type", "bid", "ask", "mid",
        "delta", "gamma", "iv", "open_interest"
    ]
    display_cols = [c for c in display_cols if c in df.columns]
    
    print(df[display_cols].head(10).to_string(index=False))
    
    # Final summary
    print_header("VALIDATION SUMMARY")
    print(f"  Symbol: {symbol}")
    print(f"  Underlying Price: {quote.last}")
    print(f"  Expiration Tested: {test_expiration}")
    print(f"  Contracts Loaded: {len(df)}")
    print(f"  Timestamp: {datetime.utcnow().isoformat()}Z")
    print("\n  ✓ ALL VALIDATION STEPS PASSED")
    
    return True


if __name__ == "__main__":
    symbol = sys.argv[1] if len(sys.argv) > 1 else "SPY"
    
    try:
        success = validate_tradier(symbol.upper())
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n\nValidation interrupted by user.")
        sys.exit(1)
    except Exception as e:
        print(f"\n\nUnexpected error: {e}")
        sys.exit(1)
