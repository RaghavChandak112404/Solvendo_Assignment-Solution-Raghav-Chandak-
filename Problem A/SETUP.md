# Problem A — The Reconciler: Setup & Usage

## Requirements

- **Python**: Python 3.8 or newer (tested on Python 3.12.10).
- **Third-party dependencies**: **None**. The implementation uses only the Python 3 standard library (`argparse`, `collections`, `csv`, `hashlib`, `pathlib`, `re`, `sys`, `time`, `typing`).
- **Offline & Single-Core**: Requires **zero internet access**, zero package downloads, and executes strictly on **one CPU core** (single-threaded process).

## Offline Installation on a Clean Linux Machine

No `pip install` or virtual environment is required because there are no external dependencies. Ensure `python3` (3.8+) and `bash` are available:

```bash
python3 --version
chmod +x run.sh
```

If `run.sh` was transferred from Windows, ensure LF line endings (already written with LF):

```bash
sed -i 's/\r$//' run.sh
```

## Input CSV Structure

Both input CSV files (`register_a.csv`, `register_b.csv`) must be UTF-8 encoded with a header containing the 7 columns:

`record_id,name,jurisdiction,city,address_line,incorporated,registry_ref`

## Output Format

The generated `matches.csv` file is UTF-8 encoded with Unix LF (`\n`) line endings, **no header row**, and exactly two columns (`a_record_id,b_record_id`), containing one row per predicted positive matching pair with no duplicates and preserving valid many-to-many matches.

## Execution

From the `Problem A/` directory:

```bash
./run.sh register_a.csv register_b.csv matches.csv
```

Or with paths inside `data/`:

```bash
./run.sh data/register_a.csv data/register_b.csv matches.csv
```

Or invoking `main.py` directly:

```bash
python3 main.py data/register_a.csv data/register_b.csv matches.csv
```

### Single-Core Linux Verification

To enforce single-core execution explicitly on Linux:

```bash
taskset -c 0 ./run.sh data/register_a.csv data/register_b.csv matches.csv
```

## Official Format Checker

Validate the output format using the supplied format checker:

```bash
python3 data/check_format.py matches.csv
```

## Validation Procedure

To reproduce validation metrics against `data/sample_key.csv` (never used during production prediction):

```bash
python3 main.py data/register_a.csv data/register_b.csv matches.csv --validate data/sample_key.csv
```

This reports candidate recall, overall sample F1, the held-out split (grouped by `a_record_id`), and 5-fold grouped cross-validation results.

## Performance Constraints

- Target: `< 90 seconds` on `1 CPU core` for ~50,000 × 50,000 records, offline.
- Measured runtime on 50,000 × 50,000 records: **~9–10 seconds** (single-threaded, pure Python standard library).
