from __future__ import annotations

import re
from typing import Dict, List

from elasticsearch import Elasticsearch
from langchain_google_genai import GoogleGenerativeAIEmbeddings, ChatGoogleGenerativeAI
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage


class RagAssistant:
    def __init__(
        self,
        es: Elasticsearch,
        index_name: str,
        embedding_model: GoogleGenerativeAIEmbeddings,
        chat_model: ChatGoogleGenerativeAI,
        top_k: int = 10,
    ) -> None:
        self.es = es
        self.index_name = index_name
        self.embedder = embedding_model
        self.chat_model = chat_model
        self.top_k = top_k

    def create_response(
        self,
        user_message: str,
        history: List[Dict[str, str]],
    ) -> Dict[str, object]:
        vector = self.embedder.embed_query(user_message)
        hits = self._search_chunks(vector)
        contexts, prompt_blocks = self._prepare_contexts(hits)

        context_text = "\n\n".join(prompt_blocks) or "Nessun contesto trovato per questa domanda."

        prompt_history = self._build_history(history)
        prompt_history.append(
            HumanMessage(
                content=(
                    "Sei un esperto della serie How I Met Your Mother. "
                    "Genera la risposta **solo** con le informazioni fornite. "
                    "Il testo finale deve essere HTML puro (p, ul, li, strong, em, ecc.) senza Markdown. "
                    "Ogni affermazione supportata deve citare la fonte con il formato "
                    '<sup data-ref="ID">[ID]</sup>. '
                    "All'interno del tag <sup> inserisci anche un link con href impostato sull'URL del contesto, "
                    'es: <sup data-ref="1"><a href="https://..." target="_blank">[1]</a></sup>. '
                    "Se il contesto non contiene la risposta, spiega cosa manca.\n\n"
                    f"Contesti disponibili:\n{context_text}\n\n"
                    f"Domanda dell'utente: {user_message}"
                )
            )
        )

        assistant_reply = self.chat_model.invoke(prompt_history).content
        assistant_reply = self._inject_links(assistant_reply, contexts)
        used_ids = self._extract_used_context_ids(assistant_reply)
        filtered_contexts = (
            [ctx for ctx in contexts if ctx["id"] in used_ids] if used_ids else contexts
        )

        return {"answer": assistant_reply, "contexts": filtered_contexts}

    def _search_chunks(self, vector: List[float]) -> List[Dict]:
        try:
            response = self.es.knn_search(
                index=self.index_name,
                knn={
                    "field": "content_embedding",
                    "query_vector": vector,
                    "k": self.top_k,
                    "num_candidates": self.top_k * 3,
                },
                source=["page_title", "url", "chunk_text"],
            )
            return response.get("hits", {}).get("hits", [])
        except Exception:
            return []

    def _prepare_contexts(self, hits: List[Dict]) -> tuple[List[Dict], List[str]]:
        contexts = []
        prompt_blocks = []
        seen_keys: set[str] = set()
        idx = 1
        for hit in hits:
            source = hit.get("_source", {})
            key = source.get("url") or source.get("page_title") or hit.get("_id")
            url = source.get("url")
            if not key or key in seen_keys or not url:
                continue
            seen_keys.add(key)
            context_id = str(idx)
            title = source.get("page_title") or "Titolo sconosciuto"
            contexts.append(
                {
                    "id": context_id,
                    "page_title": title,
                    "url": url,
                }
            )
            prompt_blocks.append(
                f"[{context_id}] Titolo: {title}\n"
                f"URL: {url}\n"
                f"Contenuto: {source.get('chunk_text')}"
            )
            idx += 1
            if len(contexts) >= self.top_k:
                break
        return contexts, prompt_blocks

    @staticmethod
    def _extract_used_context_ids(answer_html: str) -> List[str]:
        return re.findall(r'data-ref="(\d+)"', answer_html)

    @staticmethod
    def _inject_links(answer_html: str, contexts: List[Dict]) -> str:
        context_map = {ctx["id"]: ctx for ctx in contexts}

        def replace(match: re.Match) -> str:
            ctx_id = match.group(1)
            url = context_map.get(ctx_id, {}).get("url")
            if url:
                body = f'<a href="{url}" target="_blank" rel="noopener">[{ctx_id}]</a>'
            else:
                body = f"[{ctx_id}]"
            return f'<sup data-ref="{ctx_id}">{body}</sup>'

        pattern = re.compile(r'<sup[^>]*data-ref="(\d+)"[^>]*>.*?</sup>', re.IGNORECASE | re.DOTALL)
        return re.sub(pattern, replace, answer_html)

    def _build_history(self, history: List[Dict[str, str]]):
        messages = [
            SystemMessage(
                content=(
                    "Sei un assistente esperto della serie TV How I Met Your Mother. "
                    "Rispondi in italiano, cita sempre i titoli delle pagine rilevanti "
                    "e resta fedele alle informazioni ricevute."
                )
            )
        ]
        for message in history:
            if message["role"] == "assistant":
                messages.append(AIMessage(content=message["content"]))
            else:
                messages.append(HumanMessage(content=message["content"]))
        return messages
