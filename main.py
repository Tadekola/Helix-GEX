import sys
import os
from tabulate import tabulate
from colorama import init, Fore, Style

# Add src to path
sys.path.append(os.path.join(os.path.dirname(__file__), 'src'))

from data.market import MarketData
from core.gamma import GammaEngine
from strategy.builder import StrategyBuilder

def main():
    init(autoreset=True)
    print(Fore.CYAN + Style.BRIGHT + "\n🚀 HELIX-GEX: ZERO-COST QUANTITATIVE OPTIONS ENGINE")
    print(Fore.CYAN + "======================================================\n")

    universe = MarketData.scan_universe_volume()
    print(f"[*] Scanning Universe: {', '.join(universe)}")
    print("[*] Fetching Options Chains via YFinance (Free Tier)...\n")

    results = []

    for ticker in universe:
        print(f"Processing {ticker}...", end="\r")
        
        # 1. Get Spot Price
        spot = MarketData.get_current_price(ticker)
        if not spot:
            continue

        # 2. Get Chain (Front Month / Next Weekly)
        # We'll try to get the nearest expiration that isn't today (unless valid)
        chain_df = MarketData.get_option_chain(ticker)
        if chain_df is None:
            continue

        # 3. Compute GEX
        chain_df = GammaEngine.compute_gex(chain_df)
        if chain_df is None:
            continue
            
        gex_profile = GammaEngine.analyze_gex_profile(chain_df)
        
        # 4. Generate Strategy
        strats = StrategyBuilder.generate_signals(ticker, spot, gex_profile, chain_df)
        
        # Select Top Strategy
        top_strat = strats[0] if strats else {"type": "No Edge", "legs": [], "reasoning": "Neutral"}
        
        results.append({
            "Ticker": ticker,
            "Price": spot,
            "Exp": chain_df['expirationDate'].iloc[0],
            "Regime": gex_profile['regime'],
            "Net GEX ($M)": gex_profile['net_gex'] / 1_000_000,
            "Call Wall": gex_profile['call_wall'],
            "Put Wall": gex_profile['put_wall'],
            "Rec. Strategy": top_strat['type']
        })
        
        # Detailed print for the first few or if interesting
        # (Optional: save detailed logs)

    # Sort by Net GEX Magnitude (Activity)
    results.sort(key=lambda x: abs(x['Net GEX ($M)']), reverse=True)
    
    print("\n\n" + Fore.YELLOW + "===== GEX MARKET SCAN RESULTS =====")
    
    # Format for table
    table_data = []
    for r in results:
        # Colorize Regime
        regime_str = Fore.GREEN + "Long Gamma" if "Long" in r['Regime'] else Fore.RED + "Short Gamma"
        
        table_data.append([
            r['Ticker'], 
            f"${r['Price']:.2f}", 
            r['Exp'],
            regime_str + Fore.RESET,
            f"${r['Net GEX ($M)']:.1f}M",
            r['Call Wall'],
            r['Put Wall'],
            r['Rec. Strategy']
        ])
        
    print(tabulate(table_data, headers=["Ticker", "Price", "Exp", "Regime", "Net GEX", "Call Wall", "Put Wall", "Strategy"], tablefmt="grid"))
    
    print("\n" + Fore.CYAN + "===== TOP TRADE RECOMMENDATIONS =====")
    for i, r in enumerate(results[:3]):
        print(Fore.WHITE + f"\n{i+1}. {r['Ticker']} ({r['Rec. Strategy']})")
        # Re-generate strats to get details (inefficient but fine for CLI display)
        # In prod we would store the full object
        print(f"   Target: {r['Regime']}")
        print(f"   Levels: Support {r['Put Wall']} / Resistance {r['Call Wall']}")

if __name__ == "__main__":
    main()
