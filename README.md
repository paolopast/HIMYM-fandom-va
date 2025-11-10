# HIMYM Fandom Virtual Assistant

Questo repository contiene l'intera pipeline per costruire un assistente RAG basato sulla wiki di *How I Met Your Mother*:

1. **Ingestion** (`ingestion/`): scarica tutte le pagine della wiki, estrae il `div#content`, genera chunk e calcola gli embedding Gemini indicizzandoli in Elasticsearch.
2. **Backend** (`backend/`): espone un'API FastAPI che interroga Elasticsearch, recupera 10 chunk rilevanti alla volta e genera la risposta tramite Gemini, tenendo traccia delle conversazioni.
3. **Frontend** (`frontend/`): applicazione Angular moderna e minimale che mostra la history, consente nuove chat e offre visibilità sui chunk utilizzati.

## Prerequisiti

- Python 3.10+
- Node.js 18+ (per il frontend Angular)
- Docker (per Elasticsearch)
- Chiave Google Gemini salvata nel file `.env` (`GOOGLE_API_KEY="..."`)

## 1. Ingestion & Indexing

Consulta `ingestion/README.md` per i passaggi completi. In sintesi:

```powershell
.\.venv\Scripts\python.exe -m pip install -r ingestion\requirements.txt
.\.venv\Scripts\python.exe ingestion\wiki_scraper.py
.\.venv\Scripts\python.exe ingestion\extract_content.py
docker build -t himym-elasticsearch docker\elasticsearch
docker run --name himym-es -p 9200:9200 -d himym-elasticsearch
.\.venv\Scripts\python.exe ingestion\index_elasticsearch.py --input-dir data\content --es-host http://localhost:9200 --index-name himym_pages --chunk-size 1200 --chunk-overlap 200 --embed-batch-size 8 --embed-sleep 0.25 --max-pages 200
```

La CLI salva automaticamente i chunk+embedding in `data/index_cache` per evitare ricalcoli.

## 2. Backend RAG API

```powershell
cd backend
..\ .venv\Scripts\python.exe -m pip install -r requirements.txt
..\ .venv\Scripts\python.exe -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Endpoint principali:

- `GET /health`: stato del servizio
- `GET /conversations`: lista conversazioni salvate
- `GET /conversations/{id}`: dettaglio
- `POST /chat`: `{ "message": "...", "conversation_id": "optional" }` → il backend recupera i 10 chunk più rilevanti via Elasticsearch, li passa al modello Gemini insieme alla history e restituisce risposta + contesto.

Le conversazioni vengono salvate in `backend/data/conversations` come file JSON.

## 3. Frontend

Il frontend è un progetto Angular standalone. Per avviarlo:

```powershell
cd frontend
npm install
npm start
```

Apri `http://localhost:4200`. L'interfaccia mostra:

- Lista conversazioni (colore blu/giallo in stile HIMYM)
- Chat con messaggi e history
- Contesto usato dal modello (max 10 chunk)

## Personalizzazioni

- Modifica le variabili nel file `.env` (`ES_HOST`, `ES_INDEX`, `LLM_MODEL`, ecc.) per cambiare backend o modelli.
- Per invalidare la cache degli embedding: `--refresh-cache` in `index_elasticsearch.py`.
- Per cambiare colori/stile, modifica `frontend/src/app/app.component.css` o `src/styles.css`.

## Struttura

```
backend/
  app/
    config.py          # settings e path
    rag.py             # retrieval + generation pipeline
    schemas.py         # modelli Pydantic
    storage.py         # salvataggio conversazioni
  main.py              # FastAPI entrypoint
frontend/
  angular.json
  src/
    main.ts            # bootstrap Angular standalone
    app/
      app.component.*  # UI conversazioni/chat/contesti
      api.service.ts   # integrazione con il backend FastAPI
ingestion/
  ...                  # scraper, estrattore e indicizzatore
```

Con questa struttura puoi scaricare, indicizzare e interrogare tutta la knowledge base HIMYM tramite un assistente virtuale end-to-end.
