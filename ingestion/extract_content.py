from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from bs4 import BeautifulSoup


@dataclass
class ExtractionResult:
    source_file: Path
    output_file: Path
    url: Optional[str]
    title: Optional[str]
    html: str
    text: str

    def as_dict(self) -> dict:
        return {
            "source_file": str(self.source_file),
            "output_file": str(self.output_file),
            "url": self.url,
            "title": self.title,
            "html": self.html,
            "text": self.text,
        }


class RelevantContentExtractor:
    def __init__(
        self,
        input_dir: Path = Path("data/scraped"),
        output_dir: Path = Path("data/content"),
        force: bool = False,
    ) -> None:
        self.input_dir = input_dir
        self.output_dir = output_dir
        self.force = force
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def run(self) -> None:
        html_files = sorted(self._iter_html_files())
        if not html_files:
            print(f"[extract] No HTML files found in {self.input_dir}")
            return

        print(
            f"[extract] Processing {len(html_files)} source files "
            f"from {self.input_dir} into {self.output_dir}"
        )

        for html_path in html_files:
            result_path = self.output_dir / (html_path.stem + ".json")
            if result_path.exists() and not self.force:
                print(f"[extract] Skipping existing {result_path.name}")
                continue

            try:
                extraction = self._extract_single(html_path, result_path)
            except Exception as exc:  # noqa: BLE001
                print(f"[extract] Failed on {html_path.name}: {exc}")
                continue

            if extraction is None:
                print(f"[extract] Missing div#content in {html_path.name}, skipping.")
                continue

            payload = json.dumps(extraction.as_dict(), ensure_ascii=False, indent=2)
            result_path.write_text(payload, encoding="utf-8")
            print(f"[extract] Saved {result_path.name}")

    def _iter_html_files(self) -> Iterable[Path]:
        if not self.input_dir.exists():
            return []
        return self.input_dir.glob("*.html")

    def _extract_single(
        self,
        html_path: Path,
        output_path: Path,
    ) -> Optional[ExtractionResult]:
        html = html_path.read_text(encoding="utf-8", errors="ignore")
        soup = BeautifulSoup(html, "html.parser")
        content = soup.find("div", id="content")
        if content is None:
            return None

        html_fragment = content.decode()
        text_content = content.get_text(separator="\n", strip=True)
        url = self._extract_url(soup)
        title = self._extract_title(soup)

        return ExtractionResult(
            source_file=html_path,
            output_file=output_path,
            url=url,
            title=title,
            html=html_fragment,
            text=text_content,
        )

    @staticmethod
    def _extract_url(soup: BeautifulSoup) -> Optional[str]:
        canonical = soup.find("link", rel="canonical")
        if canonical and canonical.get("href"):
            return canonical["href"]
        og_url = soup.find("meta", property="og:url")
        if og_url and og_url.get("content"):
            return og_url["content"]
        return None

    @staticmethod
    def _extract_title(soup: BeautifulSoup) -> Optional[str]:
        if soup.title and soup.title.string:
            return soup.title.get_text(strip=True)
        og_title = soup.find("meta", property="og:title")
        if og_title and og_title.get("content"):
            return og_title["content"].strip()
        return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Estrae il contenuto rilevante (div#content) dalle pagine scaricate."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("data/scraped"),
        help="Cartella che contiene gli HTML scaricati.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/content"),
        help="Cartella in cui salvare i file JSON con il contenuto rilevante.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Rigenera i file JSON anche se esistono già.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    extractor = RelevantContentExtractor(
        input_dir=args.input_dir,
        output_dir=args.output_dir,
        force=args.force,
    )
    extractor.run()


if __name__ == "__main__":
    main()

