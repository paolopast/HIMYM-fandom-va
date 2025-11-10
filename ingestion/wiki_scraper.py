from __future__ import annotations

import argparse
import hashlib
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Iterable, List, Optional, Set
from urllib.parse import urljoin, urlparse, unquote

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


ALL_PAGES_URL = "https://how-i-met-your-mother.fandom.com/wiki/Special:AllPages"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class HimymWikiScraper:
    def __init__(
        self,
        start_url: str = ALL_PAGES_URL,
        output_dir: Path = Path("data/scraped"),
        max_workers: int = 5,
        request_timeout: int = 20,
        retry_total: int = 5,
        delay_between_requests: float = 0.0,
        force: bool = False,
    ) -> None:
        self.start_url = start_url
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.max_workers = max_workers
        self.request_timeout = request_timeout
        self.delay_between_requests = delay_between_requests
        self.force = force
        self.session = self._build_session(retry_total)

    def _build_session(self, retry_total: int) -> requests.Session:
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            }
        )
        retry = Retry(
            total=retry_total,
            read=retry_total,
            connect=retry_total,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET", "HEAD"),
        )
        adapter = HTTPAdapter(max_retries=retry)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    def collect_page_urls(self) -> List[str]:
        seen_listing_urls: Set[str] = set()
        discovered_pages: List[str] = []
        seen_pages: Set[str] = set()
        next_url: Optional[str] = self.start_url

        while next_url:
            if next_url in seen_listing_urls:
                print(f"[collect] Already visited {next_url}, stopping to avoid loop.")
                break

            print(f"[collect] Fetching listing page: {next_url}")
            seen_listing_urls.add(next_url)
            soup = self._fetch_soup(next_url)
            page_links = self._extract_page_links(soup)

            new_links = 0
            for link in page_links:
                if link not in seen_pages:
                    seen_pages.add(link)
                    discovered_pages.append(link)
                    new_links += 1

            print(f"[collect] Found {new_links} new pages (total {len(discovered_pages)}).")
            next_url = self._extract_next_listing_url(soup)

        return discovered_pages

    def download_pages(self, page_urls: Iterable[str]) -> None:
        urls = list(page_urls)
        if not urls:
            print("[download] No page URLs to download.")
            return

        print(f"[download] Downloading {len(urls)} pages to {self.output_dir}")

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = {
                executor.submit(self._download_single_page, url): url for url in urls
            }
            for future in as_completed(futures):
                url = futures[future]
                try:
                    future.result()
                except Exception as exc:  # noqa: BLE001
                    print(f"[download] Failed to download {url}: {exc}")

    def _fetch_soup(self, url: str) -> BeautifulSoup:
        response = self.session.get(url, timeout=self.request_timeout)
        response.raise_for_status()
        if self.delay_between_requests:
            time.sleep(self.delay_between_requests)
        return BeautifulSoup(response.text, "html.parser")

    def _extract_page_links(self, soup: BeautifulSoup) -> List[str]:
        container = soup.find("div", class_="mw-allpages-body")
        if not container:
            print("[collect] Warning: could not locate mw-allpages-body on listing page.")
            return []

        links = []
        for anchor in container.find_all("a", href=True):
            href = anchor["href"]
            absolute = urljoin(ALL_PAGES_URL, href)
            if "/wiki/" not in absolute:
                continue
            links.append(absolute)
        return links

    def _extract_next_listing_url(self, soup: BeautifulSoup) -> Optional[str]:
        nav = soup.find("div", class_="mw-allpages-nav")
        if not nav:
            return None

        candidate = None
        for anchor in nav.find_all("a", href=True):
            text = (anchor.get_text() or "").strip().lower()
            rel = (anchor.get("rel") or [""])[0].lower() if anchor.get("rel") else ""
            title = (anchor.get("title") or "").lower()
            classes = anchor.get("class", [])
            if (
                "next page" in text
                or "next page" in title
                or rel == "next"
                or ("mw-allpages-nav-next" in classes)
            ):
                candidate = anchor
                break

        if not candidate:
            return None

        return urljoin(ALL_PAGES_URL, candidate["href"])

    def _download_single_page(self, url: str) -> None:
        target_path = self.output_dir / self._make_filename(url)
        if target_path.exists() and not self.force:
            print(f"[download] Skipping existing {target_path.name}")
            return

        response = self.session.get(url, timeout=self.request_timeout)
        response.raise_for_status()
        target_path.write_bytes(response.content)
        print(f"[download] Saved {url} -> {target_path.name}")

    def _make_filename(self, url: str) -> str:
        parsed = urlparse(url)
        slug = unquote(parsed.path.rsplit("/", 1)[-1]) or "index"
        slug = slug.replace("/", "__").replace(":", "_")
        safe_slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in slug)
        safe_slug = safe_slug.strip("_") or "page"
        digest = hashlib.md5(url.encode("utf-8")).hexdigest()[:8]
        return f"{safe_slug}_{digest}.html"


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download all How I Met Your Mother fandom wiki pages."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/scraped"),
        help="Directory where HTML files will be stored.",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=5,
        help="Number of concurrent downloads.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download pages even if the HTML file already exists.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.0,
        help="Optional delay (seconds) between listing page requests.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> None:
    args = parse_args(argv)
    scraper = HimymWikiScraper(
        output_dir=args.output_dir,
        max_workers=args.max_workers,
        delay_between_requests=args.delay,
        force=args.force,
    )
    page_urls = scraper.collect_page_urls()
    scraper.download_pages(page_urls)


if __name__ == "__main__":
    main(sys.argv[1:])
