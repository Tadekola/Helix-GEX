"""
Execution module for Helix-GEX.

Phase 5 Implementation - Human-Approved Execution Assistant
GOVERNANCE: All execution is bound by docs/STRATEGY_CHARTER.md
"""

from src.execution.execution_assistant import (
    ExecutionAssistant,
    ExecutionConfig,
    DraftOrder,
    OrderLeg,
    ExecutionResult,
    ExecutionStatus,
    KillSwitchState
)

__all__ = [
    "ExecutionAssistant",
    "ExecutionConfig",
    "DraftOrder",
    "OrderLeg",
    "ExecutionResult",
    "ExecutionStatus",
    "KillSwitchState"
]
