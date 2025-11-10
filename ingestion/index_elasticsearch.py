from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional
from urllib.parse import urlparse, urlunparse

from dotenv import load_dotenv

os.environ.setdefault("ELASTIC_CLIENT_APIVERSIONING", "1")

from elasticsearch import Elasticsearch, helpers
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_google_genai._common import GoogleGenerativeAIError
from tqdm import tqdm


load_dotenv()


@dataclass
class PageContent:
    path: Path
    page_title: str
    url: Optional[str]
    text: str
    source_file: str


class ElasticsearchContentIndexer:
    def __init__(
        self,
        input_dir: Path,
        es_host: str,
        index_name: str,
        chunk_size: int = 1200,
        chunk_overlap: int = 200,
        batch_size: int = 120,
        embedding_model: str = "models/embedding-001",
        embed_sleep: float = 0.0,
        embed_batch_size: int = 8,
        max_pages: Optional[int] = None,
        cache_dir: Path = Path("data/index_cache"),
        refresh_cache: bool = False,
    ) -> None:
        self.api_key = os.getenv("GOOGLE_API_KEY")
        if not self.api_key:
            raise RuntimeError("GOOGLE_API_KEY non impostata. Aggiungi la chiave all'ambiente/.env.")

        self.input_dir = input_dir
        self.es = Elasticsearch(
            self._normalize_es_host(es_host),
            headers={
                "accept": "application/vnd.elasticsearch+json; compatible-with=8",
                "content-type": "application/vnd.elasticsearch+json; compatible-with=8",
            },
        )
        self.index_name = index_name
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        self.batch_size = batch_size
        self.embed_batch_size = max(1, embed_batch_size)
        self.max_pages = max_pages
        self.embed_sleep = max(embed_sleep, 0.0)
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.refresh_cache = refresh_cache
        self.embeddings = GoogleGenerativeAIEmbeddings(
            model=embedding_model,
            google_api_key=self.api_key,
        )
        try:
            self.embedding_dimension = len(self.embeddings.embed_query("dimension probe"))
        except GoogleGenerativeAIError as exc:
            raise RuntimeError(
                "Impossibile inizializzare gli embedding Gemini (verifica quota e billing)."
            ) from exc

    def run(self) -> None:
        files = sorted(self.input_dir.glob("*.json"))
        if not files:
            print(f"[index] Nessun file JSON trovato in {self.input_dir}")
            return

        self._ensure_index()
        batch: List[Dict[str, object]] = []
        total_chunks = 0

        total_pages = len(files)
        if self.max_pages is not None:
            total_pages = min(total_pages, self.max_pages)

        page_iter: Iterable[PageContent] = self._load_pages(files)
        if self.max_pages is not None:
            page_iter = islice(page_iter, self.max_pages)

        for page in tqdm(page_iter, total=total_pages, desc="Pagine"):
            documents = self._get_documents_for_page(page)
            if not documents:
                continue

            for document in documents:
                batch.append(
                    {
                        "_index": self.index_name,
                        "_id": document["chunk_id"],
                        "_source": document,
                    }
                )
                total_chunks += 1

                if len(batch) >= self.batch_size:
                    self._flush_batch(batch)
                    batch.clear()

        if batch:
            self._flush_batch(batch)

        print(f"[index] Caricati {total_chunks} chunk su Elasticsearch (indice '{self.index_name}').")

    def _ensure_index(self) -> None:
        if self.es.indices.exists(index=self.index_name):
            return

        mapping = {
            "mappings": {
                "properties": {
                    "page_title": {"type": "keyword"},
                    "url": {"type": "keyword"},
                    "source_file": {"type": "keyword"},
                    "chunk_id": {"type": "keyword"},
                    "chunk_order": {"type": "integer"},
                    "chunk_size": {"type": "integer"},
                    "chunk_text": {"type": "text"},
                    "title_embedding": {
                        "type": "dense_vector",
                        "dims": self.embedding_dimension,
                        "index": True,
                        "similarity": "cosine",
                    },
                    "content_embedding": {
                        "type": "dense_vector",
                        "dims": self.embedding_dimension,
                        "index": True,
                        "similarity": "cosine",
                    },
                }
            }
        }
        self.es.indices.create(index=self.index_name, body=mapping)
        print(f"[index] Creato indice '{self.index_name}' con dimensione embedding {self.embedding_dimension}.")

    def _flush_batch(self, batch: List[Dict[str, object]]) -> None:
        helpers.bulk(self.es, batch)

    def _load_pages(self, files: Iterable[Path]) -> Iterator[PageContent]:
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            title = self._extract_page_name(data)
            text = data.get("text") or ""
            if not text.strip():
                continue
            yield PageContent(
                path=path,
                page_title=title,
                url=data.get("url"),
                text=text,
                source_file=data.get("source_file", str(path)),
            )

    def _get_documents_for_page(self, page: PageContent) -> List[Dict[str, object]]:
        cache_path = self.cache_dir / f"{page.path.stem}.json"
        if cache_path.exists() and not self.refresh_cache:
            try:
                return json.loads(cache_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                print(f"[cache] Cache corrotta per {cache_path.name}, rigenero.")

        documents = self._compute_documents_for_page(page, cache_path)
        return documents

    def _compute_documents_for_page(
        self,
        page: PageContent,
        cache_path: Path,
    ) -> List[Dict[str, object]]:
        chunks = self.splitter.split_text(page.text)
        if not chunks:
            cache_path.write_text("[]", encoding="utf-8")
            return []

        title_embedding = self._embed_query(page.page_title)
        chunk_embeddings = self._embed_documents(chunks)
        chunk_bar = tqdm(
            total=len(chunks),
            desc=f"Chunk {page.path.stem}",
            unit="chunk",
            leave=False,
        )

        documents: List[Dict[str, object]] = []
        for idx, (chunk_text, chunk_embedding) in enumerate(
            zip(chunks, chunk_embeddings)
        ):
            chunk_id = f"{page.path.stem}__{idx:04d}"
            document = {
                "page_title": page.page_title,
                "url": page.url,
                "source_file": page.source_file,
                "chunk_id": chunk_id,
                "chunk_order": idx,
                "chunk_size": len(chunk_text),
                "chunk_text": chunk_text,
                "title_embedding": title_embedding,
                "content_embedding": chunk_embedding,
            }
            documents.append(document)
            chunk_bar.update(1)

        chunk_bar.close()
        cache_path.write_text(
            json.dumps(documents, ensure_ascii=False),
            encoding="utf-8",
        )
        return documents

    @staticmethod
    def _extract_page_name(payload: Dict[str, object]) -> str:
        title = payload.get("title")
        if isinstance(title, str) and title.strip():
            return title.split("|")[0].strip()
        source = payload.get("source_file")
        if isinstance(source, str) and source:
            return Path(source).stem
        return "Unknown"

    def _embed_query(self, text: str) -> List[float]:
        try:
            embedding = self.embeddings.embed_query(text)
        except GoogleGenerativeAIError as exc:
            raise RuntimeError(
                "Errore nel creare embedding con Gemini. "
                "Controlla la quota del modello oppure imposta una nuova API key."
            ) from exc
        self._maybe_sleep()
        return embedding

    def _embed_documents(self, texts: List[str]) -> List[List[float]]:
        vectors: List[List[float]] = []
        for i in range(0, len(texts), self.embed_batch_size):
            batch = texts[i : i + self.embed_batch_size]
            try:
                vectors.extend(self.embeddings.embed_documents(batch))
            except GoogleGenerativeAIError as exc:
                raise RuntimeError(
                    "Errore nel creare embedding per il contenuto. "
                    "Verifica che il tuo account abbia accesso agli endpoint Gemini di embedding."
                ) from exc
            self._maybe_sleep()
        return vectors

    def _maybe_sleep(self) -> None:
        if self.embed_sleep > 0:
            time.sleep(self.embed_sleep)

    @staticmethod
    def _normalize_es_host(host: str) -> str:
        """Ensure the URL has scheme and port (default 9200)."""
        if not host:
            raise ValueError("es_host non può essere vuoto.")

        value = host.strip()
        if "://" not in value:
            value = f"http://{value}"

        parsed = urlparse(value)
        netloc = parsed.netloc or parsed.path
        path = parsed.path if parsed.netloc else ""

        if not netloc:
            raise ValueError(f"es_host non valido: {host}")

        hostname = netloc
        if ":" not in hostname.split("]")[-1]:
            hostname = f"{hostname}:9200"

        normalized = urlunparse(
            (
                parsed.scheme or "http",
                hostname,
                path,
                "",
                "",
                "",
            )
        )
        return normalized


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Chunkizza il contenuto estratto e lo indicizza su Elasticsearch con embedding Gemini."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("data/content"),
        help="Cartella contenente i JSON con div#content.",
    )
    parser.add_argument(
        "--es-host",
        default="http://localhost:9200",
        help="Endpoint Elasticsearch (es. http://localhost:9200).",
    )
    parser.add_argument(
        "--index-name",
        default="himym_pages",
        help="Nome dell'indice Elasticsearch di destinazione.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=1200,
        help="Dimensione massima dei chunk di testo.",
    )
    parser.add_argument(
        "--chunk-overlap",
        type=int,
        default=200,
        help="Overlap tra chunk consecutivi.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=120,
        help="Numero di documenti per ogni bulk request.",
    )
    parser.add_argument(
        "--embedding-model",
        default="models/embedding-001",
        help="Nome del modello Gemini per gli embedding.",
    )
    parser.add_argument(
        "--embed-sleep",
        type=float,
        default=0.0,
        help="Pausa (in secondi) tra due richieste di embedding per rispettare il rate limit.",
    )
    parser.add_argument(
        "--embed-batch-size",
        type=int,
        default=8,
        help="Numero di chunk elaborati per singola chiamata di embedding.",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Limita il numero massimo di pagine elaborate (utile per test o quote ridotte).",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("data/index_cache"),
        help="Cartella dove memorizzare i chunk con embedding già calcolati.",
    )
    parser.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Rigenera la cache dei chunk ignorando i file già presenti.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    indexer = ElasticsearchContentIndexer(
        input_dir=args.input_dir,
        es_host=args.es_host,
        index_name=args.index_name,
        chunk_size=args.chunk_size,
        chunk_overlap=args.chunk_overlap,
        batch_size=args.batch_size,
        embedding_model=args.embedding_model,
        embed_sleep=args.embed_sleep,
        embed_batch_size=args.embed_batch_size,
        max_pages=args.max_pages,
        cache_dir=args.cache_dir,
        refresh_cache=args.refresh_cache,
    )
    indexer.run()


if __name__ == "__main__":
    main()
