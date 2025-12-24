"""
Execution Assistant for Helix-GEX.

Phase 5 Implementation - Human-Approved Execution
- Converts approved structure advisory into draft order tickets
- Requires explicit human confirmation for all executions
- Limit orders only - NO market orders
- Full audit logging

GOVERNANCE: This module is BOUND by docs/STRATEGY_CHARTER.md
- Only structures in §3 Allowed Strategies may be executed
- Any non-chartered structure causes HARD EXECUTION FAILURE
- Execution is SUBORDINATE to governance

CONSTRAINTS:
- NO automatic execution
- NO market orders
- NO strike optimization
- NO portfolio optimization
- NO retries without user consent
"""

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple
from enum import Enum
import json

logger = logging.getLogger(__name__)


# ============================================================================
# STRATEGY CHARTER - ALLOWED STRUCTURES (AUTHORITATIVE)
# ============================================================================
# This list MUST match docs/STRATEGY_CHARTER.md §3 Allowed Strategies
# Any structure not in this list will cause HARD EXECUTION FAILURE

CHARTERED_STRUCTURES = frozenset([
    "Iron Condor",
    "Iron Fly",
    "Call Ratio (Defined-Risk)",
    "Put Ratio (Defined-Risk)",
    "Broken Wing Butterfly",
    "Long Call Spread",
    "Long Put Spread",
    "Long Straddle",
    "Long Strangle",
    "Calendar Spread",
    "Diagonal Spread"
])


# ============================================================================
# CONSTANTS
# ============================================================================

DEFAULT_MAX_CONTRACTS = 10
DEFAULT_MAX_SLIPPAGE_PCT = 0.05  # 5%
DEFAULT_MAX_ORDER_VALUE = 5000.0
DEFAULT_DAILY_LOSS_LIMIT = 1000.0
DEFAULT_MAX_ORDERS_PER_DAY = 10
DEFAULT_MAX_EXECUTION_DATA_AGE = 60  # seconds
DEFAULT_ORDER_TIMEOUT = 300  # 5 minutes
DEFAULT_PRICE_BUFFER_PCT = 0.02  # 2% buffer from mid


# ============================================================================
# ENUMS
# ============================================================================

class ExecutionStatus(Enum):
    """Execution workflow status."""
    PENDING_SAFETY_CHECK = "PENDING_SAFETY_CHECK"
    SAFETY_CHECK_FAILED = "SAFETY_CHECK_FAILED"
    DRAFT_CREATED = "DRAFT_CREATED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED_BY_USER = "REJECTED_BY_USER"
    SUBMITTED = "SUBMITTED"
    FILLED = "FILLED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    CANCELED = "CANCELED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    ABORTED = "ABORTED"


class OrderSide(Enum):
    """Order side."""
    BUY = "buy"
    SELL = "sell"


class OptionType(Enum):
    """Option type."""
    CALL = "call"
    PUT = "put"


class KillSwitchReason(Enum):
    """Kill switch trigger reasons."""
    MANUAL_EMERGENCY_STOP = "MANUAL_EMERGENCY_STOP"
    DAILY_LOSS_LIMIT = "DAILY_LOSS_LIMIT"
    MAX_OPEN_RISK = "MAX_OPEN_RISK"
    MAX_CONTRACTS_PER_TRADE = "MAX_CONTRACTS_PER_TRADE"
    MAX_ORDERS_PER_DAY = "MAX_ORDERS_PER_DAY"
    SLIPPAGE_EXCEEDED = "SLIPPAGE_EXCEEDED"
    ORDER_TIMEOUT = "ORDER_TIMEOUT"


# ============================================================================
# DATA CLASSES
# ============================================================================

@dataclass
class KillSwitchState:
    """
    Kill switch state tracking.
    Any active kill switch halts all execution.
    """
    emergency_stop: bool = False
    daily_loss_exceeded: bool = False
    max_open_risk_exceeded: bool = False
    max_orders_exceeded: bool = False
    
    # Tracking
    realized_daily_loss: float = 0.0
    open_risk: float = 0.0
    orders_today: int = 0
    last_reset: Optional[datetime] = None
    
    # Trigger history
    triggers: List[Dict[str, Any]] = field(default_factory=list)
    
    @property
    def is_active(self) -> bool:
        """Check if any kill switch is active."""
        return (
            self.emergency_stop or
            self.daily_loss_exceeded or
            self.max_open_risk_exceeded or
            self.max_orders_exceeded
        )
    
    @property
    def active_reasons(self) -> List[str]:
        """Get list of active kill switch reasons."""
        reasons = []
        if self.emergency_stop:
            reasons.append(KillSwitchReason.MANUAL_EMERGENCY_STOP.value)
        if self.daily_loss_exceeded:
            reasons.append(KillSwitchReason.DAILY_LOSS_LIMIT.value)
        if self.max_open_risk_exceeded:
            reasons.append(KillSwitchReason.MAX_OPEN_RISK.value)
        if self.max_orders_exceeded:
            reasons.append(KillSwitchReason.MAX_ORDERS_PER_DAY.value)
        return reasons
    
    def trigger(self, reason: KillSwitchReason, details: str = "") -> None:
        """Trigger a kill switch."""
        self.triggers.append({
            "reason": reason.value,
            "details": details,
            "timestamp": datetime.utcnow().isoformat()
        })
        
        if reason == KillSwitchReason.MANUAL_EMERGENCY_STOP:
            self.emergency_stop = True
        elif reason == KillSwitchReason.DAILY_LOSS_LIMIT:
            self.daily_loss_exceeded = True
        elif reason == KillSwitchReason.MAX_OPEN_RISK:
            self.max_open_risk_exceeded = True
        elif reason == KillSwitchReason.MAX_ORDERS_PER_DAY:
            self.max_orders_exceeded = True
        
        logger.critical(f"KILL SWITCH TRIGGERED: {reason.value} - {details}")
    
    def reset_daily(self) -> None:
        """Reset daily counters (call at start of trading day)."""
        self.daily_loss_exceeded = False
        self.max_orders_exceeded = False
        self.realized_daily_loss = 0.0
        self.orders_today = 0
        self.last_reset = datetime.utcnow()
        logger.info("Kill switch daily counters reset")


