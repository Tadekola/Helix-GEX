"""
GEX (Gamma Exposure) Computation Engine for Helix-GEX.

Phase 2 Implementation - Math + Context Only
- NO strategy recommendations
- NO trade selection
- NO order placement
- All outputs labeled as ESTIMATED

Formula Reference:
    GEX_contract = gamma * S^2 * contract_multiplier * open_interest
    
    Where:
    - gamma: Per-share delta sensitivity (from Tradier, already per-share)
    - S: Spot price of underlying
    - contract_multiplier: 100 for standard equity options
    - open_interest: Number of contracts outstanding

Sign Convention:
    - Calls: Positive GEX (dealers long gamma when hedging)
    - Puts: Negative GEX (dealers short gamma when hedging)
    
    This assumes dealers are net short options (standard market maker model).
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# Configuration Constants
CONTRACT_MULTIPLIER = 100  # Standard equity option multiplier
MIN_GAMMA_OI_COVERAGE = 0.80  # Minimum % of OI with valid gamma for regime call
REGIME_THRESHOLD_NEUTRAL = 0.10  # Net GEX within ±10% of max absolute considered neutral
SPOT_PROXIMITY_PCT = 0.05  # ±5% of spot for concentration metrics


@dataclass
class GEXContext:
    """
    Summary context object for GEX analysis.
    All GEX values are ESTIMATED based on available data.
    """
    # Identifiers
    symbol: str
    expiration: str
    spot: float
    
    # Timestamps
    asof_timestamp: datetime
    data_timestamp: Optional[datetime]
    data_age_seconds: float
    
    # GEX Totals (ESTIMATED)
    net_gex_total: float
    call_gex_total: float
    put_gex_total: float
    
    # Regime Classification
    regime: str  # "Long Gamma", "Short Gamma", "Neutral", "UNKNOWN"
    regime_confidence: str  # "High", "Medium", "Low"
    
    # Key Levels (ESTIMATED)
    call_wall_strike: Optional[float]
    put_wall_strike: Optional[float]
    flip_strike: Optional[float]
    flip_method: str  # "zero_crossing" or "nearest_zero"
    
    # Confidence Metrics
    confidence_score: float  # 0-1
    confidence_components: dict
    
    # Data Quality
    total_contracts: int
    gamma_coverage_pct: float
    oi_weighted_gamma_coverage_pct: float
    
    # Warnings
    warnings: list = field(default_factory=list)
    
    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "symbol": self.symbol,
            "expiration": self.expiration,
            "spot": self.spot,
            "asof_timestamp": self.asof_timestamp.isoformat() if self.asof_timestamp else None,
            "data_timestamp": self.data_timestamp.isoformat() if self.data_timestamp else None,
            "data_age_seconds": self.data_age_seconds,
            "net_gex_total": self.net_gex_total,
            "call_gex_total": self.call_gex_total,
            "put_gex_total": self.put_gex_total,
            "regime": self.regime,
            "regime_confidence": self.regime_confidence,
            "call_wall_strike": self.call_wall_strike,
            "put_wall_strike": self.put_wall_strike,
            "flip_strike": self.flip_strike,
            "flip_method": self.flip_method,
            "confidence_score": self.confidence_score,
            "confidence_components": self.confidence_components,
            "total_contracts": self.total_contracts,
            "gamma_coverage_pct": self.gamma_coverage_pct,
            "oi_weighted_gamma_coverage_pct": self.oi_weighted_gamma_coverage_pct,
            "warnings": self.warnings
        }


class GEXEngine:
    """
    Production-grade GEX computation engine.
    
    Computes:
    - Per-strike gamma exposure (ESTIMATED)
    - Net GEX totals
    - Call/Put walls
    - Gamma flip zone
    - Confidence metrics
    - Data quality assessment
    """
    
    def __init__(
        self,
        contract_multiplier: int = CONTRACT_MULTIPLIER,
        min_gamma_oi_coverage: float = MIN_GAMMA_OI_COVERAGE,
        regime_neutral_threshold: float = REGIME_THRESHOLD_NEUTRAL,
        spot_proximity_pct: float = SPOT_PROXIMITY_PCT
    ):
        """
        Initialize GEX engine with configuration.
        
        Args:
            contract_multiplier: Options contract multiplier (default 100)
            min_gamma_oi_coverage: Minimum gamma coverage for regime determination
            regime_neutral_threshold: Net GEX threshold for neutral classification
            spot_proximity_pct: Proximity to spot for concentration metrics
        """
        self.contract_multiplier = contract_multiplier
        self.min_gamma_oi_coverage = min_gamma_oi_coverage
        self.regime_neutral_threshold = regime_neutral_threshold
        self.spot_proximity_pct = spot_proximity_pct
        
        logger.info(
            f"GEXEngine initialized: multiplier={contract_multiplier}, "
            f"min_coverage={min_gamma_oi_coverage:.0%}"
        )
    
    def compute_strike_gex(
        self,
        df: pd.DataFrame,
        spot: float
    ) -> pd.DataFrame:
        """
        Compute per-strike GEX from normalized options DataFrame.
        
        Formula: GEX = gamma * S^2 * multiplier * OI
        Sign: Calls positive, Puts negative (dealer hedging convention)
        
        Args:
            df: Normalized options DataFrame with columns:
                - strike, option_type, gamma, open_interest
            spot: Current underlying spot price
            
        Returns:
            DataFrame with per-strike GEX aggregations
        """
        if df is None or df.empty:
            logger.warning("Empty DataFrame provided to compute_strike_gex")
            return pd.DataFrame()
        
        # Create working copy
        work = df.copy()
        
        # Ensure required columns exist
        required = ["strike", "option_type", "gamma", "open_interest"]
        missing_cols = [c for c in required if c not in work.columns]
        if missing_cols:
            raise ValueError(f"Missing required columns: {missing_cols}")
        
        # Fill NaN gamma and OI with 0 for computation (tracked separately)
        work["gamma_valid"] = work["gamma"].notna()
        work["oi_valid"] = work["open_interest"].notna() & (work["open_interest"] > 0)
        work["gamma"] = work["gamma"].fillna(0)
        work["open_interest"] = work["open_interest"].fillna(0)
        
        # Compute per-contract GEX: gamma * S^2 * multiplier * OI
        # Note: Tradier gamma is per-share (delta change per $1 move in underlying)
        work["gex"] = (
            work["gamma"] 
            * (spot ** 2) 
            * self.contract_multiplier 
            * work["open_interest"]
        )
        
        # Apply sign convention: Calls positive, Puts negative
        work["gex"] = np.where(
            work["option_type"].str.lower() == "put",
            -work["gex"],
            work["gex"]
        )
        
        # Separate calls and puts for aggregation
        calls = work[work["option_type"].str.lower() == "call"]
        puts = work[work["option_type"].str.lower() == "put"]
        
        # Aggregate by strike
        call_agg = calls.groupby("strike").agg({
            "gex": "sum",
            "open_interest": "sum",
            "gamma_valid": "sum",
            "oi_valid": "sum"
        }).rename(columns={
            "gex": "call_gex",
            "open_interest": "call_oi",
            "gamma_valid": "call_gamma_valid",
            "oi_valid": "call_oi_valid"
        })
        
        put_agg = puts.groupby("strike").agg({
            "gex": "sum",
            "open_interest": "sum",
            "gamma_valid": "sum",
            "oi_valid": "sum"
        }).rename(columns={
            "gex": "put_gex",
            "open_interest": "put_oi",
            "gamma_valid": "put_gamma_valid",
            "oi_valid": "put_oi_valid"
        })
        
        # Merge call and put data
        strike_df = call_agg.join(put_agg, how="outer").fillna(0)
        strike_df = strike_df.reset_index()
        
        # Compute derived columns
        strike_df["net_gex"] = strike_df["call_gex"] + strike_df["put_gex"]
        strike_df["total_oi"] = strike_df["call_oi"] + strike_df["put_oi"]
        strike_df["distance_to_spot"] = strike_df["strike"] - spot
        strike_df["distance_to_spot_pct"] = (strike_df["strike"] - spot) / spot
        
        # Gamma availability percentage per strike
        total_contracts = (
            strike_df["call_gamma_valid"] + strike_df["put_gamma_valid"] +
            (strike_df["call_oi"] > 0).astype(int) - strike_df["call_gamma_valid"] +
            (strike_df["put_oi"] > 0).astype(int) - strike_df["put_gamma_valid"]
        )
        valid_gamma = strike_df["call_gamma_valid"] + strike_df["put_gamma_valid"]
        strike_df["gamma_available_pct"] = np.where(
            total_contracts > 0,
            valid_gamma / total_contracts,
            0
        )
        
        # Sort by strike
        strike_df = strike_df.sort_values("strike").reset_index(drop=True)
        
        logger.debug(f"Computed GEX for {len(strike_df)} strikes")
        return strike_df
    
    def find_call_wall(self, strike_df: pd.DataFrame) -> Optional[float]:
        """
        Identify Call Wall: strike with maximum positive call_gex.
        
        The call wall represents significant resistance where 
        dealer hedging activity is concentrated.
        """
        if strike_df.empty or "call_gex" not in strike_df.columns:
            return None
        
        valid = strike_df[strike_df["call_gex"] > 0]
        if valid.empty:
            return None
        
        idx = valid["call_gex"].idxmax()
        return float(strike_df.loc[idx, "strike"])
    
    def find_put_wall(self, strike_df: pd.DataFrame) -> Optional[float]:
        """
        Identify Put Wall: strike with maximum absolute put_gex (most negative).
        
        The put wall represents significant support where 
        dealer hedging activity is concentrated.
        """
        if strike_df.empty or "put_gex" not in strike_df.columns:
            return None
        
        valid = strike_df[strike_df["put_gex"] < 0]
        if valid.empty:
            return None
        
        # Most negative = minimum value
        idx = valid["put_gex"].idxmin()
        return float(strike_df.loc[idx, "strike"])
    
    def find_flip_strike(
        self, 
        strike_df: pd.DataFrame,
        spot: float
    ) -> tuple[Optional[float], str]:
        """
        Identify Gamma Flip Strike where net_gex crosses zero.
        
        Methods:
        1. zero_crossing: Find where net_gex sign changes between adjacent strikes
        2. nearest_zero: If no crossing, find strike closest to zero net_gex
        
        Returns:
            Tuple of (flip_strike, method_used)
        """
        if strike_df.empty or "net_gex" not in strike_df.columns:
            return None, "none"
        
        df = strike_df.sort_values("strike").reset_index(drop=True)
        
        # Method 1: Find zero crossings
        signs = np.sign(df["net_gex"].values)
        sign_changes = np.where(np.diff(signs) != 0)[0]
        
        if len(sign_changes) > 0:
            # Find crossing nearest to spot
            crossings = []
            for idx in sign_changes:
                strike_low = df.loc[idx, "strike"]
                strike_high = df.loc[idx + 1, "strike"]
                gex_low = df.loc[idx, "net_gex"]
                gex_high = df.loc[idx + 1, "net_gex"]
                
                # Linear interpolation for exact crossing
                if gex_high != gex_low:
                    ratio = abs(gex_low) / (abs(gex_low) + abs(gex_high))
                    flip = strike_low + ratio * (strike_high - strike_low)
                else:
                    flip = (strike_low + strike_high) / 2
                
                crossings.append(flip)
            
            # Return crossing nearest to spot
            crossings = np.array(crossings)
            nearest_idx = np.argmin(np.abs(crossings - spot))
            return float(crossings[nearest_idx]), "zero_crossing"
        
        # Method 2: Nearest to zero (no sign change found)
        abs_gex = df["net_gex"].abs()
        if abs_gex.sum() == 0:
            return None, "none"
        
        min_idx = abs_gex.idxmin()
        return float(df.loc[min_idx, "strike"]), "nearest_zero"
    
    def compute_confidence(
        self,
        df: pd.DataFrame,
        strike_df: pd.DataFrame,
        spot: float
    ) -> tuple[float, dict]:
        """
        Compute confidence score for GEX analysis.
        
        Components:
        1. gamma_coverage: % of contracts with valid gamma (weight: 0.4)
        2. oi_gamma_coverage: % of OI with valid gamma (weight: 0.3)
        3. spot_concentration: OI concentration near spot (weight: 0.2)
        4. strike_density: Number of strikes near spot (weight: 0.1)
        
        Returns:
            Tuple of (score 0-1, component breakdown)
        """
        components = {}
        
        # 1. Gamma coverage (row-based)
        total_rows = len(df)
        if total_rows > 0:
            valid_gamma = df["gamma"].notna().sum()
            components["gamma_coverage"] = valid_gamma / total_rows
        else:
            components["gamma_coverage"] = 0.0
        
        # 2. OI-weighted gamma coverage
        total_oi = df["open_interest"].fillna(0).sum()
        if total_oi > 0:
            valid_mask = df["gamma"].notna() & df["open_interest"].notna()
            oi_with_gamma = df.loc[valid_mask, "open_interest"].sum()
            components["oi_gamma_coverage"] = oi_with_gamma / total_oi
        else:
            components["oi_gamma_coverage"] = 0.0
        
        # 3. OI concentration near spot (within ±5%)
        spot_low = spot * (1 - self.spot_proximity_pct)
        spot_high = spot * (1 + self.spot_proximity_pct)
        
        if not strike_df.empty and total_oi > 0:
            near_spot = strike_df[
                (strike_df["strike"] >= spot_low) & 
                (strike_df["strike"] <= spot_high)
            ]
            oi_near = near_spot["total_oi"].sum()
            components["spot_concentration"] = min(oi_near / total_oi * 2, 1.0)
        else:
            components["spot_concentration"] = 0.0
        
        # 4. Strike density near spot
        if not strike_df.empty:
            strikes_near = len(strike_df[
                (strike_df["strike"] >= spot_low) & 
                (strike_df["strike"] <= spot_high)
            ])
            # Normalize: 10+ strikes near ATM = full score
            components["strike_density"] = min(strikes_near / 10, 1.0)
        else:
            components["strike_density"] = 0.0
        
        # Weighted score
        weights = {
            "gamma_coverage": 0.4,
            "oi_gamma_coverage": 0.3,
            "spot_concentration": 0.2,
            "strike_density": 0.1
        }
        
        score = sum(
            components.get(k, 0) * w 
            for k, w in weights.items()
        )
        
        # Clamp to 0-1
        score = max(0.0, min(1.0, score))
        
        return score, components
    
    def classify_regime(
        self,
        net_gex: float,
        strike_df: pd.DataFrame,
        gamma_coverage: float
    ) -> tuple[str, str]:
        """
        Classify market regime based on net GEX.
        
        Regimes:
        - Long Gamma: Net GEX > 0 (dealers long gamma, low volatility expected)
        - Short Gamma: Net GEX < 0 (dealers short gamma, high volatility expected)
        - Neutral: Net GEX near zero
        - UNKNOWN: Insufficient data quality
        
        Returns:
            Tuple of (regime, confidence_level)
        """
        # Check data quality threshold
        if gamma_coverage < self.min_gamma_oi_coverage:
            return "UNKNOWN", "Low"
        
        if strike_df.empty:
            return "UNKNOWN", "Low"
        
        # Calculate threshold for neutral zone
        max_abs_gex = strike_df["net_gex"].abs().max()
        if max_abs_gex == 0:
            return "Neutral", "Low"
        
        neutral_threshold = max_abs_gex * self.regime_neutral_threshold
        
        # Classify
        if abs(net_gex) < neutral_threshold:
            return "Neutral", "Medium"
        elif net_gex > 0:
            confidence = "High" if abs(net_gex) > max_abs_gex * 0.5 else "Medium"
            return "Long Gamma", confidence
        else:
            confidence = "High" if abs(net_gex) > max_abs_gex * 0.5 else "Medium"
            return "Short Gamma", confidence
    
    def analyze(
        self,
        df: pd.DataFrame,
        spot: float,
        symbol: str,
        expiration: str,
        data_timestamp: Optional[datetime] = None
    ) -> tuple[pd.DataFrame, GEXContext]:
        """
        Full GEX analysis pipeline.
        
        Args:
            df: Normalized options DataFrame from Phase 1
            spot: Current underlying spot price
            symbol: Underlying symbol
            expiration: Option expiration date
            data_timestamp: When the data was captured
            
        Returns:
            Tuple of (strike_df, GEXContext)
        """
        asof = datetime.utcnow()
        warnings = []
        
        # Validate inputs
        if df is None or df.empty:
            logger.error("Empty DataFrame provided to GEX analysis")
            raise ValueError("Cannot analyze empty options chain")
        
        if spot <= 0:
            raise ValueError(f"Invalid spot price: {spot}")
        
        # Compute data age
        if data_timestamp:
            data_age = (asof - data_timestamp).total_seconds()
        else:
            data_age = -1  # Unknown
            warnings.append("Data timestamp not provided")
        
        # Compute strike-level GEX
        strike_df = self.compute_strike_gex(df, spot)
        
        if strike_df.empty:
            raise ValueError("GEX computation produced empty result")
        
        # Calculate totals
        call_gex_total = strike_df["call_gex"].sum()
        put_gex_total = strike_df["put_gex"].sum()
        net_gex_total = strike_df["net_gex"].sum()
        
        # Find key levels
        call_wall = self.find_call_wall(strike_df)
        put_wall = self.find_put_wall(strike_df)
        flip_strike, flip_method = self.find_flip_strike(strike_df, spot)
        
        # Compute confidence
        confidence_score, confidence_components = self.compute_confidence(
            df, strike_df, spot
        )
        
        # Data quality metrics
        gamma_coverage = confidence_components.get("gamma_coverage", 0)
        oi_gamma_coverage = confidence_components.get("oi_gamma_coverage", 0)
        
        # Add quality warnings
        if gamma_coverage < self.min_gamma_oi_coverage:
            warnings.append(
                f"Low gamma coverage: {gamma_coverage:.1%} "
                f"(threshold: {self.min_gamma_oi_coverage:.0%})"
            )
        
        if data_age > 300:  # > 5 minutes
            warnings.append(f"Stale data: {data_age:.0f}s old")
        
        if call_wall is None:
            warnings.append("Call wall not identified")
        if put_wall is None:
            warnings.append("Put wall not identified")
        
        # Classify regime
        regime, regime_confidence = self.classify_regime(
            net_gex_total, strike_df, oi_gamma_coverage
        )
        
        if regime == "UNKNOWN":
            warnings.append("Regime unknown due to insufficient data quality")
        
        # Build context object
        context = GEXContext(
            symbol=symbol,
            expiration=expiration,
            spot=spot,
            asof_timestamp=asof,
            data_timestamp=data_timestamp,
            data_age_seconds=data_age,
            net_gex_total=net_gex_total,
            call_gex_total=call_gex_total,
            put_gex_total=put_gex_total,
            regime=regime,
            regime_confidence=regime_confidence,
            call_wall_strike=call_wall,
            put_wall_strike=put_wall,
            flip_strike=flip_strike,
            flip_method=flip_method,
            confidence_score=confidence_score,
            confidence_components=confidence_components,
            total_contracts=len(df),
            gamma_coverage_pct=gamma_coverage,
            oi_weighted_gamma_coverage_pct=oi_gamma_coverage,
            warnings=warnings
        )
        
        logger.info(
            f"GEX Analysis complete: {symbol} exp={expiration} | "
            f"Regime={regime} | Net GEX={net_gex_total:,.0f}"
        )
        
        return strike_df, context


def format_gex_report(context: GEXContext, strike_df: pd.DataFrame = None) -> str:
    """
    Format GEX context as professional console report.
    
    All values labeled as ESTIMATED.
    """
    lines = []
    width = 65
    
    lines.append("=" * width)
    lines.append(" GEX ANALYSIS REPORT (ESTIMATED)")
    lines.append("=" * width)
    
    # Header info
    lines.append(f"  Symbol:          {context.symbol}")
    lines.append(f"  Expiration:      {context.expiration}")
    lines.append(f"  Spot Price:      ${context.spot:,.2f}")
    lines.append("")
    
    # Timestamps
    lines.append("-" * width)
    lines.append(" TIMESTAMPS")
    lines.append("-" * width)
    lines.append(f"  Analysis Time:   {context.asof_timestamp.strftime('%Y-%m-%d %H:%M:%S')} UTC")
    if context.data_timestamp:
        lines.append(f"  Data Time:       {context.data_timestamp.strftime('%Y-%m-%d %H:%M:%S')} UTC")
    lines.append(f"  Data Age:        {context.data_age_seconds:.0f} seconds")
    lines.append("")
    
    # Regime
    lines.append("-" * width)
    lines.append(" REGIME CLASSIFICATION (ESTIMATED)")
    lines.append("-" * width)
    lines.append(f"  Regime:          {context.regime}")
    lines.append(f"  Confidence:      {context.regime_confidence}")
    lines.append("")
    
    # Key Levels
    lines.append("-" * width)
    lines.append(" KEY LEVELS (ESTIMATED)")
    lines.append("-" * width)
    
    if context.call_wall_strike:
        dist = ((context.call_wall_strike - context.spot) / context.spot) * 100
        lines.append(f"  Call Wall:       ${context.call_wall_strike:,.0f} ({dist:+.1f}% from spot)")
    else:
        lines.append("  Call Wall:       Not identified")
    
    if context.put_wall_strike:
        dist = ((context.put_wall_strike - context.spot) / context.spot) * 100
        lines.append(f"  Put Wall:        ${context.put_wall_strike:,.0f} ({dist:+.1f}% from spot)")
    else:
        lines.append("  Put Wall:        Not identified")
    
    if context.flip_strike:
        dist = ((context.flip_strike - context.spot) / context.spot) * 100
        lines.append(f"  Flip Strike:     ${context.flip_strike:,.1f} ({dist:+.1f}% from spot)")
        lines.append(f"  Flip Method:     {context.flip_method}")
    else:
        lines.append("  Flip Strike:     Not identified")
    lines.append("")
    
    # GEX Totals
    lines.append("-" * width)
    lines.append(" GEX TOTALS (ESTIMATED)")
    lines.append("-" * width)
    lines.append(f"  Net GEX:         {context.net_gex_total:>15,.0f}")
    lines.append(f"  Call GEX:        {context.call_gex_total:>15,.0f}")
    lines.append(f"  Put GEX:         {context.put_gex_total:>15,.0f}")
    lines.append("")
    
    # Data Quality
    lines.append("-" * width)
    lines.append(" DATA QUALITY")
    lines.append("-" * width)
    lines.append(f"  Total Contracts: {context.total_contracts:,}")
    lines.append(f"  Gamma Coverage:  {context.gamma_coverage_pct:.1%}")
    lines.append(f"  OI+Gamma Cover:  {context.oi_weighted_gamma_coverage_pct:.1%}")
    lines.append(f"  Confidence:      {context.confidence_score:.2f}")
    lines.append("")
    
    # Confidence breakdown
    lines.append("  Confidence Components:")
    for comp, val in context.confidence_components.items():
        lines.append(f"    - {comp}: {val:.2f}")
    lines.append("")
    
    # Warnings
    if context.warnings:
        lines.append("-" * width)
        lines.append(" WARNINGS")
        lines.append("-" * width)
        for w in context.warnings:
            lines.append(f"  ⚠ {w}")
        lines.append("")
    
    # Disclaimer
    lines.append("=" * width)
    lines.append(" DISCLAIMER: All GEX values are ESTIMATES based on available")
    lines.append(" open interest and Greeks. Actual dealer positioning unknown.")
    lines.append("=" * width)
    
    return "\n".join(lines)
