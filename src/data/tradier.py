"""
Tradier API Data Module for Helix-GEX.

Production-grade market data ingestion layer.
Handles authentication, option chain retrieval, and data normalization.

Phase 1 Implementation - Data Ingestion Only
- NO GEX calculations
- NO regime detection  
- NO strategy/trade logic
- NO order placement
"""

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import pandas as pd
import requests

from src.config import TRADIER, validate_tradier_config

# Configure module logger
logger = logging.getLogger(__name__)


@dataclass
class QuoteData:
    """Normalized underlying quote data."""
    symbol: str
    last: Optional[float]
    bid: Optional[float]
    ask: Optional[float]
    volume: Optional[int]
    timestamp: datetime
    data_timestamp: Optional[datetime]
    
    @property
    def mid(self) -> Optional[float]:
        """Calculate mid price from bid/ask."""
        if self.bid is not None and self.ask is not None:
            return (self.bid + self.ask) / 2
        return self.last


class TradierError(Exception):
    """Base exception for Tradier API errors."""
    pass


class TradierAuthError(TradierError):
    """Authentication-related errors."""
    pass


class TradierRateLimitError(TradierError):
    """Rate limit exceeded."""
    pass


class TradierDataError(TradierError):
    """Data retrieval or parsing errors."""
    pass