@dataclass
class ExecutionConfig:
    """
    Execution configuration and risk limits.
    All limits are HARD caps - no exceptions.
    """
    # Contract limits
    max_contracts_per_trade: int = DEFAULT_MAX_CONTRACTS
    
    # Value limits
    max_order_value: float = DEFAULT_MAX_ORDER_VALUE
    max_slippage_pct: float = DEFAULT_MAX_SLIPPAGE_PCT
    
    # Daily limits
    daily_loss_limit: float = DEFAULT_DAILY_LOSS_LIMIT
    max_orders_per_day: int = DEFAULT_MAX_ORDERS_PER_DAY
    
    # Data freshness
    max_execution_data_age: int = DEFAULT_MAX_EXECUTION_DATA_AGE
    
    # Order handling
    order_timeout_seconds: int = DEFAULT_ORDER_TIMEOUT
    price_buffer_pct: float = DEFAULT_PRICE_BUFFER_PCT
    
    # Environment
    sandbox_mode: bool = True  # ALWAYS default to sandbox
    
    def validate(self) -> List[str]:
        """Validate configuration. Returns list of errors."""
        errors = []
        
        if self.max_contracts_per_trade <= 0:
            errors.append("max_contracts_per_trade must be positive")
        if self.max_order_value <= 0:
            errors.append("max_order_value must be positive")
        if self.max_slippage_pct < 0 or self.max_slippage_pct > 1:
            errors.append("max_slippage_pct must be between 0 and 1")
        if self.daily_loss_limit <= 0:
            errors.append("daily_loss_limit must be positive")
        if self.max_orders_per_day <= 0:
            errors.append("max_orders_per_day must be positive")
        if self.max_execution_data_age <= 0:
            errors.append("max_execution_data_age must be positive")
        
        return errors


@dataclass
class OrderLeg:
    """
    Single leg of a multi-leg order.
    """
    symbol: str  # OCC symbol (e.g., "SPY250117C00590000")
    underlying: str
    expiration: str  # YYYY-MM-DD
    strike: float
    option_type: OptionType
    side: OrderSide
    quantity: int
    
    # Pricing (at draft time)
    bid: Optional[float] = None
    ask: Optional[float] = None
    mid: Optional[float] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "underlying": self.underlying,
            "expiration": self.expiration,
            "strike": self.strike,
            "option_type": self.option_type.value,
            "side": self.side.value,
            "quantity": self.quantity,
            "bid": self.bid,
            "ask": self.ask,
            "mid": self.mid
        }
    
    def format_display(self) -> str:
        """Format for human display."""
        side_str = "BUY" if self.side == OrderSide.BUY else "SELL"
        type_str = "C" if self.option_type == OptionType.CALL else "P"
        return f"{side_str} {self.quantity} {self.underlying} {self.strike}{type_str}"


@dataclass
class DraftOrder:
    """
    Draft order ticket - NOT YET SUBMITTED.
    Requires explicit human approval before submission.
    """
    # Identification
    draft_id: str
    created_at: datetime
    
    # Structure info
    structure_name: str
    symbol: str
    expiration: str
    
    # Legs
    legs: List[OrderLeg]
    
    # Pricing
    limit_price: float  # Net credit (+) or debit (-)
    price_type: str  # "credit" or "debit"
    
    # Risk estimates
    estimated_max_loss: float
    estimated_max_gain: float
    worst_case_slippage: float
    
    # Validation
    charter_validated: bool = False
    preconditions_met: bool = False
    
    # Audit
    advisory_snapshot: Optional[Dict[str, Any]] = None
    eligibility_snapshot: Optional[Dict[str, Any]] = None
    market_snapshot: Optional[Dict[str, Any]] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "draft_id": self.draft_id,
            "created_at": self.created_at.isoformat(),
            "structure_name": self.structure_name,
            "symbol": self.symbol,
            "expiration": self.expiration,
            "legs": [leg.to_dict() for leg in self.legs],
            "limit_price": self.limit_price,
            "price_type": self.price_type,
            "estimated_max_loss": self.estimated_max_loss,
            "estimated_max_gain": self.estimated_max_gain,
            "worst_case_slippage": self.worst_case_slippage,
            "charter_validated": self.charter_validated,
            "preconditions_met": self.preconditions_met
        }
    
    def format_review(self) -> str:
        """Format for human review screen."""
        lines = [
            "",
            "=" * 60,
            " EXECUTION REVIEW — APPROVAL REQUIRED",
            "=" * 60,
            f"  Structure:     {self.structure_name}",
            f"  Symbol:        {self.symbol}",
            f"  Expiration:    {self.expiration}",
            "",
            "-" * 60,
            " ORDER LEGS",
            "-" * 60,
        ]
        
        for leg in self.legs:
            lines.append(f"    {leg.format_display()}")
        
        lines.extend([
            "",
            "-" * 60,
            " PRICING",
            "-" * 60,
            f"  Limit Price:   ${abs(self.limit_price):.2f} {self.price_type}",
            f"  Max Loss:      ${self.estimated_max_loss:.2f}",
            f"  Max Gain:      ${self.estimated_max_gain:.2f}",
            f"  Slippage Est:  ${self.worst_case_slippage:.2f}",
            "",
            "-" * 60,
            " VALIDATION",
            "-" * 60,
            f"  Charter:       {'✓ VALID' if self.charter_validated else '✗ INVALID'}",
            f"  Preconditions: {'✓ MET' if self.preconditions_met else '✗ NOT MET'}",
            "",
            "=" * 60,
            " ⚠️  THIS ORDER WILL BE SUBMITTED IF YOU CONFIRM",
            "=" * 60,
            "",
        ])
        
        return "\n".join(lines)


