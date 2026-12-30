# Kisan Voice (AgreFarm)

A Telugu-first, voice-enabled agricultural assistant for Indian farmers. Farmers speak (or type, or send a crop photo) and receive grounded, spoken Telugu advice on weather, fertilizer doses, crop selection, and crop health — with safety checks that prevent hallucinated fertilizer/pesticide numbers.

## Features

- **Voice in, voice out**: Records Telugu speech (up to 30s), transcribes via Gnani STT (`prisma-v3.0`), replies in spoken Telugu via Gnani TTS (`timbre-v3.0`) with 13 inline audio tags for a natural voice.
- **Weather forecasts**: 7-day Open-Meteo (ECMWF) forecast with OpenWeatherMap fallback; today/tomorrow/day-after/multi-day/week/specific-day queries; rain windows, spray/heat/heavy-rain advisories.
- **Fertilizer doses**: Verified NPK doses from a curated `dose_table` (per crop/stage/season/soil), scaled to farm acreage; asks a Telugu follow-up when crop/stage missing; never invents doses.
- **Crop advisor**: Ranks up to 3 suitable crops from `crop_rules` + pgvector advisory doc chunks, with Tavily web fallback only when no docs match; uses weather context.
- **Crop doctor**: Gemini vision diagnosis of a crop photo (pest/disease/nutrient stress) with clarity check and safe next step; never gives pesticide dosage.
- **Location aware**: GPS with multi-sample accuracy, reverse geocoding (Nominatim + OpenWeatherMap), manual village/district entry; per-session farm profile (crop, sowing date, acres, soil, water).
- **Conversation memory**: Last 3 (human/AI) turns per session for follow-up continuity.
- **Safety guardrails**: Validates every fertilizer/weather number in the reply against grounded agent output; replaces unsafe replies with a safe Telugu message; prohibits pesticide doses.
- **Streaming UX**: Progressive SSE (`/api/ask/fast`) — transcript → answer text → MP3 audio chunks → done, with sentence-level safety and ordered TTS.
- **Observability**: Per-request trace log (router/agents/writer/safety/TTS with latency and errors) persisted to Postgres; `/api/trace/{request_id}`.
- **Rate limiting**: Per-IP sliding window (20 req/60s) to protect API keys on the public URL.
- **Caching**: Weather/geocode/api cache in Postgres (`api_cache`); TTS audio cache in Supabase Storage (`tts-cache` bucket).
- **Health endpoint**: `/api/health` reports DB connectivity and missing env keys.

## Architecture

```
Browser (React)  ──SSE──►  FastAPI  ──►  LangGraph
   voice/photo/text              │            │
                                 │            ├── router (Gemini + keyword fallback)
                                 │            ├── agents (weather, fertilizer, crop, doctor)
                                 │            ├── writer (Gemini Telugu)
                                 │            └── safety (deterministic checks)
                                 │
                                 └── Gnani STT/TTS, Open-Meteo/OWM, Tavily, Supabase Postgres+Storage
```

LangGraph flow: `START → router → agents → writer → safety → END`.

## Tech Stack

- **Backend**: Python 3.12, FastAPI, LangGraph, asyncpg, httpx, google-genai, pypdf
- **Frontend**: React 19, Vite 6 (no extra UI libs)
- **Database**: Supabase Postgres + pgvector (768-dim embeddings)
- **Storage**: Supabase Storage (`tts-cache` private bucket)
- **LLM**: Google Gemini (router/writer/vision/embeddings)
- **Speech**: Gnani Vachana (STT `prisma-v3.0`, TTS `timbre-v3.0`)
- **Weather**: Open-Meteo (primary) + OpenWeatherMap (geocoding/fallback)
- **Search**: Tavily (crop advisory fallback)
- **Deploy**: Docker (multi-stage: Node build → Python) on Render (free, 512MB)

## Repository Layout

```
AgreFarm/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI routes, rate limit, lifespan
│   │   ├── config.py            # Settings from env
│   │   ├── graph.py             # LangGraph builder
│   │   ├── state.py             # KisanState TypedDict
│   │   ├── agents/              # router, weather, fertilizer, crop, doctor, safety, writer
│   │   ├── services/            # gnani, gemini, openmeteo, openweather, streaming, tavily, http_client
│   │   ├── db/                  # pool, queries, schema.sql
│   │   └── utils/               # telugu_numbers
│   ├── tests/                   # pytest
│   ├── scripts/                 # check_services.py, eval_weather.py
│   └── requirements.txt
├── frontend/
│   ├── src/                     # App.jsx, components/, utils/
│   ├── index.html
│   └── package.json
├── Dockerfile
├── render.yaml
└── README.md
```

## Backend API

Base path `/api`.

| Method | Path | Description |
|---|---|---|
| GET/HEAD | `/health` | Health: DB status + missing env keys |
| GET | `/profile/{session_id}` | Read farm profile |
| PUT | `/profile/{session_id}` | Upsert farm profile |
| GET | `/history/{session_id}?limit=20` | Recent answered turns (restores chat after reload) |
| GET | `/trace/{request_id}` | Request + trace log steps |
| GET | `/reverse-geocode?lat=&lon=` | Reverse geocode GPS → village/district/state |
| POST | `/ask` | Synchronous full response (JSON) |
| POST | `/ask/stream` | SSE streaming (STT inside SSE) |
| POST | `/ask/fast` | Progressive SSE (transcript → answer → MP3 chunks → done) |

