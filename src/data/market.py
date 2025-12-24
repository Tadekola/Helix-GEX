import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from core.pricing import BlackScholes

class MarketData:
    """
    Handles fetching market data, option chains, and current prices.
    """
    
    # Pre-defined high volume universe
    UNIVERSE = [
        # Indices & ETFs
        'SPY', 'QQQ', 'IWM', 'DIA', 'GLD', 'SLV', 'TLT', 'HYG', 'FXI', 'EEM', 'ARKK', 'SMH', 'XLE', 'XLF', 'XLK', 'XBI',
        # Mag 7 & Big Tech
        'NVDA', 'TSLA', 'AAPL', 'AMD', 'MSFT', 'AMZN', 'META', 'GOOGL', 'NFLX', 'AVGO', 'CRM', 'INTC', 'PLTR',
        # High Vol / Crypto / Meme
        'COIN', 'MSTR', 'GME', 'AMC', 'HOOD', 'ROKU', 'SQ', 'MARA',
        # Blue Chips / Finance / Industrial
        'JPM', 'BAC', 'DIS', 'BA', 'CAT', 'WMT', 'KO'
    ]

    @staticmethod
    def get_history(ticker, period="1y"):
        """
        Fetches historical OHLCV data for Trend/IV analysis.
        """
        try:
            dat = yf.Ticker(ticker)
            return dat.history(period=period)
        except:
            return pd.DataFrame()

    @staticmethod
    def get_current_price(ticker):
        try:
            dat = yf.Ticker(ticker)
            hist = dat.history(period="1d")
            if not hist.empty:
                return hist['Close'].iloc[-1]
            return None
        except Exception as e:
            print(f"Error fetching price for {ticker}: {e}")
            return None

    @staticmethod
    def get_optimal_expirations(ticker):
        """
        Returns a dict of {'weekly': date_str, 'monthly': date_str}.
        Monthly target: 25-50 days out (ideally 3rd Friday).
        Weekly target: Next available expiration (Tactical).
        """
        try:
            obj = yf.Ticker(ticker)
            exps = obj.options
            if not exps: return None
            
            # 1. Weekly (Immediate tactical)
            # Skip today if it's late? For simplicity, take exps[0] or exps[1]
            weekly_exp = exps[0]
            
            # 2. Monthly (Strategic Income)
            # Look for expiration ~30 days out
            target_date = datetime.now() + timedelta(days=30)
            monthly_exp = None
            
            # Simple heuristic: Find closest to target_date
            min_diff = 999
            for e in exps:
                e_date = datetime.strptime(e, "%Y-%m-%d")
                days_diff = abs((e_date - target_date).days)
                if days_diff < min_diff:
                    min_diff = days_diff
                    monthly_exp = e
            
            return {"weekly": weekly_exp, "monthly": monthly_exp}
            
        except Exception as e:
            print(f"Error fetching expirations: {e}")
            return None

    @staticmethod
    def get_risk_free_rate():
        """
        Fetches the 10-Year Treasury Yield (^TNX) as a proxy for Risk-Free Rate.
        Returns float (e.g. 0.045 for 4.5%)
        """
        try:
            tnx = yf.Ticker("^TNX")
            hist = tnx.history(period="1d")
            if not hist.empty:
                return hist['Close'].iloc[-1] / 100.0
            return 0.045 # Fallback
        except:
            return 0.045

    @staticmethod
    def get_option_chain(ticker, expiration_date=None):
        """
        Fetches option chain. If expiration_date is None, fetches the next expiration.
        Returns a DataFrame with calculated Greeks.
        """
        obj = yf.Ticker(ticker)
        
        # Get Spot Price
        try:
            hist = obj.history(period="1d")
            if hist.empty:
                return None
            spot_price = hist['Close'].iloc[-1]
        except:
            return None

        # Select Expiration
        exps = obj.options
        if not exps:
            return None
            
        if expiration_date:
            if expiration_date not in exps:
                # Fallback
                print(f"Expiration {expiration_date} not found for {ticker}")
                target_exp = exps[0]
            else:
                target_exp = expiration_date
        else:
            # Default to earliest
            target_exp = exps[0]

        # Fetch Chain
        try:
            chain = obj.option_chain(target_exp)
            calls = chain.calls.copy()
            puts = chain.puts.copy()
            
            calls['optionType'] = 'call'
            puts['optionType'] = 'put'
            
            df = pd.concat([calls, puts])
            
            # Calculate Time to Expiration (T)
            exp_dt = datetime.strptime(target_exp, "%Y-%m-%d")
            # Assume expiration is at 4:00 PM EST on that day
            now = datetime.now()
            T_days = (exp_dt - now).days
            # If 0DTE or passed, set a small floor
            if T_days < 0: T_days = 0
            T_years = max(T_days / 365.0, 1/3650.0) # Floor at ~0.1 days
            
            # Risk Free Rate
            r = MarketData.get_risk_free_rate()
            
            # Calculate Greeks if missing or implied
            # Clean data first
            df['impliedVolatility'] = df['impliedVolatility'].fillna(0)
            df = df[df['impliedVolatility'] > 0]
            
            # Vectorized Calculation
            df['gamma'] = BlackScholes.gamma(
                spot_price, 
                df['strike'].values, 
                T_years, 
                r, 
                df['impliedVolatility'].values
            )
            
            df['delta'] = [
                BlackScholes.delta(spot_price, row['strike'], T_years, r, row['impliedVolatility'], row['optionType']) 
                for _, row in df.iterrows()
            ]
            
            df['spotPrice'] = spot_price
            df['expirationDate'] = target_exp
            
            return df
            
        except Exception as e:
            print(f"Error fetching chain for {ticker}: {e}")
            return None

    @staticmethod
    def scan_universe_volume():
        return MarketData.UNIVERSE
