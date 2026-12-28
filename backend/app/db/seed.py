"""Seed dose_table, crop_rules, and doc_chunks (from advisory PDFs) into Supabase Postgres."""

from __future__ import annotations

import asyncio
import csv
import logging
from pathlib import Path

from pypdf import PdfReader

from app.config import get_settings
from app.db.pool import close_pool, init_pool
from app.services.gemini import embed_text

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def _to_float(val: str | None) -> float | None:
    if val is None or str(val).strip() == "":
        return None
    return float(str(val).strip())


def _to_int(val: str | None) -> int | None:
    if val is None or str(val).strip() == "":
        return None
    return int(str(val).strip())


def _to_bool(val: str | None) -> bool:
    return str(val or "").strip().lower() in {"true", "1", "yes"}


def _chunk_text(text: str, chunk_size: int = 900, overlap: int = 150) -> list[str]:
    clean = " ".join(text.split())
    if not clean:
        return []
    chunks = []
    start = 0
    while start < len(clean):
        end = start + chunk_size
        chunks.append(clean[start:end])
        if end >= len(clean):
            break
        start = max(0, end - overlap)
    return chunks


async def seed_doses(pool) -> int:
    csv_path = DATA_DIR / "dose_table.csv"
    if not csv_path.exists():
        logger.warning("Missing %s; skipping dose_table seed.", csv_path)
        return 0
    rows = []
    with csv_path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if not row.get("crop") or not row.get("stage"):
                continue
            rows.append(
                (
                    row["crop"].strip(),
                    row["stage"].strip(),
                    (row.get("season") or "").strip() or None,
                    (row.get("soil") or "").strip() or None,
                    _to_float(row.get("n_kg_acre")),
                    _to_float(row.get("p2o5_kg_acre")),
                    _to_float(row.get("k2o_kg_acre")),
                    (row.get("source_url") or "").strip(),
                    _to_int(row.get("source_page")),
                    _to_bool(row.get("reviewed")),
                )
            )
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE TABLE dose_table RESTART IDENTITY")
        await conn.executemany(
            """
            INSERT INTO dose_table (
                crop, stage, season, soil, n_kg_acre, p2o5_kg_acre, k2o_kg_acre,
                source_url, source_page, reviewed
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
            """,
            rows,
        )
    logger.info("Seeded %d dose_table rows.", len(rows))
    return len(rows)


async def seed_crop_rules(pool) -> int:
    csv_path = DATA_DIR / "crop_rules.csv"
    if not csv_path.exists():
        logger.warning("Missing %s; skipping crop_rules seed.", csv_path)
        return 0
    rows = []
    with csv_path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if not row.get("crop"):
                continue
            rows.append(
                (
                    row["crop"].strip(),
                    (row.get("district") or "").strip() or None,
                    (row.get("season") or "").strip() or None,
                    (row.get("soil") or "").strip() or None,
                    (row.get("water_need") or "").strip() or None,
                    (row.get("notes") or "").strip() or None,
                    (row.get("source_url") or "").strip(),
                )
            )
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE TABLE crop_rules RESTART IDENTITY")
        await conn.executemany(
            """
            INSERT INTO crop_rules (crop, district, season, soil, water_need, notes, source_url)
            VALUES ($1,$2,$3,$4,$5,$6,$7)
            """,
            rows,
        )
    logger.info("Seeded %d crop_rules rows.", len(rows))
    return len(rows)


async def seed_advisories(pool) -> int:
    settings = get_settings()
    advisories_dir = DATA_DIR / "advisories"
    pdfs = sorted(advisories_dir.glob("*.pdf")) if advisories_dir.exists() else []
    if not pdfs:
        logger.info("No PDFs found in %s; skipping doc_chunks seed.", advisories_dir)
        return 0
    if not settings.GEMINI_API_KEY or not settings.GEMINI_EMBED_MODEL:
        logger.warning("GEMINI_API_KEY or GEMINI_EMBED_MODEL missing; skipping doc_chunks embeddings.")
        return 0

    inserted = 0
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE TABLE doc_chunks RESTART IDENTITY")
        for pdf in pdfs:
            reader = PdfReader(str(pdf))
            full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
            chunks = _chunk_text(full_text)
            for idx, chunk in enumerate(chunks, start=1):
                vec = await embed_text(chunk)
                vec_literal = "[" + ",".join(f"{x:.8f}" for x in vec) + "]"
                await conn.execute(
                    """
                    INSERT INTO doc_chunks (title, source_url, content, embedding)
                    VALUES ($1, $2, $3, $4::vector)
                    """,
                    f"{pdf.stem} (chunk {idx})",
                    f"file://{pdf.name}",
                    chunk,
                    vec_literal,
                )
                inserted += 1
    logger.info("Seeded %d doc_chunks from %d PDF(s).", inserted, len(pdfs))
    return inserted


async def main() -> None:
    pool = await init_pool()
    if pool is None:
        raise SystemExit("DATABASE_URL is required to run seed.py")
    try:
        await seed_doses(pool)
        await seed_crop_rules(pool)
        await seed_advisories(pool)
    finally:
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