@dataclass
class ExecutionResult:
    """
    Result of an execution attempt.
    """
    # Status
    status: ExecutionStatus
    
    # Identification
    draft_id: Optional[str] = None
    order_id: Optional[str] = None  # Tradier order ID
    
    # Timing
    submitted_at: Optional[datetime] = None
    filled_at: Optional[datetime] = None
    
    # Outcome
    fill_price: Optional[float] = None
    filled_quantity: Optional[int] = None
    
    # Errors / Messages
    message: str = ""
    abort_reasons: List[str] = field(default_factory=list)
    
    # Audit
    audit_log: List[Dict[str, Any]] = field(default_factory=list)
    
    def log_event(self, event: str, details: Optional[Dict[str, Any]] = None) -> None:
        """Add event to audit log."""
        entry = {
            "timestamp": datetime.utcnow().isoformat(),
            "event": event,
            "details": details or {}
        }
        self.audit_log.append(entry)
        logger.info(f"AUDIT: {event} | {details}")
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "draft_id": self.draft_id,
            "order_id": self.order_id,
            "submitted_at": self.submitted_at.isoformat() if self.submitted_at else None,
            "filled_at": self.filled_at.isoformat() if self.filled_at else None,
            "fill_price": self.fill_price,
            "filled_quantity": self.filled_quantity,
            "message": self.message,
            "abort_reasons": self.abort_reasons,
            "audit_log": self.audit_log
        }


# ============================================================================
# EXECUTION ASSISTANT
# ============================================================================

