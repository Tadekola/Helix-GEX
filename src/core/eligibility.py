"""
Trade Eligibility and Veto Engine.

Phase 3 Implementation - Gatekeeper Logic
- Deterministic eligibility checks
- Hard veto gates
- No strategy/execution logic
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Optional, List, Dict, Any
import math

import pandas as pd
import numpy as np

from src.core.gex import GEXContext
from src.data.tradier import QuoteData

logger = logging.getLogger(__name__)


@dataclass
class EligibilityConfig:
    """Configuration thresholds for eligibility gates."""
    
    # Data Integrity
    min_confidence: float = 0.65
    max_data_age_seconds: int = 300
    
    # Time of Day (Market Hours: 9:30 - 16:00 ET)
    # Using UTC assuming market open 14:30 UTC / 13:30 UTC depending on DST.
    # We use a simple offset for now as a robust default without external deps like pytz if possible,
    # but the logic below attempts to handle it reasonably.
    market_open_buffer_min: int = 15
    market_close_buffer_min: int = 15
    
    # Distance to Wall
    min_wall_distance_pct: float = 0.0025  # 0.25%
    max_wall_distance_pct: float = 0.0300  # 3.00%
    
    # Volatility
    # Placeholder thresholds for absolute IV if rank unavailable
    min_iv: float = 0.05
    max_iv: float = 1.50
    
    # Event Risk
    event_risk_buffer_hours: float = 2.0
    
    # Liquidity
    max_spread_pct: float = 0.015  # 1.5%
    min_total_oi: int = 10_000
    min_atm_oi: int = 500  # Minimum OI for ATM contracts to ensure validity


@dataclass
class EligibilityDecision:
    """Final decision object from the eligibility engine."""
    symbol: str
    timestamp: datetime
    eligibility_status: str  # "ELIGIBLE" or "NO TRADE"
    failed_gates: List[str]
    passed_gates: List[str]
    risk_summary: Dict[str, Any]
    warnings: List[str]
    
    @property
    def is_eligible(self) -> bool:
        return self.eligibility_status == "ELIGIBLE"


class EligibilityEngine:
    """
    Deterministic gatekeeper for trade eligibility.
    Applies a series of filters (gates) to veto trades based on risk/quality.
    """
    
    def __init__(self, config: EligibilityConfig = EligibilityConfig()):
        self.config = config
        logger.info("EligibilityEngine initialized")

    def evaluate(
        self,
        gex_context: GEXContext,
        quote: QuoteData,
        option_chain: pd.DataFrame,
        current_time: datetime,
        manual_events: Optional[List[Dict[str, Any]]] = None
    ) -> EligibilityDecision:
        """
        Run all eligibility gates.
        
        Args:
            gex_context: Phase 2 GEX context output
            quote: Underlying quote data
            option_chain: Normalized option chain
            current_time: Current UTC time
            manual_events: Optional list of events [{'name': 'FOMC', 'time': datetime}, ...]
        
        Returns:
            EligibilityDecision object
        """
        failed_gates = []
        passed_gates = []
        warnings = []
        
        # 1. Data Integrity Gate
        if self._check_data_integrity(gex_context, quote, current_time, warnings):
            passed_gates.append("Data Integrity")
        else:
            failed_gates.append("Data Integrity")
            
        # 2. Time of Day Gate
        if self._check_time_of_day(current_time, quote.symbol, warnings):
            passed_gates.append("Time of Day")
        else:
            failed_gates.append("Time of Day")
            
        # 3. Distance to Wall Gate
        wall_metrics = self._check_distance_to_wall(gex_context, quote, warnings)
        if wall_metrics["passed"]:
            passed_gates.append("Distance to Wall")
        else:
            failed_gates.append("Distance to Wall")
            
        # 4. Volatility Regime Gate
        iv_context = self._check_volatility_regime(gex_context, option_chain, warnings)
        if iv_context["passed"]:
            passed_gates.append("Volatility Regime")
        else:
            failed_gates.append("Volatility Regime")
            
        # 5. Event Risk Gate
        if self._check_event_risk(current_time, manual_events, warnings):
            passed_gates.append("Event Risk")
        else:
            failed_gates.append("Event Risk")
            
        # 6. Liquidity & Spread Gate
        if self._check_liquidity(option_chain, quote.last, warnings):
            passed_gates.append("Liquidity")
        else:
            failed_gates.append("Liquidity")
            
        # Final Decision
        status = "ELIGIBLE" if not failed_gates else "NO TRADE"
        
        # Construct Risk Summary
        risk_summary = {
            "regime": gex_context.regime,
            "confidence": gex_context.confidence_score,
            "spot": quote.last or gex_context.spot,
            "wall_distances": wall_metrics,
            "iv_context": iv_context,
            "data_age_seconds": (current_time - gex_context.asof_timestamp).total_seconds()
        }
        
        return EligibilityDecision(
            symbol=gex_context.symbol,
            timestamp=current_time,
            eligibility_status=status,
            failed_gates=failed_gates,
            passed_gates=passed_gates,
            risk_summary=risk_summary,
            warnings=warnings + gex_context.warnings
        )

    def _check_data_integrity(
        self,
        ctx: GEXContext,
        quote: QuoteData,
        now: datetime,
        warnings: List[str]
    ) -> bool:
        """Gate 1: Data Integrity (Hard Block)"""
        passed = True
        
        # Check Regime
        if ctx.regime == "UNKNOWN":
            warnings.append("Regime is UNKNOWN")
            passed = False
            
        # Check Confidence
        if ctx.confidence_score < self.config.min_confidence:
            warnings.append(f"Confidence score {ctx.confidence_score:.2f} < {self.config.min_confidence}")
            passed = False
            
        # Check Data Age (GEX Context)
        if ctx.asof_timestamp:
            age = (now - ctx.asof_timestamp).total_seconds()
            if age > self.config.max_data_age_seconds:
                warnings.append(f"GEX data too old: {age:.0f}s")
                passed = False
        else:
            warnings.append("GEX timestamp missing")
            passed = False
            
        # Check Quote Data
        if not quote.last or quote.last <= 0:
            warnings.append("Invalid spot price")
            passed = False
            
        return passed

    def _check_time_of_day(
        self,
        now: datetime,
        symbol: str,
        warnings: List[str]
    ) -> bool:
        """
        Gate 2: Time-of-Day (Hard Block).
        Assuming NY Market Hours (9:30 - 16:00 ET).
        Handles UTC conversion using a simple -5h offset default if pytz missing.
        """
        try:
            import pytz
            et_tz = pytz.timezone('US/Eastern')
            utc_tz = pytz.timezone('UTC')
            if now.tzinfo is None:
                now = now.replace(tzinfo=utc_tz)
            now_et = now.astimezone(et_tz)
        except ImportError:
            # Fallback: assume UTC input and -5h offset
            offset = timedelta(hours=-5)
            now_et = (now + offset).replace(tzinfo=None)
            
        current_time = now_et.time()
        
        market_open = time(9, 30)
        market_close = time(16, 0)
        
        # Check if within market hours
        if current_time < market_open or current_time > market_close:
            warnings.append(f"Outside market hours: {current_time} ET")
            return False
            
        # Check Open Buffer
        open_buffer = (datetime.combine(now_et.date(), market_open) + 
                      timedelta(minutes=self.config.market_open_buffer_min)).time()
        if current_time < open_buffer:
            warnings.append("Within market open buffer")
            return False
            
        # Check Close Buffer
        close_buffer = (datetime.combine(now_et.date(), market_close) - 
                       timedelta(minutes=self.config.market_close_buffer_min)).time()
        if current_time > close_buffer:
            warnings.append("Within market close buffer")
            return False
            
        return True

    def _check_distance_to_wall(
        self,
        ctx: GEXContext,
        quote: QuoteData,
        warnings: List[str]
    ) -> Dict[str, Any]:
        """Gate 3: Distance-to-Wall"""
        spot = quote.last or ctx.spot
        metrics = {"passed": True, "call_dist_pct": None, "put_dist_pct": None}
        
        if not spot:
            warnings.append("No spot price for wall distance check")
            metrics["passed"] = False
            return metrics

        # Check Call Wall
        if ctx.call_wall_strike:
            dist = abs(ctx.call_wall_strike - spot)
            dist_pct = dist / spot
            metrics["call_dist_pct"] = dist_pct
            
            if dist_pct < self.config.min_wall_distance_pct:
                warnings.append(f"Too close to Call Wall: {dist_pct:.2%}")
                metrics["passed"] = False
            if dist_pct > self.config.max_wall_distance_pct:
                pass 
                
        # Check Put Wall
        if ctx.put_wall_strike:
            dist = abs(ctx.put_wall_strike - spot)
            dist_pct = dist / spot
            metrics["put_dist_pct"] = dist_pct
            
            if dist_pct < self.config.min_wall_distance_pct:
                warnings.append(f"Too close to Put Wall: {dist_pct:.2%}")
                metrics["passed"] = False
        
        # Check if too far from BOTH (if they exist)
        if (ctx.call_wall_strike and ctx.put_wall_strike and
            metrics["call_dist_pct"] is not None and metrics["put_dist_pct"] is not None and
            metrics["call_dist_pct"] > self.config.max_wall_distance_pct and 
            metrics["put_dist_pct"] > self.config.max_wall_distance_pct):
            warnings.append("Spot too far from defined walls (Weak GEX influence)")
            metrics["passed"] = False
            
        return metrics

    def _check_volatility_regime(
        self,
        ctx: GEXContext,
        chain: pd.DataFrame,
        warnings: List[str]
    ) -> Dict[str, Any]:
        """Gate 4: Volatility Regime"""
        metrics = {"passed": True, "atm_iv": None}
        
        if chain.empty:
            warnings.append("No option chain for volatility check")
            metrics["passed"] = False
            return metrics
            
        # Estimate ATM IV
        spot = ctx.spot
        # Filter for near-the-money
        near_money = chain.iloc[(chain['strike'] - spot).abs().argsort()[:4]]
        avg_iv = near_money['iv'].mean()
        
        if pd.isna(avg_iv) or avg_iv <= 0:
            warnings.append("Could not calculate ATM IV")
            metrics["passed"] = False
            return metrics
            
        metrics["atm_iv"] = avg_iv
        
        # Rules based on Regime
        if ctx.regime == "Long Gamma":
            if avg_iv < self.config.min_iv:
                warnings.append(f"Long Gamma: IV too low ({avg_iv:.1%})")
                metrics["passed"] = False
                
        elif ctx.regime == "Short Gamma":
            if avg_iv > self.config.max_iv:
                warnings.append(f"Short Gamma: IV too high ({avg_iv:.1%})")
                metrics["passed"] = False
                
        return metrics

    def _check_event_risk(
        self,
        now: datetime,
        events: Optional[List[Dict[str, Any]]],
        warnings: List[str]
    ) -> bool:
        """Gate 5: Event Risk (Hard Block)"""
        if not events:
            return True
            
        buffer = timedelta(hours=self.config.event_risk_buffer_hours)
        
        for event in events:
            event_time = event.get('time')
            if not event_time:
                continue
                
            # Naive tz handling: if event is offset-naive and now is offset-aware, assume UTC
            if event_time.tzinfo is None and now.tzinfo is not None:
                # Assuming event time is UTC if not specified
                # This is a simplification for the phase
                pass
            
            # Check proximity
            # We want to block if we are WITHIN buffer hours BEFORE the event
            # event_time - now = time_until_event
            # if 0 < time_until_event < buffer
            
            if now > event_time:
                # Event passed
                continue
                
            time_until = event_time - now
            if timedelta(seconds=0) < time_until < buffer:
                warnings.append(f"Upcoming Event: {event.get('name')} in {time_until.total_seconds()/3600:.1f}h")
                return False
                
        return True

    def _check_liquidity(
        self,
        chain: pd.DataFrame,
        spot: float,
        warnings: List[str]
    ) -> bool:
        """Gate 6: Liquidity & Spread"""
        if chain.empty:
            return False
            
        # Total OI Check
        total_oi = chain['open_interest'].sum()
        if total_oi < self.config.min_total_oi:
            warnings.append(f"Insufficient Total OI: {total_oi} < {self.config.min_total_oi}")
            return False
            
        # ATM Spread Check
        # Filter for strikes within 1% of spot
        atm_mask = (chain['strike'] >= spot * 0.99) & (chain['strike'] <= spot * 1.01)
        atm_opts = chain[atm_mask].copy()
        
        if atm_opts.empty:
            warnings.append("No ATM options found for spread check")
            return False
            
        # Compute spread %
        # (ask - bid) / mid
        atm_opts['spread'] = atm_opts['ask'] - atm_opts['bid']
        atm_opts['mid'] = (atm_opts['ask'] + atm_opts['bid']) / 2
        atm_opts['spread_pct'] = atm_opts['spread'] / atm_opts['mid']
        
        median_spread = atm_opts['spread_pct'].median()
        
        if median_spread > self.config.max_spread_pct:
            warnings.append(f"ATM Spread too wide: {median_spread:.2%} > {self.config.max_spread_pct:.2%}")
            return False
            
        return True
