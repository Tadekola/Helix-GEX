# 🚀 Helix-GEX: Gamma Intelligence Engine

**Helix-GEX** is a professional-grade quantitative options analysis and execution system. It leverages **Gamma Exposure (GEX)** theory to identify market regimes, key liquidity walls, and high-probability option structures.

## 🌟 Core Capabilities

1.  **GEX Regime Detection**: Classifies the market as "Long Gamma" (Mean Reverting) or "Short Gamma" (Volatile).
2.  **Wall Identification**: Locates the "Call Wall" (Resistance) and "Put Wall" (Support) where dealer hedging is most active.
3.  **Structure Advisory**: Recommends regime-compatible option structures with explicit rationale.
4.  **Execution Assistant**: Human-approved execution with kill-switches and audit logging.
5.  **Governance**: Bound by a Strategy Charter that defines allowed/excluded structures.

## 🛠️ System Architecture (Phases 1-5)

```
src/
├── data/
│   ├── tradier.py      # Phase 1: Tradier API client
│   └── market.py       # Legacy: yfinance data (CLI/Dashboard)
├── core/
│   ├── gex.py          # Phase 2: GEX analysis engine
│   ├── eligibility.py  # Phase 3: Eligibility gating
│   ├── structure_advisory.py  # Phase 4/4.1: Structure recommendations
│   ├── pricing.py      # Black-Scholes calculator
│   ├── gamma.py        # Legacy GEX (CLI/Dashboard)
│   └── alpha.py        # Alpha context (Dashboard)
├── execution/
│   └── execution_assistant.py  # Phase 5: Human-approved execution
└── strategy/
    └── builder.py      # Legacy strategy builder (CLI/Dashboard)

scripts/                # Validation scripts for each phase
tests/                  # Unit tests (97 tests)
docs/                   # Governance documentation
```

## 📦 Installation

### Prerequisites
*   Python 3.10+
*   Pip

### Setup
1.  Clone the repository:
    ```bash
    git clone https://github.com/your-repo/helix-gex.git
    cd helix-gex
    ```

2.  Install dependencies:
    ```bash
    pip install -r requirements.txt
    ```

3.  Configure Tradier API (for Phase 1-5 pipeline):
    ```bash
    cp .env.example .env
    # Edit .env with your Tradier API key
    ```

## 🚀 Usage

### Option 1: Interactive Dashboard (Recommended)
Launch the full GUI with charts and live tables:
```bash
streamlit run app.py
```

### Option 2: CLI Mode
Run the engine from the command line for a quick text scan:
```bash
python main.py
```

### Sample Output
```text
===== GEX MARKET SCAN RESULTS =====
+----------+---------+------------+--------------+-----------+-------------+------------+-------------+
| Ticker   | Price   | Exp        | Regime       | Net GEX   |   Call Wall |   Put Wall | Strategy    |
+==========+=========+============+==============+===========+=============+============+=============+
| SPY      | $520.00 | 2024-05-17 | Long Gamma   | $150.2M   |       525.0 |      515.0 | Iron Condor |
+----------+---------+------------+--------------+-----------+-------------+------------+-------------+
```

## 🧠 Strategy Logic

| Regime | Net GEX | Behavior | Recommended Strategy |
| :--- | :--- | :--- | :--- |
| **Long Gamma** | Positive (+) | Mean Reverting, Low Vol | **Iron Condor**, **Call Ratio** (if near wall) |
| **Short Gamma** | Negative (-) | Accelerating, High Vol | **Long Straddle**, **Broken Wing Butterfly** |
| **Pinned** | Neutral | Stuck at Wall | **Iron Fly** (0DTE) |

## 📜 Strategy Charter

Helix-GEX operates under a **binding Strategy Charter** that defines the allowed and excluded option structures.

- **[Full Strategy Charter](docs/STRATEGY_CHARTER.md)** — Defines all allowed/excluded strategies with rationale
- All structures must have bounded risk and regime compatibility
- Excluded: Naked options, short straddles/strangles, synthetics, arbitrage constructs

This charter is enforced by the Structure Advisory Engine and will be enforced by the Execution Assistant.

## ⚠️ Disclaimer
This software is for educational and research purposes only. Options trading involves significant risk. 
Do not use this tool for live trading without verifying data and logic.
