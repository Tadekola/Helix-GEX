"""
Structure Advisory Engine.

Phase 4.1 Implementation - Hardened Framework Guidance
- Maps GEX regime + volatility context to appropriate structure families
- Provides rationale and risk descriptions
- Advisory-readiness gating separate from eligibility
- Per-structure rejection explanations
- IV source traceability
- Hypothetical mode support
- NO strikes, deltas, sizing, or execution logic

GOVERNANCE: This module operates under the Strategy Charter (docs/STRATEGY_CHARTER.md).
- Only structures enumerated in STRUCTURE_CATALOG are allowed
- All excluded structures (naked options, short straddles, synthetics, etc.) are forbidden
- Any addition requires charter amendment, review, and test coverage
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Dict, Any
from enum import Enum

from src.core.gex import GEXContext
from src.core.eligibility import EligibilityDecision

logger = logging.getLogger(__name__)


# ============================================================================
# ENUMS AND CONSTANTS
# ============================================================================

class VolatilityLabel(Enum):
    """Volatility regime classification."""
    LOW = "Low"
    NORMAL = "Normal"
    HIGH = "High"
    EXTREME = "Extreme"
    UNKNOWN = "Unknown"


class IVConfidence(Enum):
    """IV source confidence level."""
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class RiskProfile(Enum):
    """Structure risk profile classification."""
    LIMITED = "Limited Risk"
    ASYMMETRIC = "Asymmetric"
    CONVEX = "Convex"
    DEFINED = "Defined Risk"


# Advisory Readiness Defaults
DEFAULT_MIN_ADVISORY_CONFIDENCE = 0.70
DEFAULT_MAX_ADVISORY_DATA_AGE = 300  # seconds
DEFAULT_MIN_REGIME_FIT_SCORE = 0.50


# ============================================================================
# DATA CLASSES
# ============================================================================

@dataclass
class VolatilityContext:
    """IV source traceability object."""
    iv_value: float
    iv_source: str  # e.g., "tradier.greeks.mid_iv", "fallback_estimate"
    iv_method: str  # "percentile", "absolute", "fallback"
    iv_label: VolatilityLabel
    iv_confidence: IVConfidence
    iv_percentile: Optional[float] = None
    
    def to_dict(self) -> dict:
        return {
            "iv_value": self.iv_value,
            "iv_source": self.iv_source,
            "iv_method": self.iv_method,
            "iv_label": self.iv_label.value,
            "iv_confidence": self.iv_confidence.value,
            "iv_percentile": self.iv_percentile
        }


@dataclass
class StructureEvaluation:
    """Per-structure evaluation result with full traceability."""
    name: str
    considered: bool
    accepted: bool
    fit_score: float
    rationale: str
    rejection_reasons: List[str]
    key_risks: List[str]
    risk_profile: str
    category: str
    
    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "considered": self.considered,
            "accepted": self.accepted,
            "fit_score": self.fit_score,
            "rationale": self.rationale,
            "rejection_reasons": self.rejection_reasons,
            "key_risks": self.key_risks,
            "risk_profile": self.risk_profile,
            "category": self.category
        }


@dataclass
class AdvisoryReadiness:
    """Advisory readiness gate result."""
    ready: bool
    blocking_reasons: List[str]
    checks_performed: Dict[str, bool]
    
    def to_dict(self) -> dict:
        return {
            "ready": self.ready,
            "blocking_reasons": self.blocking_reasons,
            "checks_performed": self.checks_performed
        }


@dataclass
class StructureAdvisory:
    """Final advisory output from the engine (Phase 4.1 enhanced)."""
    advisory_ready: bool
    status: str  # "RECOMMENDED" or "NO_STRUCTURE"
    blocking_reasons: List[str]
    structures: List[StructureEvaluation]
    volatility_context: VolatilityContext
    context_summary: Dict[str, Any]
    timestamp: datetime
    is_hypothetical: bool = False
    
    @property
    def accepted_structures(self) -> List[StructureEvaluation]:
        return [s for s in self.structures if s.accepted]
    
    @property
    def rejected_structures(self) -> List[StructureEvaluation]:
        return [s for s in self.structures if s.considered and not s.accepted]
    
    @property
    def not_considered_structures(self) -> List[StructureEvaluation]:
        return [s for s in self.structures if not s.considered]
    
    def to_dict(self) -> dict:
        return {
            "advisory_ready": self.advisory_ready,
            "status": self.status,
            "blocking_reasons": self.blocking_reasons,
            "structures": [s.to_dict() for s in self.structures],
            "volatility_context": self.volatility_context.to_dict(),
            "context_summary": self.context_summary,
            "timestamp": self.timestamp.isoformat(),
            "is_hypothetical": self.is_hypothetical
        }


# ============================================================================
# STRUCTURE DEFINITIONS (Config-Driven)
# ============================================================================

STRUCTURE_CATALOG = {
    # Neutral / Income-Oriented
    "Iron Condor": {
        "category": "Neutral/Income",
        "risk_profile": RiskProfile.LIMITED.value,
        "description": "Sell OTM call spread + OTM put spread. Profits from range-bound movement.",
        "ideal_regimes": ["Long Gamma"],
        "avoid_regimes": ["Short Gamma"],
        "vol_preference": ["Normal", "High"],
        "key_risks": [
            "Sudden volatility expansion",
            "Wall breach causing directional move",
            "Pin risk near short strikes"
        ],
        "avoid_conditions": [
            "Spot within 0.5% of either wall",
            "IV percentile below 20",
            "Short Gamma regime with high confidence"
        ]
    },
    "Iron Fly": {
        "category": "Neutral/Income",
        "risk_profile": RiskProfile.LIMITED.value,
        "description": "ATM straddle sold with OTM wings for protection. Max profit if spot pins at center.",
        "ideal_regimes": ["Long Gamma"],
        "avoid_regimes": ["Short Gamma"],
        "vol_preference": ["High"],
        "key_risks": [
            "Any directional move away from center",
            "Volatility expansion",
            "Gap risk overnight"
        ],
        "avoid_conditions": [
            "Spot not near a significant GEX level",
            "Low IV environment",
            "Short Gamma or Neutral regime"
        ]
    },
    "Call Ratio (Defined-Risk)": {
        "category": "Neutral/Income",
        "risk_profile": RiskProfile.DEFINED.value,
        "description": "Buy 1 call, sell 2+ calls at higher strike with protective wing. Profits from mild bullish move.",
        "ideal_regimes": ["Long Gamma"],
        "avoid_regimes": ["Short Gamma"],
        "vol_preference": ["Normal", "High"],
        "key_risks": [
            "Strong upside breakout beyond short strikes",
            "Volatility crush on long leg"
        ],
        "avoid_conditions": [
            "Strong bullish momentum expected",
            "Spot approaching call wall rapidly",
            "Low confidence regime classification"
        ]
    },
    "Put Ratio (Defined-Risk)": {
        "category": "Neutral/Income",
        "risk_profile": RiskProfile.DEFINED.value,
        "description": "Buy 1 put, sell 2+ puts at lower strike with protective wing. Profits from mild bearish move.",
        "ideal_regimes": ["Long Gamma"],
        "avoid_regimes": ["Short Gamma"],
        "vol_preference": ["Normal", "High"],
        "key_risks": [
            "Strong downside breakout beyond short strikes",
            "Volatility crush on long leg"
        ],
        "avoid_conditions": [
            "Strong bearish momentum expected",
            "Spot approaching put wall rapidly",
            "Low confidence regime classification"
        ]
    },
    
    # Directional / Convex
    "Broken Wing Butterfly": {
        "category": "Directional/Convex",
        "risk_profile": RiskProfile.ASYMMETRIC.value,
        "description": "Butterfly with unequal wings. Provides directional bias with limited risk.",
        "ideal_regimes": ["Short Gamma"],
        "avoid_regimes": ["Long Gamma"],
        "vol_preference": ["Normal", "Low"],
        "key_risks": [
            "Move in wrong direction",
            "Volatility expansion in wrong direction",
            "Time decay if spot doesn't reach target zone"
        ],
        "avoid_conditions": [
            "Long Gamma regime (mean-reversion likely)",
            "Extremely high IV (better structures available)",
            "Neutral regime with low confidence"
        ]
    },
    "Long Call Spread": {
        "category": "Directional/Convex",
        "risk_profile": RiskProfile.LIMITED.value,
        "description": "Buy lower strike call, sell higher strike call. Defined-risk bullish position.",
        "ideal_regimes": ["Short Gamma"],
        "avoid_regimes": [],
        "vol_preference": ["Normal", "Low"],
        "key_risks": [
            "Downside move (full premium loss)",
            "Volatility crush before expiration",
            "Time decay if spot stalls"
        ],
        "avoid_conditions": [
            "Spot above call wall (resistance likely)",
            "Extremely high IV (expensive entry)",
            "Strong Long Gamma pinning expected"
        ]
    },
    "Long Put Spread": {
        "category": "Directional/Convex",
        "risk_profile": RiskProfile.LIMITED.value,
        "description": "Buy higher strike put, sell lower strike put. Defined-risk bearish position.",
        "ideal_regimes": ["Short Gamma"],
        "avoid_regimes": [],
        "vol_preference": ["Normal", "Low"],
        "key_risks": [
            "Upside move (full premium loss)",
            "Volatility crush before expiration",
            "Time decay if spot stalls"
        ],
        "avoid_conditions": [
            "Spot below put wall (support likely)",
            "Extremely high IV (expensive entry)",
            "Strong Long Gamma pinning expected"
        ]
    },
    "Long Straddle": {
        "category": "Directional/Convex",
        "risk_profile": RiskProfile.CONVEX.value,
        "description": "Buy ATM call and put. Profits from large move in either direction.",
        "ideal_regimes": ["Short Gamma"],
        "avoid_regimes": ["Long Gamma", "Neutral"],
        "vol_preference": ["Low", "Normal"],
        "key_risks": [
            "Time decay (theta burn)",
            "Volatility crush after entry",
            "Spot pins near strike"
        ],
        "avoid_conditions": [
            "High IV (expensive entry, vol crush likely)",
            "Long Gamma regime (pinning expected)",
            "Low confidence in Short Gamma regime"
        ],
        "requires_justification": True
    },
    "Long Strangle": {
        "category": "Directional/Convex",
        "risk_profile": RiskProfile.CONVEX.value,
        "description": "Buy OTM call and OTM put. Profits from large move beyond either strike.",
        "ideal_regimes": ["Short Gamma"],
        "avoid_regimes": ["Long Gamma", "Neutral"],
        "vol_preference": ["Low"],
        "key_risks": [
            "Time decay (severe theta burn)",
            "Volatility crush",
            "Spot stays within range"
        ],
        "avoid_conditions": [
            "High IV environment",
            "Long Gamma regime",
            "Normal volatility (insufficient edge)"
        ],
        "requires_justification": True
    },
    
    # Time / Volatility
    "Calendar Spread": {
        "category": "Time/Volatility",
        "risk_profile": RiskProfile.LIMITED.value,
        "description": "Sell near-term option, buy same-strike longer-term option. Profits from time decay differential.",
        "ideal_regimes": ["Long Gamma", "Neutral"],
        "avoid_regimes": ["Short Gamma"],
        "vol_preference": ["Normal", "High"],
        "key_risks": [
            "Large directional move away from strike",
            "Term structure inversion",
            "Early assignment risk on short leg"
        ],
        "avoid_conditions": [
            "Short Gamma regime (breakouts likely)",
            "Flat or inverted term structure",
            "Very low IV (limited premium)"
        ]
    },
    "Diagonal Spread": {
        "category": "Time/Volatility",
        "risk_profile": RiskProfile.LIMITED.value,
        "description": "Sell near-term OTM option, buy longer-term option at different strike. Directional calendar.",
        "ideal_regimes": ["Long Gamma", "Neutral"],
        "avoid_regimes": ["Short Gamma"],
        "vol_preference": ["Normal", "High"],
        "key_risks": [
            "Move against directional bias",
            "Term structure changes",
            "Assignment risk"
        ],
        "avoid_conditions": [
            "Short Gamma regime",
            "Extremely low IV",
            "Unclear directional bias"
        ]
    }
}


# ============================================================================
# VOLATILITY CLASSIFICATION
# ============================================================================

def classify_volatility(iv: float, iv_percentile: Optional[float] = None) -> VolatilityLabel:
    """
    Classify volatility level based on IV or IV percentile.
    
    Args:
        iv: Raw implied volatility (e.g., 0.20 for 20%)
        iv_percentile: IV percentile rank (0-100) if available
    
    Returns:
        VolatilityLabel enum
    """
    if iv is None or iv <= 0:
        return VolatilityLabel.UNKNOWN
    
    # Prefer percentile if available
    if iv_percentile is not None:
        if iv_percentile < 20:
            return VolatilityLabel.LOW
        elif iv_percentile < 50:
            return VolatilityLabel.NORMAL
        elif iv_percentile < 80:
            return VolatilityLabel.HIGH
        else:
            return VolatilityLabel.EXTREME
    
    # Fallback to absolute IV thresholds
    if iv < 0.15:
        return VolatilityLabel.LOW
    elif iv < 0.30:
        return VolatilityLabel.NORMAL
    elif iv < 0.50:
        return VolatilityLabel.HIGH
    else:
        return VolatilityLabel.EXTREME


def build_volatility_context(
    iv: float,
    iv_source: str = "unknown",
    iv_percentile: Optional[float] = None
) -> VolatilityContext:
    """
    Build IV context with source traceability.
    
    Args:
        iv: Raw implied volatility
        iv_source: Source identifier (e.g., "tradier.greeks.mid_iv")
        iv_percentile: IV percentile rank if available
    
    Returns:
        VolatilityContext with confidence assessment
    """
    # Determine method and confidence
    if iv_percentile is not None:
        iv_method = "percentile"
        iv_confidence = IVConfidence.HIGH
    elif iv_source.startswith("tradier"):
        iv_method = "absolute"
        iv_confidence = IVConfidence.MEDIUM
    elif iv_source == "fallback_estimate" or iv_source == "unknown":
        iv_method = "fallback"
        iv_confidence = IVConfidence.LOW
    else:
        iv_method = "absolute"
        iv_confidence = IVConfidence.MEDIUM
    
    iv_label = classify_volatility(iv, iv_percentile)
    
    # Downgrade confidence if label is UNKNOWN
    if iv_label == VolatilityLabel.UNKNOWN:
        iv_confidence = IVConfidence.LOW
    
    return VolatilityContext(
        iv_value=iv,
        iv_source=iv_source,
        iv_method=iv_method,
        iv_label=iv_label,
        iv_confidence=iv_confidence,
        iv_percentile=iv_percentile
    )


# ============================================================================
# STRUCTURE ADVISORY ENGINE (Phase 4.1 Enhanced)
# ============================================================================

class StructureAdvisoryEngine:
    """
    Maps GEX regime and volatility context to appropriate option structure families.
    
    Phase 4.1 enhancements:
    - Separate advisory-readiness gate
    - Per-structure rejection explanations
    - IV source traceability
    - Hypothetical mode support
    """
    
    def __init__(
        self,
        min_advisory_confidence: float = DEFAULT_MIN_ADVISORY_CONFIDENCE,
        max_advisory_data_age: int = DEFAULT_MAX_ADVISORY_DATA_AGE,
        min_regime_fit_score: float = DEFAULT_MIN_REGIME_FIT_SCORE
    ):
        """
        Initialize the advisory engine.
        
        Args:
            min_advisory_confidence: Minimum GEX confidence for advisory readiness
            max_advisory_data_age: Maximum data age in seconds for advisory readiness
            min_regime_fit_score: Minimum fit score to accept a structure
        """
        self.min_confidence = min_advisory_confidence
        self.max_data_age = max_advisory_data_age
        self.min_fit_score = min_regime_fit_score
        self.catalog = STRUCTURE_CATALOG
        
        logger.info("StructureAdvisoryEngine initialized (Phase 4.1)")
    
    def check_advisory_readiness(
        self,
        gex_context: GEXContext,
        vol_context: VolatilityContext,
        eligibility: EligibilityDecision
    ) -> AdvisoryReadiness:
        """
        Check if advisory is ready to proceed (separate from eligibility).
        
        This gate ensures data quality is sufficient for structure recommendations.
        """
        blocking_reasons = []
        checks = {}
        
        # 1. Eligibility must be ELIGIBLE
        checks["eligibility_passed"] = eligibility.eligibility_status == "ELIGIBLE"
        if not checks["eligibility_passed"]:
            blocking_reasons.append(f"Eligibility status is {eligibility.eligibility_status}")
        
        # 2. Confidence threshold
        checks["confidence_sufficient"] = gex_context.confidence_score >= self.min_confidence
        if not checks["confidence_sufficient"]:
            blocking_reasons.append(
                f"GEX confidence {gex_context.confidence_score:.2f} < {self.min_confidence}"
            )
        
        # 3. Volatility label must not be UNKNOWN
        checks["volatility_known"] = vol_context.iv_label != VolatilityLabel.UNKNOWN
        if not checks["volatility_known"]:
            blocking_reasons.append("Volatility label is UNKNOWN")
        
        # 4. IV confidence must not be LOW
        checks["iv_confidence_ok"] = vol_context.iv_confidence != IVConfidence.LOW
        if not checks["iv_confidence_ok"]:
            blocking_reasons.append(
                f"IV confidence LOW (source: {vol_context.iv_source})"
            )
        
        # 5. Call wall must exist
        checks["call_wall_present"] = gex_context.call_wall_strike is not None
        if not checks["call_wall_present"]:
            blocking_reasons.append("Call wall not identified")
        
        # 6. Put wall must exist
        checks["put_wall_present"] = gex_context.put_wall_strike is not None
        if not checks["put_wall_present"]:
            blocking_reasons.append("Put wall not identified")
        
        # 7. Flip strike must exist
        checks["flip_strike_present"] = gex_context.flip_strike is not None
        if not checks["flip_strike_present"]:
            blocking_reasons.append("Flip strike not identified")
        
        # 8. Data age check
        checks["data_fresh"] = gex_context.data_age_seconds <= self.max_data_age
        if not checks["data_fresh"]:
            blocking_reasons.append(
                f"Data too old: {gex_context.data_age_seconds:.0f}s > {self.max_data_age}s"
            )
        
        # 9. Check for critical warnings
        critical_warnings = [w for w in gex_context.warnings if "UNKNOWN" in w or "coverage" in w.lower()]
        checks["no_critical_warnings"] = len(critical_warnings) == 0
        if not checks["no_critical_warnings"]:
            for w in critical_warnings:
                blocking_reasons.append(f"Critical warning: {w}")
        
        # 10. Regime must not be UNKNOWN
        checks["regime_known"] = gex_context.regime != "UNKNOWN"
        if not checks["regime_known"]:
            blocking_reasons.append("Regime is UNKNOWN")
        
        ready = len(blocking_reasons) == 0
        
        return AdvisoryReadiness(
            ready=ready,
            blocking_reasons=blocking_reasons,
            checks_performed=checks
        )
    
    def advise(
        self,
        eligibility: EligibilityDecision,
        gex_context: GEXContext,
        iv: float,
        iv_source: str = "tradier.greeks.mid_iv",
        iv_percentile: Optional[float] = None,
        hypothetical: bool = False
    ) -> StructureAdvisory:
        """
        Generate structure advisory based on eligibility, GEX context, and volatility.
        
        Args:
            eligibility: Phase 3 eligibility decision
            gex_context: Phase 2 GEX context
            iv: Current ATM implied volatility
            iv_source: Source of IV data for traceability
            iv_percentile: IV percentile rank (optional, improves accuracy)
            hypothetical: If True, bypass eligibility for hypothetical analysis
        
        Returns:
            StructureAdvisory with recommendations or NO_STRUCTURE
        """
        timestamp = datetime.utcnow()
        
        # Build volatility context with traceability
        vol_context = build_volatility_context(iv, iv_source, iv_percentile)
        
        # Build context summary
        context = self._build_context_summary(gex_context, vol_context)
        
        # Check advisory readiness
        readiness = self.check_advisory_readiness(gex_context, vol_context, eligibility)
        
        # Handle non-ready state
        if not readiness.ready and not hypothetical:
            # Create NOT_CONSIDERED evaluations for all structures
            structures = self._create_not_considered_evaluations(readiness.blocking_reasons)
            
            return StructureAdvisory(
                advisory_ready=False,
                status="NO_STRUCTURE",
                blocking_reasons=readiness.blocking_reasons,
                structures=structures,
                volatility_context=vol_context,
                context_summary=context,
                timestamp=timestamp,
                is_hypothetical=False
            )
        
        # Hypothetical mode: proceed with evaluation but mark output
        is_hypothetical = hypothetical and not readiness.ready
        
        # Handle Neutral regime (still evaluate but will reject most)
        if gex_context.regime == "Neutral":
            structures = self._evaluate_all_structures(gex_context, vol_context)
            return StructureAdvisory(
                advisory_ready=readiness.ready,
                status="NO_STRUCTURE",
                blocking_reasons=["Neutral regime - no clear edge"],
                structures=structures,
                volatility_context=vol_context,
                context_summary=context,
                timestamp=timestamp,
                is_hypothetical=is_hypothetical
            )
        
        # Evaluate all structures with full explanations
        structures = self._evaluate_all_structures(gex_context, vol_context)
        
        # Determine final status
        accepted = [s for s in structures if s.accepted]
        
        if accepted:
            status = "RECOMMENDED"
            blocking = []
        else:
            status = "NO_STRUCTURE"
            blocking = ["No structures meet regime/volatility criteria"]
        
        return StructureAdvisory(
            advisory_ready=readiness.ready,
            status=status,
            blocking_reasons=blocking,
            structures=structures,
            volatility_context=vol_context,
            context_summary=context,
            timestamp=timestamp,
            is_hypothetical=is_hypothetical
        )
    
    def _evaluate_all_structures(
        self,
        ctx: GEXContext,
        vol_ctx: VolatilityContext
    ) -> List[StructureEvaluation]:
        """Evaluate all structures with full rejection explanations."""
        evaluations = []
        
        for name, spec in self.catalog.items():
            eval_result = self._evaluate_structure(name, spec, ctx, vol_ctx)
            evaluations.append(eval_result)
        
        # Sort: accepted first (by fit_score desc), then rejected, then not considered
        evaluations.sort(
            key=lambda x: (x.accepted, x.considered, x.fit_score),
            reverse=True
        )
        
        return evaluations
    
    def _evaluate_structure(
        self,
        name: str,
        spec: dict,
        ctx: GEXContext,
        vol_ctx: VolatilityContext
    ) -> StructureEvaluation:
        """
        Evaluate a single structure with full traceability.
        
        Returns StructureEvaluation with considered, accepted, and rejection_reasons.
        """
        rejection_reasons = []
        rationale_parts = []
        fit_score = 0.0
        considered = True
        
        # 1. Regime compatibility check
        if ctx.regime in spec.get("avoid_regimes", []):
            rejection_reasons.append(f"Incompatible with {ctx.regime} regime")
            considered = False
        elif ctx.regime in spec["ideal_regimes"]:
            fit_score += 0.50
            rationale_parts.append(f"Ideal for {ctx.regime} regime")
        else:
            fit_score += 0.25
            rationale_parts.append(f"Acceptable in {ctx.regime} regime")
        
        # 2. Volatility fit
        if vol_ctx.iv_label.value in spec["vol_preference"]:
            fit_score += 0.30
            rationale_parts.append(f"{vol_ctx.iv_label.value} IV environment favorable")
        elif vol_ctx.iv_label == VolatilityLabel.EXTREME:
            if name in ["Long Straddle", "Long Strangle"]:
                rejection_reasons.append("IV too high for long-vol structure (crush likely)")
            elif name in ["Iron Condor", "Iron Fly"]:
                fit_score += 0.20  # Actually good for short vol
                rationale_parts.append("High IV favorable for premium collection")
            else:
                fit_score += 0.10
        elif vol_ctx.iv_label == VolatilityLabel.LOW:
            if name in ["Iron Condor", "Iron Fly", "Calendar Spread"]:
                rejection_reasons.append("IV too low for premium collection strategy")
            else:
                fit_score += 0.15
        else:
            fit_score += 0.15
        
        # 3. Special justification requirements
        if spec.get("requires_justification"):
            if ctx.regime != "Short Gamma" or ctx.regime_confidence != "High":
                rejection_reasons.append(
                    "Requires High-confidence Short Gamma (explicit justification)"
                )
            else:
                rationale_parts.append("High-confidence Short Gamma justifies convex structure")
        
        # 4. Wall proximity for income structures
        if name in ["Iron Condor", "Iron Fly", "Call Ratio (Defined-Risk)", "Put Ratio (Defined-Risk)"]:
            if ctx.call_wall_strike and ctx.put_wall_strike:
                call_dist = abs(ctx.call_wall_strike - ctx.spot) / ctx.spot
                put_dist = abs(ctx.put_wall_strike - ctx.spot) / ctx.spot
                
                if call_dist < 0.005:
                    rejection_reasons.append(f"Spot within {call_dist:.2%} of call wall (pin risk)")
                elif put_dist < 0.005:
                    rejection_reasons.append(f"Spot within {put_dist:.2%} of put wall (pin risk)")
                else:
                    fit_score += 0.20
                    rationale_parts.append("Spot positioned between walls with buffer")
            else:
                rejection_reasons.append("Wall levels not available for proximity check")
        else:
            fit_score += 0.10
        
        # Determine acceptance
        accepted = (
            considered and
            len(rejection_reasons) == 0 and
            fit_score >= self.min_fit_score
        )
        
        # Add fit score rejection if that's the only issue
        if considered and len(rejection_reasons) == 0 and fit_score < self.min_fit_score:
            rejection_reasons.append(f"Fit score {fit_score:.2f} below threshold {self.min_fit_score}")
        
        rationale = ". ".join(rationale_parts) + "." if rationale_parts else ""
        
        return StructureEvaluation(
            name=name,
            considered=considered,
            accepted=accepted,
            fit_score=fit_score,
            rationale=rationale,
            rejection_reasons=rejection_reasons,
            key_risks=spec["key_risks"],
            risk_profile=spec["risk_profile"],
            category=spec["category"]
        )
    
    def _create_not_considered_evaluations(
        self,
        blocking_reasons: List[str]
    ) -> List[StructureEvaluation]:
        """Create NOT_CONSIDERED evaluations for all structures when advisory not ready."""
        evaluations = []
        reason = "Advisory readiness failed"
        
        for name, spec in self.catalog.items():
            evaluations.append(StructureEvaluation(
                name=name,
                considered=False,
                accepted=False,
                fit_score=0.0,
                rationale="",
                rejection_reasons=[reason] + blocking_reasons[:1],
                key_risks=spec["key_risks"],
                risk_profile=spec["risk_profile"],
                category=spec["category"]
            ))
        
        return evaluations
    
    def _build_context_summary(
        self,
        ctx: GEXContext,
        vol_ctx: VolatilityContext
    ) -> dict:
        """Build context summary for output."""
        wall_context = {}
        if ctx.call_wall_strike:
            wall_context["call_wall"] = ctx.call_wall_strike
            wall_context["call_dist_pct"] = abs(ctx.call_wall_strike - ctx.spot) / ctx.spot
        if ctx.put_wall_strike:
            wall_context["put_wall"] = ctx.put_wall_strike
            wall_context["put_dist_pct"] = abs(ctx.put_wall_strike - ctx.spot) / ctx.spot
        if ctx.flip_strike:
            wall_context["flip_strike"] = ctx.flip_strike
        
        return {
            "symbol": ctx.symbol,
            "regime": ctx.regime,
            "regime_confidence": ctx.regime_confidence,
            "confidence_score": ctx.confidence_score,
            "spot": ctx.spot,
            "wall_context": wall_context,
            "data_age_seconds": ctx.data_age_seconds
        }


# ============================================================================
# REPORT FORMATTING (Phase 4.1 Enhanced)
# ============================================================================

def format_advisory_report(advisory: StructureAdvisory) -> str:
    """Format advisory as a professional console report with full traceability."""
    lines = []
    width = 75
    
    # Header
    if advisory.is_hypothetical:
        lines.append("!" * width)
        lines.append(" [HYPOTHETICAL] STRUCTURE ADVISORY REPORT")
        lines.append("!" * width)
    else:
        lines.append("=" * width)
        lines.append(" STRUCTURE ADVISORY REPORT")
        lines.append("=" * width)
    
    # Context Summary
    ctx = advisory.context_summary
    lines.append(f"  Symbol:            {ctx.get('symbol', 'N/A')}")
    lines.append(f"  Regime:            {ctx.get('regime', 'N/A')}")
    lines.append(f"  Confidence:        {ctx.get('confidence_score', 0):.2f}")
    lines.append(f"  Data Age:          {ctx.get('data_age_seconds', 0):.0f}s")
    lines.append("")
    
    # IV Traceability Section
    lines.append("-" * width)
    lines.append(" IV TRACEABILITY")
    lines.append("-" * width)
    vol = advisory.volatility_context
    lines.append(f"  IV Value:          {vol.iv_value:.2%}")
    lines.append(f"  IV Source:         {vol.iv_source}")
    lines.append(f"  IV Method:         {vol.iv_method}")
    lines.append(f"  IV Label:          {vol.iv_label.value}")
    lines.append(f"  IV Confidence:     {vol.iv_confidence.value}")
    if vol.iv_percentile is not None:
        lines.append(f"  IV Percentile:     {vol.iv_percentile:.0f}%")
    lines.append("")
    
    # Advisory Readiness Section
    lines.append("-" * width)
    lines.append(" ADVISORY READINESS")
    lines.append("-" * width)
    ready_status = "✓ READY" if advisory.advisory_ready else "✗ NOT READY"
    lines.append(f"  Status:            {ready_status}")
    if advisory.blocking_reasons:
        lines.append(f"  Blocking Reasons:")
        for reason in advisory.blocking_reasons:
            lines.append(f"    - {reason}")
    lines.append("")
    
    # Final Decision
    lines.append("-" * width)
    lines.append(" FINAL DECISION")
    lines.append("-" * width)
    lines.append(f"  Status:            {advisory.status}")
    lines.append("")
    
    # Structure Evaluations
    accepted = advisory.accepted_structures
    rejected = advisory.rejected_structures
    not_considered = advisory.not_considered_structures
    
    if accepted:
        lines.append("-" * width)
        lines.append(" RECOMMENDED STRUCTURES")
        lines.append("-" * width)
        for s in accepted:
            lines.append(f"  ✓ {s.name} (Fit: {s.fit_score:.0%})")
            lines.append(f"    Category:      {s.category}")
            lines.append(f"    Risk Profile:  {s.risk_profile}")
            lines.append(f"    Rationale:     {s.rationale}")
            lines.append(f"    Key Risks:")
            for risk in s.key_risks[:2]:
                lines.append(f"      - {risk}")
            lines.append("")
    
    if rejected:
        lines.append("-" * width)
        lines.append(" REJECTED STRUCTURES")
        lines.append("-" * width)
        for s in rejected:
            lines.append(f"  ✗ {s.name}")
            for reason in s.rejection_reasons:
                lines.append(f"    - {reason}")
        lines.append("")
    
    if not_considered:
        lines.append("-" * width)
        lines.append(" NOT CONSIDERED")
        lines.append("-" * width)
        for s in not_considered[:5]:
            lines.append(f"  ○ {s.name}: {s.rejection_reasons[0] if s.rejection_reasons else 'N/A'}")
        if len(not_considered) > 5:
            lines.append(f"  ... and {len(not_considered) - 5} more")
        lines.append("")
    
    # Footer
    lines.append("=" * width)
    lines.append(f" Generated: {advisory.timestamp.strftime('%Y-%m-%d %H:%M:%S')} UTC")
    if advisory.is_hypothetical:
        lines.append(" ⚠ THIS IS A HYPOTHETICAL ANALYSIS - NOT FOR LIVE TRADING")
    lines.append("=" * width)
    
    return "\n".join(lines)
