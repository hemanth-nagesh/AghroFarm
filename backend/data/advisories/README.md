# Advisory PDFs

Place official Telugu/English university advisory PDFs (e.g., ANGRAU Vyavasaya Panchangam, PJTSAU Package of Practices) in this directory.

Then run:

```bash
cd backend
python -m app.db.seed
```

`seed.py` extracts text from every `*.pdf` file here, splits it into overlapping chunks, embeds each chunk at 768 dimensions with `GEMINI_EMBED_MODEL`, and loads them into `doc_chunks` in Supabase Postgres.

PDFs in this folder are gitignored by default to keep the repository lightweight.
