<!--# Veriflow

Modular QA and regression-testing pipeline combining Playwright browser telemetry, multimodal Gemini analysis (`gemini-3.5-flash-lite`), SQLite state tracking, multi-format reports, and GitHub Actions CI.

## Architecture (5 Subsets)

1. **Runner (`subset1_runner.py`)**: Executes Playwright browser runs, captures screenshots, and records interaction/error telemetry.
2. **Brain (`subset2_brain.py`)**: Analyzes run telemetry and screenshots via `google-genai` (`GEMINI_LIVE`), with an automatic `FALLBACK_OFFLINE` path when offline or unauthenticated.
3. **State Tracker (`subset3_state_tracker.py`)**: Persists run history in SQLite, computes run hashes, and flags regressions against prior runs.
4. **Reporter (`subset4_reporter.py`)**: Generates `report.json`, `report.md`, and `report.html`.
5. **Orchestrator (`subset5_pipeline.py`)**: Runs Subsets 1–4 end-to-end, writes `pipeline_manifest.json` (and `batch_manifest_*.json` in batch mode), and enforces CI gates.

## Setup

```bash
python3 -m pip install playwright google-genai
python3 -m playwright install chromium
export GEMINI_API_KEY="your_api_key_here"
```

## Usage

### Single target with live AI + CI gates
```bash
python3 veriflow/src/veriflow/subset5_pipeline.py \
  --url [https://example.com](https://example.com) \
  --run-dir /tmp/vf_run \
  --db /tmp/vf_run/veriflow_state.sqlite \
  --run-id run_001 \
  --clean-artifacts \
  --require-live-ai \
  --fail-on-regression \
  --fail-on-status FAIL \
  --max-clicks 10
```

### Batch mode (`--urls-file`)
```bash
python3 veriflow/src/veriflow/subset5_pipeline.py \
  --urls-file /tmp/vf_urls.txt \
  --run-dir /tmp/vf_batch \
  --db /tmp/vf_batch/veriflow_state.sqlite \
  --max-clicks 6
```

## CLI Flags (`subset5_pipeline.py`)

| Flag | Purpose |
| :--- | :--- |
| `--url` | Single target URL to test (mutually exclusive with `--urls-file`) |
| `--urls-file` | Text file with one target URL per line (`#` comments ignored) |
| `--run-dir` | Output directory for artifacts, manifests, and reports |
| `--db` | Path to the SQLite state database |
| `--run-id` | Run identifier (or prefix in batch mode) |
| `--model` | Gemini model override (default: `gemini-3.5-flash-lite`) |
| `--max-clicks` / `--max-shots` / `--timeout-ms` | Playwright exploration and capture limits |
| `--clean-artifacts` | Removes prior screenshots, reports, and manifest before running |
| `--require-live-ai` | Exits non-zero if `GEMINI_API_KEY` is missing or mode is not `GEMINI_LIVE` |
| `--fail-on-regression` | Exits non-zero (code `1`) if Subset 3 detects a regression |
| `--fail-on-status` | Exits non-zero (code `1`) if `final_status` matches (e.g., `FAIL`) |

## GitHub Actions CI

`.github/workflows/veriflow.yml` runs on `main` pushes, pull requests, and `workflow_dispatch`:

- Installs Python dependencies and Chromium.
- Injects `GEMINI_API_KEY` from **Settings → Secrets and variables → Actions**.
- Executes `subset5_pipeline.py` with `--clean-artifacts`, `--fail-on-regression`, and `--fail-on-status FAIL`.
- Uploads `pipeline_manifest.json`, `analysis.json`, `report.json`, `report.md`, and `report.html` as the `veriflow-reports` artifact.  -->
