import argparse
import asyncio
import logging
import os
import sqlite3
from datetime import datetime

import pandas as pd
from playwright.async_api import async_playwright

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


async def block_heavy_resources(route):
    if route.request.resource_type in ("image", "media", "font", "stylesheet"):
        await route.abort()
    else:
        await route.continue_()


async def scrape_company(sem, context, company, url, keywords):
    found = []
    async with sem:
        page = await context.new_page()
        await page.route("**/*", block_heavy_resources)
        try:
            logging.info(f"Checking {company}: {url}")
            await page.goto(url, wait_until="domcontentloaded", timeout=12000)
            await page.wait_for_timeout(1000)

            links = await page.evaluate(
                """() => Array.from(document.querySelectorAll('a[href]')).map(a => ({
                    title: (a.innerText || '').trim(),
                    href: a.href || ''
                }))"""
            )

            for item in links:
                title = item["title"]
                href = item["href"]
                if not title or len(title) < 4 or not href:
                    continue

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
        except Exception as e:
            logging.warning(f"Skipped {company} ({url}): {str(e).splitlines()[0]}")
        finally:
            await page.close()
    return found


def parse_args():
    parser = argparse.ArgumentParser(description="Fast async career portal monitor.")
    parser.add_argument("--companies", default="companies.csv", help="Path to CSV file")
    parser.add_argument("--skills", default=",".join(DEFAULT_KEYWORDS), help="Comma-separated keywords")
    parser.add_argument("--headed", action="store_true", help="Show browser window")
    parser.add_argument("--reset-db", action="store_true", help="Clear seen_jobs.db first")
    parser.add_argument("--concurrency", type=int, default=5, help="Parallel tabs (default: 5)")
    return parser.parse_args()


async def run():
    args = parse_args()
    keywords = [k.strip().lower() for k in args.skills.split(",") if k.strip()]

    if not os.path.exists(args.companies):
        logging.error(f"Missing {args.companies}")
        return

    if args.reset_db and os.path.exists(DB_PATH):
        os.remove(DB_PATH)
        logging.info("Reset seen_jobs.db")

    companies_df = pd.read_csv(args.companies)
    conn = init_db()
    sem = asyncio.Semaphore(args.concurrency)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=not args.headed, args=["--disable-http2"])
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        )

        tasks = [
            scrape_company(sem, context, str(row["company"]).strip(), str(row["url"]).strip(), keywords)
            for _, row in companies_df.iterrows()
        ]
        results = await asyncio.gather(*tasks)
        await browser.close()

    new_jobs = []
    for jobs in results:
        for job in jobs:
            if not is_seen(conn, job["url"]):
                save_job(conn, job)
                new_jobs.append(job)

    conn.close()

    if new_jobs:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = os.path.join(OUTPUT_DIR, f"new_jobs_{timestamp}.xlsx")
        pd.DataFrame(new_jobs).to_excel(out_path, index=False)
        logging.info(f"Saved {len(new_jobs)} new jobs to {out_path}")
    else:
        logging.info("No new matching jobs found.")


if __name__ == "__main__":
    asyncio.run(run())
