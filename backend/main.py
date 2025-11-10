from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from elasticsearch import Elasticsearch
from langchain_google_genai import GoogleGenerativeAIEmbeddings, ChatGoogleGenerativeAI

from app.config import get_settings
from app.storage import ConversationStorage
from app.rag import RagAssistant
from app import schemas



settings = get_settings()

es_client = Elasticsearch(
    settings.es_host,
    headers={
        "accept": "application/vnd.elasticsearch+json; compatible-with=8",
        "content-type": "application/vnd.elasticsearch+json; compatible-with=8",
    },
)

embedding_model = GoogleGenerativeAIEmbeddings(
    model=settings.embedding_model,
    google_api_key=settings.google_api_key,
)

chat_model = ChatGoogleGenerativeAI(
    model=settings.llm_model,
    google_api_key=settings.google_api_key,
    temperature=0.2,
)

rag_assistant = RagAssistant(
    es=es_client,
    index_name=settings.es_index,
    embedding_model=embedding_model,
    chat_model=chat_model,
)

storage = ConversationStorage(settings.conversations_dir)

app = FastAPI(title="HIMYM RAG Assistant")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/conversations", response_model=list[schemas.ConversationSummary])
def list_conversations():
    return storage.list_conversations()


@app.get("/conversations/{conversation_id}", response_model=schemas.Conversation)
def get_conversation(conversation_id: str):
    conversation = storage.get_conversation(conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


@app.post("/chat", response_model=schemas.ChatResponse)
def chat(request: schemas.ChatRequest):
    conversation = None
    if request.conversation_id:
        conversation = storage.get_conversation(request.conversation_id)
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        title = request.message[:60]
        conversation = storage.create_conversation(title)

    history = conversation["messages"]
    rag_result = rag_assistant.create_response(request.message, history)

    storage.append_message(conversation["id"], "user", request.message)
    updated = storage.append_message(conversation["id"], "assistant", rag_result["answer"])

    return schemas.ChatResponse(
        conversation_id=updated["id"],
        assistant_message=rag_result["answer"],
        contexts=rag_result["contexts"],
        conversation=updated,
    )

