import argparse
import logging
import os
import sqlite3
import time
from datetime import datetime

import pandas as pd
from playwright.sync_api import sync_playwright

OUTPUT_DIR = "output"
os.makedirs(OUTPUT_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(OUTPUT_DIR, "monitor.log")),
        logging.StreamHandler(),
    ],
)

DB_PATH = os.path.join(OUTPUT_DIR, "seen_jobs.db")
DEFAULT_KEYWORDS = ["python", "sql", "react", "developer", "analyst", "intern", "junior"]


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            url TEXT PRIMARY KEY,
            company TEXT,
            title TEXT,
            matched_skills TEXT,
            first_seen TEXT
        )
        """
    )
    conn.commit()
    return conn


def is_seen(conn, url):
    cur = conn.execute("SELECT 1 FROM jobs WHERE url = ?", (url,))
    return cur.fetchone() is not None


def save_job(conn, job):
    conn.execute(
        "INSERT OR IGNORE INTO jobs (url, company, title, matched_skills, first_seen) VALUES (?, ?, ?, ?, ?)",
        (job["url"], job["company"], job["title"], job["matched_skills"], job["first_seen"]),
    )
    conn.commit()


def match_keywords(text, keywords):
    lower_text = text.lower()
    return [kw for kw in keywords if kw in lower_text]


def scrape_company(page, company, url, keywords, retries=2):
    found = []
    for attempt in range(1, retries + 1):
        try:
            logging.info(f"Checking {company} (attempt {attempt}/{retries}): {url}")
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2000)

            links = page.locator("a[href]").all()
            for link in links:
                title = (link.inner_text() or "").strip()
                href = link.get_attribute("href") or ""

                if not title or len(title) < 4 or not href:
                    continue

                if href.startswith("/"):
                    base = "/".join(url.split("/")[:3])
                    href = base + href

                matched = match_keywords(title, keywords)
                if matched:
                    found.append(
                        {
                            "company": company,
                            "title": title,
                            "matched_skills": ", ".join(matched),
                            "url": href,
                            "first_seen": datetime.now().strftime("%Y-%m-%d %H:%M"),
                        }
                    )
            return found
        except Exception as e:
            logging.warning(f"Attempt {attempt} failed for {company}: {e}")
            if attempt < retries:
                time.sleep(2)
            else:
                logging.error(f"Giving up on {company} ({url})")
    return found


def parse_args():
    parser = argparse.ArgumentParser(description="Monitor company career portals for new job listings.")
    parser.add_argument("--companies", default="companies.csv", help="Path to CSV with company,url,platform columns")
    parser.add_argument("--skills", default=",".join(DEFAULT_KEYWORDS), help="Comma-separated keywords to match")
    parser.add_argument("--headed", action="store_true", help="Run browser visibly instead of headless")
    parser.add_argument("--reset-db", action="store_true", help="Clear seen_jobs.db before scanning")
    return parser.parse_args()


def main():
    args = parse_args()
    keywords = [k.strip().lower() for k in args.skills.split(",") if k.strip()]

    if not os.path.exists(args.companies):
        logging.error(f"Missing {args.companies}. Please create it first.")
        return

    if args.reset_db and os.path.exists(DB_PATH):
        os.remove(DB_PATH)
        logging.info("Reset seen_jobs.db")

    companies_df = pd.read_csv(args.companies)
    conn = init_db()
    new_jobs = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headed)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        )
        page = context.new_page()

        for _, row in companies_df.iterrows():
            company = str(row["company"]).strip()
            url = str(row["url"]).strip()
            jobs = scrape_company(page, company, url, keywords)

            for job in jobs:
                if not is_seen(conn, job["url"]):
                    save_job(conn, job)
                    new_jobs.append(job)

        browser.close()

    conn.close()

    if new_jobs:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = os.path.join(OUTPUT_DIR, f"new_jobs_{timestamp}.xlsx")
        pd.DataFrame(new_jobs).to_excel(out_path, index=False)
        logging.info(f"Saved {len(new_jobs)} new jobs to {out_path}")
    else:
        logging.info("No new matching jobs found.")


if __name__ == "__main__":
    main()
