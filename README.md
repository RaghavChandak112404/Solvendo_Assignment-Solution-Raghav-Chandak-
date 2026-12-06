# Solvendo Internship 2026 — Assignment Solutions

Solutions for **Problem A (The Reconciler)** and **Problem B (The Verifier)** from the Solvendo Internship 2026 assignment.

## Repository Structure

```text
.
├── Solvendo Internship 2026 - Two Problems.pdf
├── Prompt_history.pdf
├── Problem A/
│   ├── main.py              # Pure Python 3 standard-library entity resolution pipeline
│   ├── run.sh               # Single-core Linux execution wrapper
│   ├── SETUP.md             # Environment, usage, and validation instructions
│   ├── claims.json          # Expected Precision / Recall / F1 and methodology
│   ├── matches.csv          # Predicted (a_record_id, b_record_id) pairs (30,647 rows)
│   └── data/
│       ├── register_a.csv   # ~50,000 company records
│       ├── register_b.csv   # ~50,000 company records
│       ├── sample_key.csv   # Labelled validation pairs (2,500 A-record IDs)
│       └── check_format.py  # Official Problem A format checker
└── Problem B/
    ├── answers.json         # Verdicts, calibrated confidences, sources, and reasoning (30 claims)
    ├── claims_check.json    # Expected correct count, expected 3-class Brier score, methodology
    ├── research_notes.md    # Independent audit trail and claim-by-claim evidence notes
    └── data/
        ├── claims.json      # 30 factual claims (c-01 to c-30, as_of: 2026-12-04)
        └── check_format.py  # Official Problem B format checker
```

## Problem A — The Reconciler

- **Task**: Identify matching company records across two ~50,000-record registers (`register_a.csv` and `register_b.csv`) offline on **1 CPU core** in **under 90 seconds**.
- **Implementation**: Zero third-party dependencies (Python 3 standard library only) in `Problem A/main.py`, achieving a measured runtime of **~9–10 seconds** on 50,000 × 50,000 records.
- **Validation (`Problem A/claims.json`)**:
  - Held-out split (964 unique A-record IDs, grouped by `a_record_id` to prevent leakage): **Precision `0.9934`**, **Recall `0.9451`**, **F1 `0.9687`**.
  - 5-fold grouped cross-validation across all 2,500 IDs: out-of-fold **Precision `0.9962`**, **Recall `0.9448`**, **F1 `0.9698`**.
- **Run & Verify**:
  ```bash
  cd "Problem A"
  ./run.sh data/register_a.csv data/register_b.csv matches.csv
  python3 data/check_format.py matches.csv
  ```

## Problem B — The Verifier

- **Task**: Fact-check 30 international treaty and geopolitical claims (`c-01` to `c-30`, `as_of: 2026-12-04`) against official primary sources (UNTC, UN Official Documents, WTO, NATO, ICC, IAEA) with calibrated probabilities for three-class Brier scoring.
- **Results (`Problem B/answers.json`, `Problem B/claims_check.json`)**:
  - Verdict distribution: `13` `supported`, `11` `contradicted`, `6` `unverifiable`.
  - Calibrated expectations: **Expected Correct `28`** (`27.78 / 30`), **Expected Brier Score `0.13`** (`0.1301`).
- **Verify**:
  ```bash
  cd "Problem B"
  python3 data/check_format.py answers.json data/claims.json
  ```