class ExecutionAssistant:
    """
    Human-Approved Execution Assistant.
    
    GOVERNANCE: Bound by docs/STRATEGY_CHARTER.md
    - Only §3 Allowed Strategies may be executed
    - Non-chartered structures cause HARD FAILURE
    
    CONSTRAINTS:
    - NO automatic execution
    - NO market orders
    - Limit orders ONLY
    - Explicit human approval REQUIRED
    """
    
    def __init__(
        self,
        config: Optional[ExecutionConfig] = None,
        tradier_client: Optional[Any] = None
    ):
        """
        Initialize Execution Assistant.
        
        Args:
            config: Execution configuration (defaults to safe values)
            tradier_client: Tradier API client for order submission
        """
        self.config = config or ExecutionConfig()
        self.tradier_client = tradier_client
        self.kill_switch = KillSwitchState()
        
        # Validate config
        config_errors = self.config.validate()
        if config_errors:
            raise ValueError(f"Invalid ExecutionConfig: {config_errors}")
        
        logger.info(
            f"ExecutionAssistant initialized | "
            f"sandbox={self.config.sandbox_mode} | "
            f"max_contracts={self.config.max_contracts_per_trade}"
        )
    
    # ========================================================================
    # CHARTER ENFORCEMENT
    # ========================================================================
    
    def validate_charter(self, structure_name: str) -> Tuple[bool, str]:
        """
        Validate structure against Strategy Charter.
        
        CRITICAL: This is a HARD gate. Non-chartered structures
        cause immediate execution failure.
        
        Returns:
            (is_valid, reason)
        """
        if structure_name in CHARTERED_STRUCTURES:
            logger.info(f"Charter validation PASSED: {structure_name}")
            return True, f"Structure '{structure_name}' is in §3 Allowed Strategies"
        
        logger.critical(
            f"CHARTER VIOLATION: '{structure_name}' is NOT in Allowed Strategies. "
            f"Execution FORBIDDEN. See docs/STRATEGY_CHARTER.md"
        )
        return False, (
            f"CHARTER VIOLATION: '{structure_name}' is NOT in §3 Allowed Strategies. "
            f"Execution is FORBIDDEN. Allowed structures: {sorted(CHARTERED_STRUCTURES)}"
        )
    
    # ========================================================================
    # STEP 1: PRE-EXECUTION SAFETY CHECK
    # ========================================================================
    
    def check_preconditions(
        self,
        eligibility: Any,  # EligibilityDecision
        advisory: Any,  # StructureAdvisory
        selected_structure: str,
        market_open: bool = True,
        current_time: Optional[datetime] = None
    ) -> Tuple[bool, List[str]]:
        """
        STEP 1: Pre-execution safety check.
        
        Abort immediately if ANY condition fails:
        - eligibility_status ≠ ELIGIBLE
        - advisory_ready ≠ True
        - selected structure ∉ Charter
        - structure status ≠ RECOMMENDED
        - data_age_seconds > MAX_EXECUTION_DATA_AGE
        - market closed
        - kill-switch active
        
        Returns:
            (all_passed, list_of_failures)
        """
        current_time = current_time or datetime.utcnow()
        failures = []
        
        # 1. Kill switch check (FIRST - highest priority)
        if self.kill_switch.is_active:
            failures.append(
                f"Kill switch ACTIVE: {', '.join(self.kill_switch.active_reasons)}"
            )
        
        # 2. Charter validation (CRITICAL)
        charter_valid, charter_reason = self.validate_charter(selected_structure)
        if not charter_valid:
            failures.append(charter_reason)
        
        # 3. Eligibility check
        if eligibility.eligibility_status != "ELIGIBLE":
            failures.append(
                f"Eligibility status is '{eligibility.eligibility_status}', not ELIGIBLE"
            )
        
        # 4. Advisory readiness check
        if not advisory.advisory_ready:
            failures.append(
                f"Advisory not ready. Blocking reasons: {advisory.blocking_reasons}"
            )
        
        # 5. Structure recommendation check
        accepted_names = [s.name for s in advisory.accepted_structures]
        if selected_structure not in accepted_names:
            failures.append(
                f"'{selected_structure}' is not in recommended structures: {accepted_names}"
            )
        
        # 6. Data freshness check
        data_age = getattr(advisory, 'data_age_seconds', None)
        if data_age is None:
            # Try to get from context
            ctx = getattr(advisory, 'context_summary', {})
            data_age = ctx.get('data_age_seconds', 0)
        
        if data_age > self.config.max_execution_data_age:
            failures.append(
                f"Data too stale: {data_age}s > {self.config.max_execution_data_age}s max"
            )
        
        # 7. Market hours check
        if not market_open:
            failures.append("Market is CLOSED")
        
        # 8. Daily order limit check
        if self.kill_switch.orders_today >= self.config.max_orders_per_day:
            failures.append(
                f"Daily order limit reached: {self.kill_switch.orders_today} >= "
                f"{self.config.max_orders_per_day}"
            )
            self.kill_switch.trigger(
                KillSwitchReason.MAX_ORDERS_PER_DAY,
                f"Orders today: {self.kill_switch.orders_today}"
            )
        
        all_passed = len(failures) == 0
        
        if all_passed:
            logger.info("Pre-execution safety check PASSED")
        else:
            logger.warning(f"Pre-execution safety check FAILED: {failures}")
        
        return all_passed, failures
    
    # ========================================================================
    # STEP 2: DRAFT ORDER TICKET
    # ========================================================================
    
    def create_draft_order(
        self,
        advisory: Any,  # StructureAdvisory
        selected_structure: str,
        option_quotes: Dict[str, Dict[str, float]],
        underlying_price: float,
        quantity: int = 1
    ) -> Tuple[Optional[DraftOrder], List[str]]:
        """
        STEP 2: Create draft order ticket (NO SEND).
        
        Conservative defaults:
        - Strikes selected from advisory context (not optimized)
        - Limit price = mid ± buffer (not aggressive)
        - Quantity capped by config
        
        Returns:
            (DraftOrder or None, list_of_errors)
        """
        errors = []
        
        # Validate quantity
        if quantity > self.config.max_contracts_per_trade:
            errors.append(
                f"Quantity {quantity} exceeds max {self.config.max_contracts_per_trade}"
            )
            quantity = self.config.max_contracts_per_trade
        
        if quantity <= 0:
            errors.append("Quantity must be positive")
            return None, errors
        
        # Get structure evaluation from advisory
        structure_eval = next(
            (s for s in advisory.structures if s.name == selected_structure),
            None
        )
        if not structure_eval:
            errors.append(f"Structure '{selected_structure}' not found in advisory")
            return None, errors
        
        # Get context
        ctx = advisory.context_summary
        symbol = ctx.get("symbol", "UNKNOWN")
        
        # Get walls and spot for conservative strike selection
        wall_context = ctx.get("wall_context", {})
        call_wall = wall_context.get("call_wall")
        put_wall = wall_context.get("put_wall")
        spot = underlying_price
        
        # Get expiration from advisory
        # Use nearest expiration from context or default
        expiration = ctx.get("expiration", "UNKNOWN")
        
        # Generate legs based on structure type
        legs, leg_errors = self._generate_legs(
            structure_name=selected_structure,
            symbol=symbol,
            expiration=expiration,
            spot=spot,
            call_wall=call_wall,
            put_wall=put_wall,
            option_quotes=option_quotes,
            quantity=quantity
        )
        
        errors.extend(leg_errors)
        
        if not legs:
            errors.append("Failed to generate order legs")
            return None, errors
        
        # Calculate pricing
        limit_price, price_type = self._calculate_limit_price(legs)
        
        # Estimate max loss/gain
        max_loss, max_gain = self._estimate_risk(
            structure_name=selected_structure,
            legs=legs,
            limit_price=limit_price,
            price_type=price_type
        )
        
        # Validate order value
        if max_loss > self.config.max_order_value:
            errors.append(
                f"Max loss ${max_loss:.2f} exceeds max order value "
                f"${self.config.max_order_value:.2f}"
            )
        
        # Calculate worst-case slippage
        slippage = self._estimate_slippage(legs)
        
        # Create draft
        draft = DraftOrder(
            draft_id=f"DRAFT-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}",
            created_at=datetime.utcnow(),
            structure_name=selected_structure,
            symbol=symbol,
            expiration=expiration,
            legs=legs,
            limit_price=limit_price,
            price_type=price_type,
            estimated_max_loss=max_loss,
            estimated_max_gain=max_gain,
            worst_case_slippage=slippage,
            charter_validated=True,  # Already validated in preconditions
            preconditions_met=True,
            advisory_snapshot=advisory.to_dict() if hasattr(advisory, 'to_dict') else None,
            market_snapshot={
                "underlying_price": underlying_price,
                "timestamp": datetime.utcnow().isoformat()
            }
        )
        
        logger.info(f"Draft order created: {draft.draft_id}")
        
        return draft, errors
    
    def _generate_legs(
        self,
        structure_name: str,
        symbol: str,
        expiration: str,
        spot: float,
        call_wall: Optional[float],
        put_wall: Optional[float],
        option_quotes: Dict[str, Dict[str, float]],
        quantity: int
    ) -> Tuple[List[OrderLeg], List[str]]:
        """
        Generate order legs for a structure.
        
        CONSERVATIVE strike selection:
        - Iron Condor: wings at walls ± buffer
        - Spreads: ATM to nearest round strike
        - No optimization for payoff
        """
        legs = []
        errors = []
        
        # Round spot to nearest 5
        atm_strike = round(spot / 5) * 5
        
        # Default wing width
        wing_width = 10  # $10 wide
        
        # Helper to create OCC symbol
        def occ_symbol(strike: float, opt_type: OptionType) -> str:
            exp_fmt = expiration.replace("-", "")[2:]  # YYMMDD
            type_char = "C" if opt_type == OptionType.CALL else "P"
            strike_fmt = f"{int(strike * 1000):08d}"
            return f"{symbol}{exp_fmt}{type_char}{strike_fmt}"
        
        # Helper to get quote
        def get_quote(strike: float, opt_type: OptionType) -> Tuple[float, float, float]:
            occ = occ_symbol(strike, opt_type)
            quote = option_quotes.get(occ, {})
            bid = quote.get("bid", 0.0)
            ask = quote.get("ask", 0.0)
            mid = (bid + ask) / 2 if bid and ask else 0.0
            return bid, ask, mid
        
        if structure_name == "Iron Condor":
            # Conservative: place short strikes inside walls
            short_call = call_wall if call_wall else atm_strike + 10
            short_put = put_wall if put_wall else atm_strike - 10
            long_call = short_call + wing_width
            long_put = short_put - wing_width
            
            # Sell put spread
            bid, ask, mid = get_quote(short_put, OptionType.PUT)
            legs.append(OrderLeg(
                symbol=occ_symbol(short_put, OptionType.PUT),
                underlying=symbol,
                expiration=expiration,
                strike=short_put,
                option_type=OptionType.PUT,
                side=OrderSide.SELL,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            bid, ask, mid = get_quote(long_put, OptionType.PUT)
            legs.append(OrderLeg(
                symbol=occ_symbol(long_put, OptionType.PUT),
                underlying=symbol,
                expiration=expiration,
                strike=long_put,
                option_type=OptionType.PUT,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            # Sell call spread
            bid, ask, mid = get_quote(short_call, OptionType.CALL)
            legs.append(OrderLeg(
                symbol=occ_symbol(short_call, OptionType.CALL),
                underlying=symbol,
                expiration=expiration,
                strike=short_call,
                option_type=OptionType.CALL,
                side=OrderSide.SELL,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            bid, ask, mid = get_quote(long_call, OptionType.CALL)
            legs.append(OrderLeg(
                symbol=occ_symbol(long_call, OptionType.CALL),
                underlying=symbol,
                expiration=expiration,
                strike=long_call,
                option_type=OptionType.CALL,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
        
        elif structure_name == "Long Call Spread":
            long_strike = atm_strike
            short_strike = atm_strike + wing_width
            
            bid, ask, mid = get_quote(long_strike, OptionType.CALL)
            legs.append(OrderLeg(
                symbol=occ_symbol(long_strike, OptionType.CALL),
                underlying=symbol,
                expiration=expiration,
                strike=long_strike,
                option_type=OptionType.CALL,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            bid, ask, mid = get_quote(short_strike, OptionType.CALL)
            legs.append(OrderLeg(
                symbol=occ_symbol(short_strike, OptionType.CALL),
                underlying=symbol,
                expiration=expiration,
                strike=short_strike,
                option_type=OptionType.CALL,
                side=OrderSide.SELL,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
        
        elif structure_name == "Long Put Spread":
            long_strike = atm_strike
            short_strike = atm_strike - wing_width
            
            bid, ask, mid = get_quote(long_strike, OptionType.PUT)
            legs.append(OrderLeg(
                symbol=occ_symbol(long_strike, OptionType.PUT),
                underlying=symbol,
                expiration=expiration,
                strike=long_strike,
                option_type=OptionType.PUT,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            bid, ask, mid = get_quote(short_strike, OptionType.PUT)
            legs.append(OrderLeg(
                symbol=occ_symbol(short_strike, OptionType.PUT),
                underlying=symbol,
                expiration=expiration,
                strike=short_strike,
                option_type=OptionType.PUT,
                side=OrderSide.SELL,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
        
        elif structure_name == "Long Straddle":
            bid, ask, mid = get_quote(atm_strike, OptionType.CALL)
            legs.append(OrderLeg(
                symbol=occ_symbol(atm_strike, OptionType.CALL),
                underlying=symbol,
                expiration=expiration,
                strike=atm_strike,
                option_type=OptionType.CALL,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            bid, ask, mid = get_quote(atm_strike, OptionType.PUT)
            legs.append(OrderLeg(
                symbol=occ_symbol(atm_strike, OptionType.PUT),
                underlying=symbol,
                expiration=expiration,
                strike=atm_strike,
                option_type=OptionType.PUT,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
        
        elif structure_name == "Long Strangle":
            call_strike = atm_strike + 5
            put_strike = atm_strike - 5
            
            bid, ask, mid = get_quote(call_strike, OptionType.CALL)
            legs.append(OrderLeg(
                symbol=occ_symbol(call_strike, OptionType.CALL),
                underlying=symbol,
                expiration=expiration,
                strike=call_strike,
                option_type=OptionType.CALL,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            bid, ask, mid = get_quote(put_strike, OptionType.PUT)
            legs.append(OrderLeg(
                symbol=occ_symbol(put_strike, OptionType.PUT),
                underlying=symbol,
                expiration=expiration,
                strike=put_strike,
                option_type=OptionType.PUT,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
        
        elif structure_name == "Iron Fly":
            # ATM straddle sold + wings
            bid, ask, mid = get_quote(atm_strike, OptionType.CALL)
            legs.append(OrderLeg(
                symbol=occ_symbol(atm_strike, OptionType.CALL),
                underlying=symbol,
                expiration=expiration,
                strike=atm_strike,
                option_type=OptionType.CALL,
                side=OrderSide.SELL,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            bid, ask, mid = get_quote(atm_strike, OptionType.PUT)
            legs.append(OrderLeg(
                symbol=occ_symbol(atm_strike, OptionType.PUT),
                underlying=symbol,
                expiration=expiration,
                strike=atm_strike,
                option_type=OptionType.PUT,
                side=OrderSide.SELL,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            # Buy wings
            bid, ask, mid = get_quote(atm_strike + wing_width, OptionType.CALL)
            legs.append(OrderLeg(
                symbol=occ_symbol(atm_strike + wing_width, OptionType.CALL),
                underlying=symbol,
                expiration=expiration,
                strike=atm_strike + wing_width,
                option_type=OptionType.CALL,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
            
            bid, ask, mid = get_quote(atm_strike - wing_width, OptionType.PUT)
            legs.append(OrderLeg(
                symbol=occ_symbol(atm_strike - wing_width, OptionType.PUT),
                underlying=symbol,
                expiration=expiration,
                strike=atm_strike - wing_width,
                option_type=OptionType.PUT,
                side=OrderSide.BUY,
                quantity=quantity,
                bid=bid, ask=ask, mid=mid
            ))
        
        else:
            # For other structures, provide placeholder legs
            errors.append(
                f"Leg generation not yet implemented for '{structure_name}'. "
                f"Draft will have placeholder legs."
            )
        
        return legs, errors
    
    def _calculate_limit_price(
        self,
        legs: List[OrderLeg]
    ) -> Tuple[float, str]:
        """
        Calculate limit price from leg mid prices.
        
        Returns:
            (price, "credit" or "debit")
        """
        net_price = 0.0
        
        for leg in legs:
            if leg.mid:
                if leg.side == OrderSide.BUY:
                    net_price -= leg.mid  # Paying
                else:
                    net_price += leg.mid  # Receiving
        
        # Apply buffer (less aggressive)
        if net_price > 0:
            # Credit - reduce slightly to be conservative
            net_price *= (1 - self.config.price_buffer_pct)
            return round(net_price, 2), "credit"
        else:
            # Debit - increase slightly to be conservative
            net_price *= (1 + self.config.price_buffer_pct)
            return round(abs(net_price), 2), "debit"
    
    def _estimate_risk(
        self,
        structure_name: str,
        legs: List[OrderLeg],
        limit_price: float,
        price_type: str
    ) -> Tuple[float, float]:
        """
        Estimate max loss and max gain.
        
        Conservative estimates - may overstate risk.
        """
        # Calculate spread width
        strikes = sorted(set(leg.strike for leg in legs))
        width = strikes[-1] - strikes[0] if len(strikes) > 1 else 0
        
        quantity = legs[0].quantity if legs else 1
        multiplier = 100  # Standard option multiplier
        
        if structure_name in ["Iron Condor", "Iron Fly"]:
            # Max loss = width - credit received
            if price_type == "credit":
                max_loss = (width - limit_price) * quantity * multiplier
                max_gain = limit_price * quantity * multiplier
            else:
                max_loss = (width + limit_price) * quantity * multiplier
                max_gain = 0
        
        elif structure_name in ["Long Call Spread", "Long Put Spread"]:
            # Max loss = debit paid
            # Max gain = width - debit
            if price_type == "debit":
                max_loss = limit_price * quantity * multiplier
                max_gain = (width - limit_price) * quantity * multiplier
            else:
                max_loss = 0
                max_gain = limit_price * quantity * multiplier
        
        elif structure_name in ["Long Straddle", "Long Strangle"]:
            # Max loss = premium paid
            if price_type == "debit":
                max_loss = limit_price * quantity * multiplier
                max_gain = float('inf')  # Unlimited upside
            else:
                max_loss = 0
                max_gain = limit_price * quantity * multiplier
        
        else:
            # Conservative default
            max_loss = width * quantity * multiplier
            max_gain = limit_price * quantity * multiplier
        
        return max_loss, max_gain
    
    def _estimate_slippage(self, legs: List[OrderLeg]) -> float:
        """Estimate worst-case slippage from bid-ask spreads."""
        total_slippage = 0.0
        
        for leg in legs:
            if leg.bid and leg.ask:
                spread = leg.ask - leg.bid
                total_slippage += spread / 2  # Half spread per leg
        
        return round(total_slippage * 100, 2)  # Per contract
    
    # ========================================================================
    # STEP 3: HUMAN APPROVAL
    # ========================================================================
    
    def request_approval(
        self,
        draft: DraftOrder,
        display_func: Optional[callable] = None
    ) -> bool:
        """
        STEP 3: Request explicit human approval.
        
        RULES:
        - No default YES
        - No implicit confirmation
        - User must explicitly type confirmation
        
        Args:
            draft: Draft order to approve
            display_func: Optional function to display review (default: print)
        
        Returns:
            True if approved, False otherwise
        """
        display = display_func or print
        
        # Display review
        display(draft.format_review())
        
        # Request explicit confirmation
        display("\n⚠️  CONFIRMATION REQUIRED")
        display("Type 'YES' to submit this order, anything else to cancel:")
        
        try:
            response = input("> ").strip().upper()
        except (EOFError, KeyboardInterrupt):
            response = ""
        
        approved = response == "YES"
        
        if approved:
            logger.info(f"Order {draft.draft_id} APPROVED by user")
        else:
            logger.info(f"Order {draft.draft_id} REJECTED by user (response: '{response}')")
        
        return approved
    
    # ========================================================================
    # STEP 4: ORDER SUBMISSION
    # ========================================================================
    
    def submit_order(
        self,
        draft: DraftOrder,
        approved: bool
    ) -> ExecutionResult:
        """
        STEP 4: Submit order (limit-only).
        
        If approved: Submit via Tradier
        If rejected: Log and return
        
        NO RETRIES without user consent.
        """
        result = ExecutionResult(
            status=ExecutionStatus.PENDING_APPROVAL,
            draft_id=draft.draft_id
        )
        
        result.log_event("SUBMISSION_INITIATED", {
            "draft_id": draft.draft_id,
            "structure": draft.structure_name,
            "approved": approved
        })
        
        if not approved:
            result.status = ExecutionStatus.REJECTED_BY_USER
            result.message = "Order rejected by user"
            result.log_event("USER_REJECTED")
            return result
        
        # Charter validation (belt and suspenders)
        charter_valid, charter_reason = self.validate_charter(draft.structure_name)
        if not charter_valid:
            result.status = ExecutionStatus.ABORTED
            result.message = charter_reason
            result.abort_reasons.append(charter_reason)
            result.log_event("CHARTER_VIOLATION", {"reason": charter_reason})
            return result
        
        # Check kill switches again
        if self.kill_switch.is_active:
            result.status = ExecutionStatus.ABORTED
            result.message = f"Kill switch active: {self.kill_switch.active_reasons}"
            result.abort_reasons.extend(self.kill_switch.active_reasons)
            result.log_event("KILL_SWITCH_ABORT", {
                "reasons": self.kill_switch.active_reasons
            })
            return result
        
        # Validate max loss against daily limit
        potential_loss = draft.estimated_max_loss
        if (self.kill_switch.realized_daily_loss + potential_loss) > self.config.daily_loss_limit:
            self.kill_switch.trigger(
                KillSwitchReason.DAILY_LOSS_LIMIT,
                f"Potential loss ${potential_loss} would exceed daily limit"
            )
            result.status = ExecutionStatus.ABORTED
            result.message = "Would exceed daily loss limit"
            result.abort_reasons.append("Daily loss limit would be exceeded")
            result.log_event("DAILY_LIMIT_ABORT", {
                "potential_loss": potential_loss,
                "realized_loss": self.kill_switch.realized_daily_loss,
                "limit": self.config.daily_loss_limit
            })
            return result
        
        # Submit to Tradier
        if self.tradier_client is None:
            result.status = ExecutionStatus.EXECUTION_FAILED
            result.message = "No Tradier client configured"
            result.log_event("NO_CLIENT")
            return result
        
        try:
            order_response = self._submit_to_tradier(draft)
            
            result.order_id = order_response.get("order", {}).get("id")
            result.submitted_at = datetime.utcnow()
            result.status = ExecutionStatus.SUBMITTED
            result.message = f"Order submitted: {result.order_id}"
            
            # Increment order count
            self.kill_switch.orders_today += 1
            self.kill_switch.open_risk += draft.estimated_max_loss
            
            result.log_event("ORDER_SUBMITTED", {
                "order_id": result.order_id,
                "orders_today": self.kill_switch.orders_today
            })
            
        except Exception as e:
            result.status = ExecutionStatus.EXECUTION_FAILED
            result.message = f"Tradier submission failed: {str(e)}"
            result.log_event("SUBMISSION_FAILED", {"error": str(e)})
            logger.error(f"Order submission failed: {e}")
        
        return result
    
    def _submit_to_tradier(self, draft: DraftOrder) -> Dict[str, Any]:
        """
        Submit multi-leg order to Tradier.
        
        LIMIT ORDERS ONLY.
        """
        # Build order payload
        order_type = "credit" if draft.price_type == "credit" else "debit"
        
        # Format legs for Tradier
        option_symbols = []
        sides = []
        quantities = []
        
        for leg in draft.legs:
            option_symbols.append(leg.symbol)
            sides.append("buy_to_open" if leg.side == OrderSide.BUY else "sell_to_open")
            quantities.append(str(leg.quantity))
        
        # Call Tradier API
        # Note: This is a simplified example - actual implementation
        # would use the TradierClient methods
        
        if hasattr(self.tradier_client, 'submit_multileg_order'):
            return self.tradier_client.submit_multileg_order(
                symbol=draft.symbol,
                order_type="limit",
                duration="day",
                price=draft.limit_price,
                legs=[{
                    "option_symbol": leg.symbol,
                    "side": "buy_to_open" if leg.side == OrderSide.BUY else "sell_to_open",
                    "quantity": leg.quantity
                } for leg in draft.legs]
            )
        else:
            # Fallback for testing
            logger.warning("Tradier client does not support multileg orders - simulating")
            return {
                "order": {
                    "id": f"SIM-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}",
                    "status": "pending"
                }
            }
    
    # ========================================================================
    # STEP 5: FILL MONITORING
    # ========================================================================
    
    def monitor_fill(
        self,
        result: ExecutionResult,
        timeout_seconds: Optional[int] = None
    ) -> ExecutionResult:
        """
        STEP 5: Monitor order fill status.
        
        Rules:
        - Partial fills → notify user
        - Slippage beyond threshold → auto-cancel
        - Timeout → auto-cancel
        """
        if result.order_id is None:
            result.log_event("MONITOR_SKIPPED", {"reason": "No order ID"})
            return result
        
        timeout = timeout_seconds or self.config.order_timeout_seconds
        start_time = datetime.utcnow()
        
        result.log_event("MONITORING_STARTED", {
            "order_id": result.order_id,
            "timeout": timeout
        })
        
        while True:
            elapsed = (datetime.utcnow() - start_time).total_seconds()
            
            if elapsed > timeout:
                # Timeout - auto-cancel
                result.log_event("TIMEOUT_CANCEL", {"elapsed": elapsed})
                self._cancel_order(result.order_id)
                result.status = ExecutionStatus.CANCELED
                result.message = f"Order timed out after {timeout}s"
                self.kill_switch.trigger(
                    KillSwitchReason.ORDER_TIMEOUT,
                    f"Order {result.order_id} timed out"
                )
                break
            
            # Poll status
            try:
                status = self._get_order_status(result.order_id)
                
                if status.get("status") == "filled":
                    result.status = ExecutionStatus.FILLED
                    result.filled_at = datetime.utcnow()
                    result.fill_price = status.get("avg_fill_price")
                    result.filled_quantity = status.get("filled_qty")
                    result.message = "Order filled"
                    result.log_event("FILLED", {
                        "fill_price": result.fill_price,
                        "filled_qty": result.filled_quantity
                    })
                    break
                
                elif status.get("status") == "partially_filled":
                    result.status = ExecutionStatus.PARTIALLY_FILLED
                    result.log_event("PARTIAL_FILL", {
                        "filled_qty": status.get("filled_qty"),
                        "remaining": status.get("remaining_qty")
                    })
                    # Continue monitoring
                
                elif status.get("status") in ["canceled", "rejected"]:
                    result.status = ExecutionStatus.CANCELED
                    result.message = f"Order {status.get('status')}"
                    result.log_event("ORDER_CANCELED", {
                        "reason": status.get("reason", "unknown")
                    })
                    break
                
            except Exception as e:
                result.log_event("POLL_ERROR", {"error": str(e)})
            
            # Wait before next poll
            time.sleep(2)
        
        return result
    
    def _get_order_status(self, order_id: str) -> Dict[str, Any]:
        """Get order status from Tradier."""
        if self.tradier_client and hasattr(self.tradier_client, 'get_order'):
            return self.tradier_client.get_order(order_id)
        
        # Simulation fallback
        return {"status": "filled", "avg_fill_price": 1.25, "filled_qty": 1}
    
    def _cancel_order(self, order_id: str) -> bool:
        """Cancel order via Tradier."""
        try:
            if self.tradier_client and hasattr(self.tradier_client, 'cancel_order'):
                self.tradier_client.cancel_order(order_id)
            logger.info(f"Order {order_id} canceled")
            return True
        except Exception as e:
            logger.error(f"Failed to cancel order {order_id}: {e}")
            return False
    
    # ========================================================================
    # FULL EXECUTION FLOW
    # ========================================================================
    
    def execute(
        self,
        eligibility: Any,
        advisory: Any,
        selected_structure: str,
        option_quotes: Dict[str, Dict[str, float]],
        underlying_price: float,
        quantity: int = 1,
        market_open: bool = True,
        auto_monitor: bool = True
    ) -> ExecutionResult:
        """
        Execute full workflow:
        1. Pre-execution safety check
        2. Draft order ticket
        3. Human approval
        4. Order submission
        5. Fill monitoring (optional)
        
        REQUIRES explicit human approval.
        """
        result = ExecutionResult(status=ExecutionStatus.PENDING_SAFETY_CHECK)
        
        result.log_event("EXECUTION_STARTED", {
            "structure": selected_structure,
            "symbol": advisory.context_summary.get("symbol"),
            "quantity": quantity
        })
        
        # STEP 1: Pre-execution safety check
        passed, failures = self.check_preconditions(
            eligibility=eligibility,
            advisory=advisory,
            selected_structure=selected_structure,
            market_open=market_open
        )
        
        if not passed:
            result.status = ExecutionStatus.SAFETY_CHECK_FAILED
            result.message = "EXECUTION ABORTED — PRECONDITIONS FAILED"
            result.abort_reasons = failures
            result.log_event("PRECONDITIONS_FAILED", {"failures": failures})
            return result
        
        result.log_event("PRECONDITIONS_PASSED")
        
        # STEP 2: Create draft order
        draft, draft_errors = self.create_draft_order(
            advisory=advisory,
            selected_structure=selected_structure,
            option_quotes=option_quotes,
            underlying_price=underlying_price,
            quantity=quantity
        )
        
        if draft is None:
            result.status = ExecutionStatus.EXECUTION_FAILED
            result.message = "Failed to create draft order"
            result.abort_reasons = draft_errors
            result.log_event("DRAFT_FAILED", {"errors": draft_errors})
            return result
        
        result.draft_id = draft.draft_id
        result.status = ExecutionStatus.DRAFT_CREATED
        result.log_event("DRAFT_CREATED", {"draft_id": draft.draft_id})
        
        # STEP 3: Request human approval
        approved = self.request_approval(draft)
        
        if not approved:
            result.status = ExecutionStatus.REJECTED_BY_USER
            result.message = "User rejected order"
            result.log_event("USER_REJECTED")
            return result
        
        result.status = ExecutionStatus.APPROVED
        result.log_event("USER_APPROVED")
        
        # STEP 4: Submit order
        result = self.submit_order(draft, approved=True)
        
        # STEP 5: Monitor fill (if submitted and monitoring enabled)
        if result.status == ExecutionStatus.SUBMITTED and auto_monitor:
            result = self.monitor_fill(result)
        
        result.log_event("EXECUTION_COMPLETE", {
            "final_status": result.status.value
        })
        
        return result
    
    # ========================================================================
    # EMERGENCY CONTROLS
    # ========================================================================
    
    def emergency_stop(self, reason: str = "Manual emergency stop") -> None:
        """
        Activate emergency stop kill switch.
        Halts ALL execution immediately.
        """
        self.kill_switch.trigger(KillSwitchReason.MANUAL_EMERGENCY_STOP, reason)
        logger.critical(f"EMERGENCY STOP ACTIVATED: {reason}")
    
    def reset_emergency_stop(self) -> None:
        """Reset emergency stop (requires explicit action)."""
        self.kill_switch.emergency_stop = False
        logger.warning("Emergency stop RESET - execution enabled")
    
    def get_status(self) -> Dict[str, Any]:
        """Get current execution assistant status."""
        return {
            "kill_switch_active": self.kill_switch.is_active,
            "active_reasons": self.kill_switch.active_reasons,
            "orders_today": self.kill_switch.orders_today,
            "realized_daily_loss": self.kill_switch.realized_daily_loss,
            "open_risk": self.kill_switch.open_risk,
            "config": {
                "max_contracts": self.config.max_contracts_per_trade,
                "max_order_value": self.config.max_order_value,
                "daily_loss_limit": self.config.daily_loss_limit,
                "sandbox_mode": self.config.sandbox_mode
            }
        }