class TradierClient:
    """
    Tradier API client for market data retrieval.
    
    Handles:
    - Secure authentication via environment variable
    - Underlying quotes
    - Option chain retrieval
    - Data normalization
    - Error handling and logging
    """
    
    def __init__(self):
        """Initialize Tradier client with environment-based configuration."""
        is_valid, message = validate_tradier_config()
        if not is_valid:
            logger.error(f"Tradier configuration error: {message}")
            raise TradierAuthError(message)
        
        self._base_url = TRADIER.base_url
        self._headers = TRADIER.headers
        self._environment = TRADIER.environment
        self._session = requests.Session()
        self._session.headers.update(self._headers)
        
        logger.info(f"TradierClient initialized [{self._environment}]")
    
    def _request(
        self, 
        endpoint: str, 
        params: Optional[dict] = None,
        timeout: int = 30
    ) -> dict:
        """
        Execute API request with error handling and logging.
        
        Args:
            endpoint: API endpoint path
            params: Query parameters
            timeout: Request timeout in seconds
            
        Returns:
            JSON response as dict
            
        Raises:
            TradierAuthError: Authentication failed
            TradierRateLimitError: Rate limit exceeded
            TradierDataError: Request or parsing failed
        """
        url = f"{self._base_url}/{endpoint}"
        request_time = datetime.utcnow()
        
        logger.debug(f"Request: {endpoint} | params={params}")
        
        try:
            start = time.time()
            response = self._session.get(url, params=params, timeout=timeout)
            elapsed_ms = (time.time() - start) * 1000
            
            logger.debug(f"Response: {response.status_code} | {elapsed_ms:.0f}ms")
            
            # Handle HTTP errors
            if response.status_code == 401:
                raise TradierAuthError("Authentication failed - check TRADIER_API_KEY")
            elif response.status_code == 429:
                raise TradierRateLimitError("Rate limit exceeded - retry later")
            elif response.status_code >= 400:
                raise TradierDataError(f"API error {response.status_code}: {response.text}")
            
            response.raise_for_status()
            return response.json()
            
        except requests.exceptions.Timeout:
            logger.error(f"Request timeout: {endpoint}")
            raise TradierDataError(f"Request timeout after {timeout}s")
        except requests.exceptions.ConnectionError as e:
            logger.error(f"Connection error: {e}")
            raise TradierDataError(f"Connection failed: {e}")
        except requests.exceptions.JSONDecodeError as e:
            logger.error(f"JSON decode error: {e}")
            raise TradierDataError(f"Invalid JSON response: {e}")
    
    def get_underlying_quote(self, symbol: str) -> QuoteData:
        """
        Fetch real-time quote for underlying symbol.
        
        Args:
            symbol: Ticker symbol (e.g., 'SPY')
            
        Returns:
            QuoteData with last, bid, ask, volume, timestamps
            
        Raises:
            TradierDataError: Quote retrieval failed
        """
        symbol = symbol.upper().strip()
        logger.info(f"Fetching quote: {symbol}")
        
        request_timestamp = datetime.utcnow()
        
        try:
            data = self._request("markets/quotes", params={"symbols": symbol})
        except TradierError:
            raise
        except Exception as e:
            raise TradierDataError(f"Quote request failed: {e}")
        
        # Parse response
        quotes = data.get("quotes", {})
        quote = quotes.get("quote")
        
        if quote is None:
            # Check for unmatched symbols
            unmatched = quotes.get("unmatched_symbols", {})
            if unmatched:
                raise TradierDataError(f"Symbol not found: {symbol}")
            raise TradierDataError(f"No quote data returned for {symbol}")
        
        # Handle single quote vs list
        if isinstance(quote, list):
            quote = quote[0]
        
        # Parse trade timestamp
        trade_ts = None
        if quote.get("trade_date"):
            try:
                # Tradier returns milliseconds since epoch
                trade_ts = datetime.utcfromtimestamp(quote["trade_date"] / 1000)
            except (ValueError, TypeError):
                logger.warning(f"Could not parse trade_date: {quote.get('trade_date')}")
        
        # Log any missing fields
        missing = []
        if quote.get("last") is None:
            missing.append("last")
        if quote.get("bid") is None:
            missing.append("bid")
        if quote.get("ask") is None:
            missing.append("ask")
        if missing:
            logger.warning(f"Quote {symbol} missing fields: {missing}")
        
        result = QuoteData(
            symbol=symbol,
            last=quote.get("last"),
            bid=quote.get("bid"),
            ask=quote.get("ask"),
            volume=quote.get("volume"),
            timestamp=request_timestamp,
            data_timestamp=trade_ts
        )
        
        logger.info(f"Quote {symbol}: last={result.last}, bid={result.bid}, ask={result.ask}")
        return result
    
    def get_option_expirations(self, symbol: str) -> list[str]:
        """
        Fetch available option expiration dates for symbol.
        
        Args:
            symbol: Underlying ticker symbol
            
        Returns:
            List of expiration dates as strings (YYYY-MM-DD)
        """
        symbol = symbol.upper().strip()
        logger.info(f"Fetching expirations: {symbol}")
        
        try:
            data = self._request("markets/options/expirations", params={"symbol": symbol})
        except TradierError:
            raise
        except Exception as e:
            raise TradierDataError(f"Expirations request failed: {e}")
        
        expirations = data.get("expirations", {})
        dates = expirations.get("date", [])
        
        if not dates:
            raise TradierDataError(f"No expirations found for {symbol}")
        
        # Ensure list format
        if isinstance(dates, str):
            dates = [dates]
        
        logger.info(f"Found {len(dates)} expirations for {symbol}")
        return dates
    
    def get_option_chain(
        self, 
        symbol: str, 
        expiration: str,
        greeks: bool = True
    ) -> dict:
        """
        Fetch raw option chain data for symbol and expiration.
        
        Args:
            symbol: Underlying ticker symbol
            expiration: Expiration date (YYYY-MM-DD)
            greeks: Include Greeks in response
            
        Returns:
            Raw API response dict
        """
        symbol = symbol.upper().strip()
        logger.info(f"Fetching option chain: {symbol} exp={expiration}")
        
        params = {
            "symbol": symbol,
            "expiration": expiration,
            "greeks": str(greeks).lower()
        }
        
        try:
            data = self._request("markets/options/chains", params=params)
        except TradierError:
            raise
        except Exception as e:
            raise TradierDataError(f"Option chain request failed: {e}")
        
        return data
    
    def normalize_option_chain(
        self, 
        raw_response: dict,
        underlying_symbol: str,
        request_timestamp: Optional[datetime] = None
    ) -> pd.DataFrame:
        """
        Normalize raw option chain response into analysis-ready DataFrame.
        
        Args:
            raw_response: Raw API response from get_option_chain()
            underlying_symbol: Underlying ticker symbol
            request_timestamp: When data was requested
            
        Returns:
            DataFrame with one row per contract, standardized columns
        """
        if request_timestamp is None:
            request_timestamp = datetime.utcnow()
        
        options = raw_response.get("options", {})
        option_list = options.get("option", [])
        
        if not option_list:
            logger.warning(f"No options in chain for {underlying_symbol}")
            return pd.DataFrame()
        
        # Ensure list format (single option returns as dict)
        if isinstance(option_list, dict):
            option_list = [option_list]
        
        records = []
        missing_fields_count = {
            "greeks": 0,
            "iv": 0,
            "open_interest": 0,
            "volume": 0
        }
        
        for opt in option_list:
            greeks = opt.get("greeks") or {}
            
            # Track missing data
            if not greeks:
                missing_fields_count["greeks"] += 1
            if greeks.get("mid_iv") is None and greeks.get("smv_vol") is None:
                missing_fields_count["iv"] += 1
            if opt.get("open_interest") is None:
                missing_fields_count["open_interest"] += 1
            if opt.get("volume") is None:
                missing_fields_count["volume"] += 1
            
            # Calculate mid price
            bid = opt.get("bid")
            ask = opt.get("ask")
            mid = None
            if bid is not None and ask is not None:
                mid = (bid + ask) / 2
            
            # Use mid_iv preferentially, fall back to smv_vol
            iv = greeks.get("mid_iv") or greeks.get("smv_vol")
            
            record = {
                "symbol": opt.get("symbol"),
                "underlying": opt.get("underlying") or underlying_symbol,
                "expiration": opt.get("expiration_date"),
                "strike": opt.get("strike"),
                "option_type": opt.get("option_type"),
                "open_interest": opt.get("open_interest"),
                "volume": opt.get("volume"),
                "delta": greeks.get("delta"),
                "gamma": greeks.get("gamma"),
                "theta": greeks.get("theta"),
                "vega": greeks.get("vega"),
                "rho": greeks.get("rho"),
                "iv": iv,
                "bid": bid,
                "ask": ask,
                "mid": mid,
                "last": opt.get("last"),
                "data_timestamp": request_timestamp
            }
            records.append(record)
        
        df = pd.DataFrame(records)
        
        # Log data quality summary
        total = len(records)
        logger.info(f"Normalized {total} contracts for {underlying_symbol}")
        
        for field, count in missing_fields_count.items():
            if count > 0:
                pct = (count / total) * 100
                logger.warning(f"Missing {field}: {count}/{total} ({pct:.1f}%)")
        
        # Ensure correct dtypes
        numeric_cols = ["strike", "open_interest", "volume", "delta", "gamma", 
                        "theta", "vega", "rho", "iv", "bid", "ask", "mid", "last"]
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        
        return df
    
    def get_full_option_chain(
        self, 
        symbol: str, 
        expiration: str
    ) -> tuple[QuoteData, pd.DataFrame]:
        """
        Convenience method: fetch quote and normalized option chain together.
        
        Args:
            symbol: Underlying ticker symbol
            expiration: Expiration date (YYYY-MM-DD)
            
        Returns:
            Tuple of (QuoteData, DataFrame)
        """
        request_timestamp = datetime.utcnow()
        
        # Get underlying quote
        quote = self.get_underlying_quote(symbol)
        
        # Get and normalize option chain
        raw_chain = self.get_option_chain(symbol, expiration)
        df = self.normalize_option_chain(raw_chain, symbol, request_timestamp)
        
        return quote, df
    
    def health_check(self) -> bool:
        """
        Verify API connectivity and authentication.
        
        Returns:
            True if API is reachable and authenticated
        """
        try:
            # Use clock endpoint for minimal overhead
            data = self._request("markets/clock")
            state = data.get("clock", {}).get("state")
            logger.info(f"Tradier health check passed - market state: {state}")
            return True
        except TradierError as e:
            logger.error(f"Tradier health check failed: {e}")
            return False


def setup_logging(level: int = logging.INFO) -> None:
    """Configure logging for the tradier module."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
