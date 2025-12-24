import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import sys
import os
import time

# Add src to path
sys.path.append(os.path.join(os.path.dirname(__file__), 'src'))

from data.market import MarketData
from core.gamma import GammaEngine
from core.alpha import AlphaEngine
from strategy.builder import StrategyBuilder

# Tradier pipeline imports (Phase 1-2) for reliable GEX data
from src.data.tradier import TradierClient
from src.core.gex import GEXEngine

# Initialize Tradier client (singleton)
@st.cache_resource
def get_tradier_client():
    try:
        return TradierClient()
    except Exception as e:
        st.warning(f"Tradier not configured: {e}. Using yfinance fallback.")
        return None

@st.cache_resource
def get_gex_engine():
    return GEXEngine()

st.set_page_config(
    page_title="Helix-Alpha", 
    page_icon="🧬", 
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- CUSTOM CSS ---
st.markdown("""
<style>
    /* Global Styles */
    .block-container {
        padding-top: 2rem;
        padding-bottom: 3rem;
    }
    
    /* Metrics Styling */
    [data-testid="stMetric"] {
        background-color: #1e1e1e;
        padding: 15px;
        border-radius: 8px;
        border: 1px solid #333;
        box-shadow: 0 2px 5px rgba(0,0,0,0.2);
    }
    [data-testid="stMetricLabel"] {
        font-size: 0.9rem;
        color: #aaa;
    }
    [data-testid="stMetricValue"] {
        font-size: 1.4rem;
        font-weight: 700;
        color: #fff;
    }

    /* Badge Styling */
    .badge-bull {
        background-color: #0f3a28;
        color: #26a69a;
        padding: 4px 10px;
        border-radius: 12px;
        font-size: 0.85rem;
        font-weight: 600;
        border: 1px solid #26a69a;
    }
    .badge-bear {
        background-color: #3a1212;
        color: #ef5350;
        padding: 4px 10px;
        border-radius: 12px;
        font-size: 0.85rem;
        font-weight: 600;
        border: 1px solid #ef5350;
    }
    .badge-neutral {
        background-color: #262626;
        color: #b0bec5;
        padding: 4px 10px;
        border-radius: 12px;
        font-size: 0.85rem;
        font-weight: 600;
        border: 1px solid #555;
    }
    
    /* Header Divider */
    hr {
        margin-top: 0.5rem;
        margin-bottom: 1.5rem;
        border: 0;
        border-top: 1px solid #333;
    }
    
    /* Strategy Card */
    .strat-card-header {
        font-size: 1.2rem;
        font-weight: 700;
        margin-bottom: 0.5rem;
    }
</style>
""", unsafe_allow_html=True)

# --- HEADER ---
col1, col2 = st.columns([0.8, 0.2])
with col1:
    st.title("🧬 Helix-Alpha Engine")
    st.markdown("### *Institutional Grade Options Intelligence*")
with col2:
    st.caption("v1.0.0 (Pro)")

st.divider()

# --- SIDEBAR ---
with st.sidebar:
    st.header("⚙️ Configuration")
    
    mode = st.radio(
        "Strategy Mode", 
        ["Monthly (Strategic Income)", "Weekly (Tactical Gamma)"],
        help="Monthly focuses on income/trend. Weekly focuses on gamma walls/pins."
    )
    
    st.subheader("Universe")
    tickers = st.multiselect(
        "Select Tickers", 
        MarketData.UNIVERSE, 
        default=['SPY', 'QQQ', 'NVDA', 'IWM'],
        help="High volume liquid tickers only."
    )
    
    # Custom Ticker Input
    custom_ticker = st.text_input("➕ Add Custom Ticker", placeholder="e.g. LULU").upper()
    if custom_ticker:
        # Remove spaces
        custom_ticker = custom_ticker.strip()
        if custom_ticker not in tickers:
            tickers.append(custom_ticker)
    
    st.divider()
    
    run_btn = st.button("🚀 RUN ANALYSIS", type="primary", use_container_width=True)
    
    st.markdown("---")
    st.markdown("###### **Status System**")
    st.markdown("🟢 **Bullish** | 🔴 **Bearish**")
    st.markdown("⚪ **Neutral** | ⚠️ **High Vol**")

# --- MAIN LOGIC ---

if run_btn:
    if not tickers:
        st.warning("Please select at least one ticker.")
    else:
        results = []
        progress_bar = st.progress(0)
        status_text = st.empty()
        
        for i, ticker in enumerate(tickers):
            status_text.markdown(f"🔄 Analyzing **{ticker}** ({i+1}/{len(tickers)})...")
            progress_bar.progress((i+1)/len(tickers))
            
            # 1. Context
            try:
                hist = MarketData.get_history(ticker)
                alpha_ctx = AlphaEngine.analyze_context(hist)
                
                # 2. Get Tradier client and GEX engine
                tradier = get_tradier_client()
                gex_engine = get_gex_engine()
                
                # 3. Fetch data via Tradier (reliable OI) or fallback to yfinance
                if tradier:
                    # Use Tradier pipeline for reliable GEX
                    expirations = tradier.get_option_expirations(ticker)
                    if not expirations:
                        continue
                    
                    # Select expiration based on mode
                    if "Monthly" in mode:
                        # Find ~30 day expiration
                        from datetime import datetime, timedelta
                        target_date = datetime.now() + timedelta(days=30)
                        target_exp = min(expirations, key=lambda x: abs((datetime.strptime(x, "%Y-%m-%d") - target_date).days))
                    else:
                        # Weekly: use first available
                        target_exp = expirations[0]
                    
                    quote, chain = tradier.get_full_option_chain(ticker, target_exp)
                    if chain is None or chain.empty:
                        continue
                    
                    spot = quote.last
                    
                    # Use Phase 2 GEX Engine
                    strike_df, gex_context = gex_engine.analyze(
                        df=chain,
                        spot=spot,
                        symbol=ticker,
                        expiration=target_exp,
                        data_timestamp=quote.data_timestamp
                    )
                    
                    # Build GEX profile compatible with legacy format
                    gex_profile = {
                        "net_gex": gex_context.net_gex_total,
                        "max_gex_strike": gex_context.call_wall_strike,
                        "min_gex_strike": gex_context.put_wall_strike,
                        "call_wall": gex_context.call_wall_strike,
                        "put_wall": gex_context.put_wall_strike,
                        "regime": gex_context.regime,
                        "profile": strike_df.set_index('strike')['net_gex'] if not strike_df.empty else pd.Series()
                    }
                    
                    # Add columns expected by StrategyBuilder (legacy compatibility)
                    chain['expirationDate'] = target_exp
                    chain['spotPrice'] = spot
                    chain['openInterest'] = chain['open_interest']
                    chain['optionType'] = chain['option_type']
                    chain['impliedVolatility'] = chain['iv']
                else:
                    # Fallback to yfinance (may have no OI outside market hours)
                    exps = MarketData.get_optimal_expirations(ticker)
                    if not exps: continue
                    
                    target_exp = exps['monthly'] if "Monthly" in mode else exps['weekly']
                    if not target_exp: target_exp = exps['weekly']
                    
                    chain = MarketData.get_option_chain(ticker, target_exp)
                    if chain is None: continue
                    
                    chain = GammaEngine.compute_gex(chain)
                    gex_profile = GammaEngine.analyze_gex_profile(chain)
                    spot = chain['spotPrice'].iloc[0]
                
                # 4. Strategy
                strats = StrategyBuilder.generate_signals(ticker, spot, gex_profile, chain, alpha_ctx)
                
                results.append({
                    "Ticker": ticker,
                    "Price": spot,
                    "Trend": alpha_ctx['trend'],
                    "Vol Regime": alpha_ctx['vol_regime'],
                    "Target Exp": target_exp,
                    "Strategies": strats,
                    "GEX_Profile": gex_profile['profile']
                })
            except Exception as e:
                st.error(f"Error analyzing {ticker}: {str(e)}")
                continue

        progress_bar.empty()
        status_text.empty()
        
        # --- DISPLAY RESULTS ---
        if not results:
            st.info("No results found. Check connection or ticker list.")
        
        for res in results:
            # Card Container
            with st.container(border=True):
                
                # Row 1: Metrics Header
                c1, c2, c3, c4 = st.columns([1.5, 1.5, 2, 2])
                
                with c1:
                    st.metric("Asset", res['Ticker'], f"${res['Price']:.2f}")
                    
                with c2:
                    # Custom Trend Badge
                    trend = res['Trend']
                    trend_cls = "badge-bull" if trend == "Bullish" else "badge-bear" if trend == "Bearish" else "badge-neutral"
                    st.markdown(f"**Trend**")
                    st.markdown(f"<span class='{trend_cls}'>{trend.upper()}</span>", unsafe_allow_html=True)
                    
                with c3:
                    # Custom Vol Badge
                    vol = res['Vol Regime']
                    vol_color = "🔴" if "High" in vol else "🟢" if "Low" in vol else "⚪"
                    st.markdown(f"**Vol Regime**")
                    st.markdown(f"{vol_color} {vol}")
                    
                with c4:
                    top_strat = res['Strategies'][0]['type'] if res['Strategies'] else "No Signal"
                    st.markdown("**Top Signal**")
                    st.markdown(f"<div class='strat-card-header'>🎯 {top_strat}</div>", unsafe_allow_html=True)
                
                st.divider()
                
                # Row 2: Chart & Strategy
                # Use tabs for clean layout
                tab_chart, tab_strat, tab_details = st.tabs(["📊 GEX Profile", "🧠 Trade Logic", "📝 Execution Details"])
                
                with tab_chart:
                    prof = res['GEX_Profile']
                    lower_bound = res['Price'] * 0.85
                    upper_bound = res['Price'] * 1.15
                    filtered_prof = prof[(prof.index >= lower_bound) & (prof.index <= upper_bound)]
                    
                    colors = ['#ef5350' if x < 0 else '#26a69a' for x in filtered_prof.values]
                    
                    fig = go.Figure(data=[
                        go.Bar(x=filtered_prof.index, y=filtered_prof.values, marker_color=colors)
                    ])
                    
                    fig.add_vline(x=res['Price'], line_width=2, line_dash="dash", line_color="white", annotation_text="Spot")
                    
                    fig.update_layout(
                        title=dict(text=f"Net Gamma Exposure ({res['Target Exp']})", font=dict(size=14)),
                        xaxis_title="Strike Price",
                        yaxis_title="Net GEX ($)",
                        template="plotly_dark",
                        margin=dict(l=10, r=10, t=30, b=10),
                        height=350,
                        showlegend=False,
                        paper_bgcolor='rgba(0,0,0,0)',
                        plot_bgcolor='rgba(0,0,0,0)'
                    )
                    # Suppress warning by relying on default width behavior or explicit
                    st.plotly_chart(fig, use_container_width=True)

                with tab_strat:
                    if not res['Strategies']:
                        st.warning("No strategies generated for this setup.")
                    else:
                        # Display ALL strategies
                        for i, strat in enumerate(res['Strategies']):
                            if i > 0: st.divider()
                            c_head, c_valid = st.columns([3, 1])
                            c_head.subheader(f"#{strat['rank']} {strat['type']}")
                            
                            # Validation
                            score = strat.get('confidence_score', 50)
                            rating = strat.get('rating', 'Fair')
                            color = "green" if rating=="Excellent" else "blue" if rating=="Good" else "orange" if rating=="Fair" else "red"
                            c_valid.markdown(f":{color}[**{rating}** ({score}/100)]")
                            
                            # Rank 1 gets a special highlight
                            if strat['rank'] == 1:
                                st.success(f"**Primary Signal** | {strat.get('bias')}")
                            else:
                                st.info(f"**Alternative Signal** | {strat.get('bias')}")
                                
                            st.markdown(f"**Rationale:** {strat.get('justification')}")
                            
                            m1, m2, m3 = st.columns(3)
                            m1.metric("POP", strat.get('pop'))
                            m2.metric("Cost", strat.get('cost_type'))
                            m3.metric("Target", strat.get('target'))

                with tab_details:
                    if not res['Strategies']:
                        st.write("No trade details.")
                    else:
                        # Allow user to select which strategy to view legs for
                        strat_options = [f"#{s['rank']} {s['type']}" for s in res['Strategies']]
                        selected_strat_name = st.selectbox("Select Strategy to View Legs", strat_options, key=f"sel_{res['Ticker']}")
                        
                        # Find the selected strategy dict
                        selected_index = strat_options.index(selected_strat_name)
                        strat = res['Strategies'][selected_index]
                        
                        st.subheader("Execution Setup")
                        for leg in strat['legs']:
                            st.code(leg, language="text")
                        
                        st.caption("Note: Limit orders recommended. Verify fill prices against mid-market.")

else:
    # Empty State / Hero
    st.container()
    c1, c2 = st.columns([1, 2])
    with c1:
        st.info("👈 **Start Here**")
        st.markdown("Select your universe and strategy mode in the sidebar to begin the Alpha Scan.")
    with c2:
        st.markdown("""
        ### Capabilities
        *   **GEX Regime Detection**: Identifies Gamma Squeezes & Pinning.
        *   **Volatility Context**: Auto-adjusts strategies for High/Low IV.
        *   **Smart Structuring**: Chooses Iron Condors, Butterflies, or Spreads automatically.
        """)