`/ask*` accepts multipart form: `session_id`, `text`, `village`, `district`, `lat`, `lon`, `lang` (`te` default | `kn`; drives STT/TTS language and reply language), `audio` (WAV), `photo` (image).

Response fields: `request_id`, `session_id`, `transcript`, `answer` (display_te), `speech_te`, `audio_base64`/`audio_content_type` (or SSE audio chunks), `agents`, `safety_passed`, `traces`, `followup`.

## Agents

- **router**: Gemini structured routing (intents + slots: crop, stage, acres, soil, water, season, location, timeframe/num_days/target_date) with deterministic Telugu/English keyword fallback and fast-path skip.
- **weather**: Open-Meteo 7-day + OWM fallback; location from query (overrides saved GPS) or profile; forecast window selection; advice flags.
- **fertilizer**: SQL lookup in `dose_table`; per-acre → total by acres; follow-up if crop/stage missing.
- **crop**: `crop_rules` + pgvector `doc_chunks` (Gemini embeddings); Tavily fallback only if no docs; Gemini ranks ≤3 crops.
- **doctor**: Gemini vision on resized photo; clarity check; never pesticide dosage.
- **writer**: Gemini Telugu writer producing `display_te` (clean) + `speech_te` (tagged, numbers as words); deterministic fallback.
- **safety**: Validates fertilizer/weather numbers; rejects pesticide doses; replaces unsafe output.

## Data Model (Postgres)

Tables: `farm_profile`, `dose_table`, `crop_rules`, `doc_chunks` (vector(768)), `api_cache`, `requests`, `trace_log`. RLS enabled with no policies (service-role/direct access only). See `backend/app/db/schema.sql`. Also create a private Storage bucket `tts-cache`.

## Environment Variables

Required (see `config.py` `REQUIRED_KEYS`):

```
GEMINI_API_KEY, GEMINI_MODEL, GEMINI_EMBED_MODEL,
GNANI_API_KEY, GNANI_STT_MODEL, GNANI_TTS_MODEL, GNANI_TTS_VOICE,
OPENWEATHERMAP_API_KEY, TAVILY_API_KEY,
DATABASE_URL, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY
```

Optional overrides: `GEMINI_ROUTER_MODEL`, `GEMINI_WRITER_MODEL`, `GEMINI_VISION_MODEL`, `GNANI_TTS_CONTAINER` (mp3), `GNANI_TTS_SAMPLE_RATE` (24000), `WEATHER_PROVIDER` (openmeteo_primary), `WEATHER_CACHE_TTL_SECONDS` (1800), `STRICT_CONFIG`, plus runtime limits (`MAX_AUDIO_BYTES`, `MAX_PHOTO_BYTES`, `MAX_TEXT_CHARS`, `RATE_LIMIT_*`, `LLM_TIMEOUT_SECONDS`, `HTTP_TIMEOUT_SECONDS`, `TTS_CACHE_BUCKET`), `TRUSTED_PROXY_HOPS` (default 1; reverse-proxy hops used to read the client IP from `X-Forwarded-For` for rate limiting, 0 = ignore header), `TTS_CACHE_MAX_CHARS` (160; only short/reusable utterances are cached), `TRACE_RETENTION_DAYS` (30; old requests/traces and expired `api_cache` rows are pruned every 6h).

## Setup (Local)

Backend:
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp ../.env .env   # fill values
# Run schema.sql in Supabase SQL editor; create tts-cache bucket
uvicorn app.main:app --reload --port 8000
```

Frontend:
```bash
cd frontend
npm install
npm run dev   # Vite dev server; proxy /api to backend if configured
```

Apply DB schema: run `backend/app/db/schema.sql` in the Supabase SQL editor (re-run it after upgrades: it is idempotent and adds the performance indexes, including the HNSW vector index).

Smoke test services:
```bash
cd backend && python scripts/check_services.py
```

Run tests:
```bash
cd backend && pytest -q
```

## Deployment

Docker (multi-stage):
```bash
docker build -t kisan-voice .
docker run -p 10000:10000 --env-file .env kisan-voice
```
The Dockerfile builds the frontend (`npm ci && npm run build`) into `frontend/dist`, copies it to `backend/static`, and runs `uvicorn app.main:app` on `$PORT` (default 10000). FastAPI mounts `static/` at `/` (SPA fallback via `html=True`).

Render: `render.yaml` defines a Docker web service with health check `/api/health` and all env vars (sync:false for secrets).

## Frontend Notes

- Mobile-first, Telugu UI; mic button with adaptive VAD (2s silence auto-stop, max 30s).
- Location picker: GPS multi-sample (8s, target ≤30m) + manual village/district/acres.
- Photo capture via camera (`capture="environment"`), client-side resize to 1024px.
- Streaming MP3 player uses MediaSource Extensions with buffered Blob fallback and mobile autoplay unlock via user gesture.
- Replay stored chunks for instant re-listen; falls back to browser `speechSynthesis` if TTS unavailable.

## Safety & Guardrails

- Fertilizer doses come only from `dose_table`; numbers in replies are validated against the lookup result.
- Weather numbers validated against the forecast; mismatched weather-only replies are replaced with deterministic Telugu output.
- Crop doctor never emits pesticide/fungicide/insecticide dosage.
- Rate limiting and input size limits (audio 8MB, photo 2MB, text 1000 chars).
- RLS on all tables; secrets via env (never committed).

## License

Proprietary / not specified.