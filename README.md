# Automated Career Portal Monitor

A Python CLI tool that monitors company career portals using Playwright, filters listings by target skills, deduplicates seen jobs in SQLite, and exports new matches to Excel.

## Features
- Headless Browser Scraping: Uses Playwright to parse JavaScript-rendered job boards.
- Persistent Deduplication: Tracks seen job URLs in SQLite (output/seen_jobs.db) so only new postings are exported.
- CLI Configuration: Filter by custom skills, pass any CSV file, run headed/headless, or reset state.
- Retry & Logging: Handles transient page load failures with retries and writes execution logs to output/monitor.log.

## Setup
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium

## Usage
python main.py
python main.py --skills python,sql,react --reset-db
python main.py --companies companies.csv --headed
