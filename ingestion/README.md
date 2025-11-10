# Ingestion

Il modulo di ingestion scarica l'intero contenuto della wiki di *How I Met Your Mother* a partire dalla pagina di indice `Special:AllPages`, seguendo la paginazione e salvando in locale ogni documento HTML.

## Requisiti

- Python 3.10+ (il repo include un virtual env `.venv`)
- Dipendenze definite in `ingestion/requirements.txt`

```powershell
.\.venv\Scripts\python.exe -m pip install -r ingestion\requirements.txt
```

## Download dei contenuti

Il comando seguente scarica tutte le pagine in `data/scraped` utilizzando 8 download concorrenti e 100 ms di pausa tra le richieste di listing:

```powershell
.\.venv\Scripts\python.exe ingestion\wiki_scraper.py --max-workers 8 --delay 0.1
```

Opzioni principali:

- `--output-dir`: cartella di destinazione (default `data/scraped`)
- `--max-workers`: numero di thread per il download parallelo (default 5)
- `--force`: forza il ri-download dei file esistenti
- `--delay`: pausa (in secondi) tra le richieste alla pagina `Special:AllPages`

Il downloader normalizza automaticamente i nomi file e aggiunge un hash per evitare collisioni; puoi rilanciare lo script senza perdere il lavoro gia svolto.

## Estrazione del contenuto rilevante

Per ogni pagina il contenuto utile è racchiuso nel tag `div` con `id="content"`. Il seguente comando estrae quel frammento (sia HTML che testo normalizzato) e lo salva come JSON in `data/content`:

```powershell
.\.venv\Scripts\python.exe ingestion\extract_content.py
```

Opzioni:

- `--input-dir`: directory degli HTML originali (default `data/scraped`)
- `--output-dir`: destinazione dei JSON estratti (default `data/content`)
- `--force`: rigenera i JSON anche se già presenti

Ogni file JSON contiene `url`, `title`, `html` (solo `div#content`) e `text`, pronti per le fasi successive (es. chunking/embedding).

## Elasticsearch locale

Per salvare i chunk indicizzati utilizziamo Elasticsearch in modalità single-node via Docker.

```powershell
docker build -t himym-elasticsearch docker\elasticsearch
docker run --name himym-es -p 9200:9200 -d himym-elasticsearch
```

Il Dockerfile (`docker/elasticsearch/Dockerfile`) parte dall'immagine ufficiale 8.15, disattiva la security per sviluppare in locale e imposta `discovery.type=single-node`.

## Indicizzazione con LangChain + Gemini

Il comando seguente chunkizza i JSON (RecursiveCharacterTextSplitter di LangChain), calcola gli embedding con Gemini (`GoogleGenerativeAIEmbeddings`) sia per il titolo sia per il testo del chunk e li indicizza su Elasticsearch:

```powershell
setx GOOGLE_API_KEY "<la-tua-api-key-gemini>"  # oppure usare il file .env
.\.venv\Scripts\python.exe ingestion\index_elasticsearch.py `
    --input-dir data\content `
    --es-host http://localhost:9200 `
    --index-name himym_pages `
    --chunk-size 1200 `
    --chunk-overlap 200 `
    --embed-sleep 0.25 `
    --embed-batch-size 8 `
    --max-pages 200
```

Ogni documento indicizzato contiene:

- `page_title`, `url`, `source_file`, `chunk_id`, `chunk_text`
- `title_embedding` (embedding del titolo completo)
- `content_embedding` (embedding del chunk)
- `--embed-sleep` permette di introdurre una pausa (in secondi) tra una chiamata di embedding e la successiva, utile per rispettare le quote Gemini; sono visibili due barre `tqdm`: una sul numero di pagine elaborate e una sui chunk della pagina corrente.
- `--embed-batch-size` controlla quanti chunk vengono inviati in una singola richiesta di embedding (riduce drasticamente il numero di call).
- `--max-pages` limita quante pagine indicizzare per run, utile quando si opera con la quota gratuita.
- `--cache-dir` specifica la cartella in cui salvare i chunk con embedding già calcolati (default `data/index_cache`); se i file sono presenti, il run successivo li riusa e non ricalcola gli embedding.
- `--refresh-cache` forza la rigenerazione dei file nella cache, utile quando vuoi aggiornare i chunk/embedding.

L'indice viene creato automaticamente con due campi `dense_vector` (stessa dimensione del modello Gemini scelto). Verifica rapida:

```powershell
curl http://localhost:9200/himym_pages/_count
```

## Verifica rapida

Per controllare quante pagine sono state salvate:

```powershell
(Get-ChildItem data\scraped -File | Measure-Object).Count
```
