# Helix-GEX Strategy Charter

**Version:** 1.0  
**Effective Date:** 2025-12-24  
**Status:** BINDING  
**Classification:** Internal Risk Governance

---

## 1. Purpose & Scope

### 1.1 What Helix-GEX Is

Helix-GEX is a **regime-aware option structure advisory system** that:

- Analyzes Gamma Exposure (GEX) to classify market regimes
- Identifies key dealer hedging levels (walls, flip zones)
- Recommends pre-defined, bounded-risk option structures
- Enforces explicit eligibility and advisory-readiness gates
- Produces auditable, explainable recommendations

### 1.2 What Helix-GEX Is Not

Helix-GEX is **not**:

- An automated trading bot
- A profitability prediction engine
- A strike selection optimizer
- A margin or capital allocation system
- A real-time execution platform

### 1.3 Why a Restricted Strategy Universe

The system intentionally operates within a **constrained strategy universe** to ensure:

| Constraint | Rationale |
|------------|-----------|
| **Bounded Risk** | No position may have undefined or unlimited loss potential |
| **Regime Compatibility** | Every structure must have clear regime-fit logic |
| **Explainability** | Every recommendation must be defensible with stated rationale |
| **Auditability** | Every rejection must include human-readable reasons |
| **Execution Safety** | All structures must be compatible with limit-only, human-approved execution |

This charter defines the **hard boundary** for all advisory and execution logic.

---

## 2. Inclusion Criteria

A strategy may be included in the Helix-GEX allowed universe **only if ALL** of the following conditions are satisfied:

| # | Criterion | Requirement |
|---|-----------|-------------|
| 1 | **Regime Compatibility** | Strategy must have defined `ideal_regimes` and `avoid_regimes` mappings |
| 2 | **Bounded Risk** | Maximum loss must be calculable at entry; no undefined risk profiles |
| 3 | **Rejection Logic** | System must be able to explain why the structure was rejected when not recommended |
| 4 | **Template Composability** | Structure must be expressible as a reusable, parameterized template |
| 5 | **Execution Compatibility** | Structure must be executable via limit orders with human approval gates |

**If a strategy fails ANY criterion, it MUST be excluded.**

---

## 3. Allowed Strategies

The following strategies constitute the **complete and exclusive** set of structures that Helix-GEX may advise or execute.

### 3.1 Long Gamma / Mean-Reversion Structures

These structures are optimized for **range-bound, mean-reverting** market conditions where dealer gamma hedging creates pinning behavior.

| Strategy | Description | Primary Regime | Primary Risk |
|----------|-------------|----------------|--------------|
| **Iron Condor** | Sell OTM call spread + OTM put spread; profits from range-bound movement | Long Gamma | Sudden volatility expansion beyond wings |
| **Iron Fly** | ATM straddle sold with OTM wings; max profit if spot pins at center | Long Gamma | Any directional move away from center strike |
| **Calendar Spread** | Sell near-term option, buy same-strike longer-term option; profits from theta differential | Long Gamma, Neutral | Large directional move; term structure inversion |
| **Diagonal Spread** | Sell near-term OTM option, buy longer-term option at different strike; directional calendar | Long Gamma, Neutral | Move against directional bias; term structure shift |
| **Call Ratio (Defined-Risk)** | Buy 1 call, sell 2+ calls at higher strike with protective wing; profits from mild bullish move | Long Gamma | Strong upside breakout beyond short strikes |
| **Put Ratio (Defined-Risk)** | Buy 1 put, sell 2+ puts at lower strike with protective wing; profits from mild bearish move | Long Gamma | Strong downside breakout beyond short strikes |

### 3.2 Short Gamma / Expansion Structures

These structures are optimized for **trending, volatile** market conditions where dealer gamma hedging amplifies directional moves.

| Strategy | Description | Primary Regime | Primary Risk |
|----------|-------------|----------------|--------------|
| **Broken Wing Butterfly** | Butterfly with unequal wings; provides directional bias with limited risk | Short Gamma | Move in wrong direction; time decay without target zone reach |
| **Long Call Spread** | Buy lower strike call, sell higher strike call; defined-risk bullish position | Short Gamma | Full premium loss on downside move |
| **Long Put Spread** | Buy higher strike put, sell lower strike put; defined-risk bearish position | Short Gamma | Full premium loss on upside move |
| **Long Straddle** | Buy ATM call and put; profits from large move in either direction | Short Gamma | Time decay; volatility crush; spot pins near strike |
| **Long Strangle** | Buy OTM call and OTM put; profits from large move beyond either strike | Short Gamma | Severe time decay; volatility crush; spot stays in range |

> **Note:** Long Straddle and Long Strangle require explicit justification (`requires_justification: true`) and are subject to additional IV and confidence gates.

### 3.3 Neutral / Low Confidence Outcome

