# Advisory Documents

Place official Telugu/English university advisory PDFs or Markdown guides (e.g., ANGRAU Vyavasaya Panchangam, PJTSAU Package of Practices, UAS/ICAR reference guides) in this directory.

Then run:

```bash
cd backend
python -m app.db.seed
```

To seed only advisory documents (without touching `dose_table` or `crop_rules`), or a single document at a time:

```bash
python -m app.db.seed --advisories-only
python -m app.db.seed --doc "Karnataka Fertilizers, Crops, and Diseases.md"
python -m app.db.seed --doc "Raichur Farming Reference Guide.pdf"
```

Use `--dry-run` to preview chunk counts without calling Gemini or modifying Postgres, and `--truncate` (without `--doc`) to wipe `doc_chunks` first.

`seed.py` extracts text from every `*.pdf` and `*.md` file here (excluding this `README.md`), normalizes control characters and Markdown escapes, splits it into overlapping chunks, embeds each chunk at 768 dimensions with `GEMINI_EMBED_MODEL`, and replaces each document's rows in `doc_chunks` in Supabase Postgres.

PDFs in this folder are gitignored by default to keep the repository lightweight.
