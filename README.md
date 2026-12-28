# Veriflow

[![Veriflow QA Pipeline](https://github.com/amertareen82-byte/Veri-Flow/actions/workflows/veriflow.yml/badge.svg)](https://github.com/amertareen82-byte/Veri-Flow/actions/workflows/veriflow.yml)

Modular QA and regression-testing pipeline combining Playwright browser telemetry, multimodal Gemini analysis (`gemini-3.5-flash-lite`), SQLite state tracking, multi-format reports, and GitHub Actions CI.

## Architecture (5 Subsets)

1. **Runner (`subset1_runner.py`)**: Executes Playwright browser runs, captures screenshots, and records interaction/error telemetry.
2. **Brain (`subset2_brain.py`)**: Analyzes run telemetry and screenshots via `google-genai` (`GEMINI_LIVE`), with an automatic `FALLBACK_OFFLINE` path when offline or unauthenticated.
3. **State Tracker (`subset3_state_tracker.py`)**: Persists run history in SQLite, computes run hashes, and flags regressions against prior runs.
4. **Reporter (`subset4_reporter.py`)**: Generates `report.json`, `report.md`, and `report.html`.
5. **Orchestrator (`subset5_pipeline.py`)**: Runs Subsets 1-4 end-to-end, writes `pipeline_manifest.json` (and `batch_manifest_*.json` in batch mode), and enforces CI gates.
# Veriflow

Modular QA and regression-testing pipeline combining Playwright browser telemetry, multimodal Gemini analysis (`gemini-3.5-flash-lite`), SQLite state tracking, multi-format reports, and GitHub Actions CI.

## Architecture (5 Subsets)

1. **Runner (`subset1_runner.py`)**: Executes Playwright browser runs, captures screenshots, and records interaction/error telemetry.
2. **Brain (`subset2_brain.py`)**: Analyzes run telemetry and screenshots via `google-genai` (`GEMINI_LIVE`), with an automatic `FALLBACK_OFFLINE` path when offline or unauthenticated.
3. **State Tracker (`subset3_state_tracker.py`)**: Persists run history in SQLite, computes run hashes, and flags regressions against prior runs.
4. **Reporter (`subset4_reporter.py`)**: Generates `report.json`, `report.md`, and `report.html`.
5. **Orchestrator (`subset5_pipeline.py`)**: Runs Subsets 1-4 end-to-end, writes `pipeline_manifest.json` (and `batch_manifest_*.json` in batch mode), and enforces CI gates.

## Setup

1. Clone the repository and enter the project directory:
   ```bash
   git clone https://github.com/amertareen82-byte/Veri-Flow.git
   cd Veri-Flow