| Outcome | Description | Condition |
|---------|-------------|-----------|
| **NO_STRUCTURE** | System explicitly declines to recommend any structure | Neutral regime, low confidence, failed advisory readiness, or no regime-compatible structures pass filters |

`NO_STRUCTURE` is a **valid and intentional outcome**, not a system failure.

---

## 4. Excluded Strategies

The following strategies are **explicitly and permanently excluded** from the Helix-GEX universe. No future development may add these without formal charter amendment.

### 4.1 Undefined Risk Structures

| Strategy | Exclusion Reason |
|----------|------------------|
| **Naked Call** | Unlimited upside loss potential; incompatible with bounded-risk requirement |
| **Naked Put** | Substantial downside loss potential to zero; incompatible with bounded-risk requirement |
| **Short Straddle** | Unlimited loss in both directions; undefined risk profile |
| **Short Strangle** | Unlimited loss in both directions; undefined risk profile |

### 4.2 Synthetic / Positional Constructs

| Strategy | Exclusion Reason |
|----------|------------------|
| **Synthetic Long** | Replicates stock exposure; no regime-specific edge; margin-intensive |
| **Synthetic Short** | Replicates short stock exposure; no regime-specific edge; margin-intensive |
| **Synthetic Futures** | Positional construct with no GEX-derived rationale; execution-sensitive |

### 4.3 Arbitrage / Execution-Dependent Structures

| Strategy | Exclusion Reason |
|----------|------------------|
| **Box Spread** | Arbitrage construct; profitability depends on execution timing and fill quality |
| **Conversion** | Arbitrage construct; requires simultaneous execution at theoretical prices |
| **Reversal** | Arbitrage construct; requires simultaneous execution at theoretical prices |
| **Combo** | Synthetic equivalent; no standalone regime rationale |
| **Guts** | Execution-sensitive; no clear regime compatibility mapping |

### 4.4 Complex / Low Explainability Structures

| Strategy | Exclusion Reason |
|----------|------------------|
| **Ladder (Bull/Bear)** | Multiple breakevens; difficult to explain rejection logic |
| **Strip** | Directional volatility play; not mappable to GEX regime logic |
| **Strap** | Directional volatility play; not mappable to GEX regime logic |
| **Christmas Tree** | Complex multi-leg; low explainability; edge cases difficult to gate |
| **Condor variants (non-iron)** | Requires four separate legs without protective structure; margin-intensive |
| **Exotic multi-leg variants** | Any structure not explicitly enumerated in Section 3 is excluded by default |

---

## 5. Enforcement Statement

This charter establishes **binding constraints** on all Helix-GEX system components.

### 5.1 Phase 4 / 4.1 (Structure Advisory Engine)

The Structure Advisory Engine (`src/core/structure_advisory.py`) **SHALL**:

- Only surface structures enumerated in Section 3 (Allowed Strategies)
- Reject all structures enumerated in Section 4 (Excluded Strategies)
- Enforce the `STRUCTURE_CATALOG` as the single source of truth for allowed structures
- Produce explicit rejection reasons for every non-recommended structure

### 5.2 Phase 5 (Execution Assistant)

The Execution Assistant (`src/core/execution_assistant.py`) **SHALL**:

- Only accept execution requests for structures enumerated in Section 3
- Reject any execution request for structures not in the allowed list
- Assert structure validity against this charter before any execution pathway
- Log all execution attempts with structure name and charter validation status

### 5.3 Charter Amendment Process

Any addition to the Allowed Strategies list **REQUIRES**:

| Step | Requirement |
|------|-------------|
| 1 | Formal charter update with version increment |
| 2 | Explicit risk governance review documenting regime fit and risk profile |
| 3 | Addition to `STRUCTURE_CATALOG` with all required fields |
| 4 | Unit test coverage for new structure's acceptance and rejection paths |
| 5 | Validation script demonstration of correct behavior |

**No implicit additions are permitted.** If a structure is not in this charter, it is excluded.

### 5.4 Binding Status

This charter is **BINDING** on:

- All current Helix-GEX modules
- All future development extending advisory or execution capabilities
- Any third-party integrations consuming Helix-GEX recommendations

Violations of this charter constitute a **system integrity failure** and must be treated as a critical defect.

---

## 6. Reference Integration

This charter is referenced in the following system locations:

| Location | Reference Type |
|----------|----------------|
| `README.md` | Documentation link |
| `src/core/structure_advisory.py` | Module docstring reference |
| `src/core/execution_assistant.py` | Assertion reference (Phase 5) |
| `STRUCTURE_CATALOG` | Authoritative structure definitions |

---

## 7. Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2025-12-24 | Helix-GEX Governance | Initial charter release |

---

## 8. Attestation

This Strategy Charter has been reviewed and approved for production use.

The Helix-GEX system operates within the boundaries defined herein.

**All strategies not explicitly allowed are explicitly forbidden.**

---

*End of Strategy Charter*
