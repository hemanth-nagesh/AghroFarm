"""Seed dose_table, crop_rules, and doc_chunks (from advisory PDF/Markdown docs) into Supabase Postgres."""

from __future__ import annotations

import argparse
import asyncio
import csv
import logging
import re
from pathlib import Path
from typing import Iterable

from pypdf import PdfReader

from app.config import get_settings
from app.db.pool import close_pool, init_pool
from app.services.gemini import embed_text

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
SUPPORTED_ADVISORY_EXTS = {".pdf", ".md"}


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


def _strip_control_chars(text: str) -> str:
    """Drop NUL and other non-whitespace control characters rejected by Postgres UTF-8."""
    return "".join(ch for ch in text if ch in ("\n", "\r", "\t") or ord(ch) >= 32)


def _clean_markdown(text: str) -> str:
    """Normalize Markdown (including Google Docs single-line escaped exports) while keeping headings & structure."""
    def _clean_tex(match: re.Match[str]) -> str:
        inner = match.group(1)
        inner = inner.replace(r"\\times", "×").replace(r"\times", "×")
        inner = re.sub(r"\\\\text\{([^}]*)\}", r"\1", inner)
        inner = re.sub(r"\\text\{([^}]*)\}", r"\1", inner)
        inner = re.sub(r"\\\\frac\{([^}]*)\}\{([^}]*)\}", r"(\1) / (\2)", inner)
        inner = re.sub(r"\\frac\{([^}]*)\}\{([^}]*)\}", r"(\1) / (\2)", inner)
        inner = inner.replace(r"\\%", "%").replace(r"\%", "%").replace(r"\=", "=")
        return f" {inner.strip()} "

    text = re.sub(r"(?:\\\$){2}(.*?)(?:\\\$){2}", _clean_tex, text, flags=re.DOTALL)
    text = re.sub(r"\$\$(.*?)\$\$", _clean_tex, text, flags=re.DOTALL)
    text = re.sub(r"\\([#*_\-+.\(\)\[\]{}<>=!`~=$%])", r"\1", text)
    # Restore structural newlines for Google Docs single-line exports BEFORE stripping emphasis.
    text = re.sub(r"\s+---+\s+", "\n\n", text)
    text = re.sub(r"(?<!^)(?<!\n)\s+(#{1,6}\s+)", r"\n\n\1", text)
    text = re.sub(r"(?<!^)(?<!\n)\s+-\s+(?=\*\*)", "\n- ", text)
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"\*([^*\n]+)\*", r"\1", text)
    return _strip_control_chars(text)


_KNOWN_CROP_TAGS: tuple[str, ...] = (
    "paddy", "rice", "cotton", "chilli", "maize", "groundnut", "red gram", "redgram",
    "bengal gram", "chickpea", "jowar", "sorghum", "ragi", "bajra", "sugarcane",
    "tomato", "onion", "banana", "mango", "grapes", "coffee", "arecanut", "coconut",
    "sunflower", "soybean", "turmeric",
)
_KNOWN_DISTRICT_TAGS: tuple[str, ...] = (
    "raichur", "ballari", "bellary", "kalaburagi", "gulbarga", "yadgir", "koppal",
    "bidar", "dharwad", "haveri", "belagavi", "vijayapura", "gadag", "bagalkot",
    "mysuru", "mandya", "bengaluru", "shivamogga", "chitradurga", "davanagere",
    "tumakuru", "hassan", "kolar", "ramanagara", "kodagu", "chikkamagaluru",
    "dakshina kannada", "udupi", "uttara kannada",
)
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_PDF_NUM_HEADING_RE = re.compile(r"^(\d+(?:\.\d+)*\.?\s+[A-Z][^\n]{2,88})$")


def _extract_chunk_metadata(heading: str, body: str) -> tuple[list[str], list[str]]:
    sample = f"{heading}\n{body}".lower()
    crops: list[str] = []
    for c in _KNOWN_CROP_TAGS:
        if re.search(rf"\b{re.escape(c)}\b", sample):
            norm = "redgram" if c == "red gram" else ("paddy" if c == "rice" else ("bengalgram" if c in {"bengal gram", "chickpea"} else c))
            if norm not in crops:
                crops.append(norm)
    districts: list[str] = []
    for d in _KNOWN_DISTRICT_TAGS:
        if re.search(rf"\b{re.escape(d)}\b", sample):
            norm = "Ballari" if d == "bellary" else ("Kalaburagi" if d == "gulbarga" else d.title())
            if norm not in districts:
                districts.append(norm)
    return crops[:5], districts[:5]


def _split_heading_and_inline_body(heading_text: str) -> tuple[str, str]:
    """For single-line Google Docs exports where body prose immediately follows a heading, split cleanly."""
    clean = " ".join(heading_text.split()).strip()
    if len(clean) <= 105:
        return clean, ""
    # Prefer cutting before a clear paragraph opener (colon/period/dash) near the front.
    m = re.search(r"([.!?]|\s-\s)\s+(?=[A-Z0-9])", clean[:140])
    if m and m.start() >= 15:
        return clean[: m.start()].strip(), clean[m.end() :].strip()
    ws = clean.rfind(" ", 20, 95)
    if ws > 0:
        return clean[:ws].strip(), clean[ws + 1 :].strip()
    return clean[:95].strip(), clean[95:].strip()


def _format_chunk_with_meta(heading: str, body: str) -> str:
    crops, districts = _extract_chunk_metadata(heading, body)
    meta_parts = [f"Section: {heading}"] if heading else []
    if crops:
        meta_parts.append(f"Crops: {', '.join(crops)}")
    if districts:
        meta_parts.append(f"Districts: {', '.join(districts)}")
    if not meta_parts:
        return body.strip()
    return f"[{' | '.join(meta_parts)}]\n{body.strip()}"


def _split_section_units(lines: list[str], max_chars: int, overlap: int) -> list[str]:
    """Group paragraph/bullet/table lines into chunks without splitting mid-line or mid-table-row."""
    units: list[str] = []
    for raw in lines:
        line = " ".join(raw.split()).strip()
        if not line:
            continue
        if len(line) <= max_chars:
            units.append(line)
        else:
            # Split very long single lines on sentence/whitespace boundaries
            units.extend(_chunk_text(line, chunk_size=max_chars, overlap=overlap))

    if not units:
        return []

    out: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for unit in units:
        add_len = len(unit) + (1 if buf else 0)
        if buf and buf_len + add_len > max_chars:
            out.append("\n".join(buf))
            # Carry a short tail line for continuity if it fits within overlap budget.
            tail = buf[-1]
            if len(tail) <= max(overlap, 180) and len(tail) + len(unit) + 1 <= max_chars:
                buf = [tail, unit]
                buf_len = len(tail) + 1 + len(unit)
            else:
                buf = [unit]
                buf_len = len(unit)
        else:
            buf.append(unit)
            buf_len += add_len
    if buf:
        out.append("\n".join(buf))
    return out


def _chunk_by_headings(
    text: str,
    doc_title: str,
    *,
    max_chars: int = 950,
    overlap: int = 120,
) -> list[tuple[str, str]]:
    """Split Markdown or structured PDF text into heading-aware (title, content) chunks with metadata."""
    cleaned = _strip_control_chars(text)
    if not cleaned.strip():
        return []

    sections: list[tuple[str, list[str]]] = []
    heading_stack: list[tuple[int, str]] = []
    current_lines: list[str] = []
    current_heading = doc_title

    def _flush() -> None:
        if any(line.strip() for line in current_lines):
            sections.append((current_heading, list(current_lines)))
            current_lines.clear()

    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        md_m = _MD_HEADING_RE.match(line)
        if md_m:
            _flush()
            level = len(md_m.group(1))
            h_text, inline_body = _split_heading_and_inline_body(md_m.group(2))
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            if h_text:
                heading_stack.append((level, h_text))
            current_heading = " > ".join(h for _, h in heading_stack) or doc_title
            if inline_body:
                current_lines.append(inline_body)
            continue

        # Detect numbered or ALL-CAPS PDF section headers when line is concise
        if _PDF_NUM_HEADING_RE.match(line) or (
            4 <= len(line) <= 72
            and sum(1 for c in line if c.isalpha()) >= 4
            and line.upper() == line
        ):
            _flush()
            while heading_stack and heading_stack[-1][0] >= 2:
                heading_stack.pop()
            heading_stack.append((2, " ".join(line.split())))
            current_heading = " > ".join(h for _, h in heading_stack) or doc_title
            continue

        current_lines.append(line)

    _flush()

    chunks: list[tuple[str, str]] = []
    for sec_heading, lines in sections:
        parts = _split_section_units(lines, max_chars=max_chars, overlap=overlap)
        total_parts = len(parts)
        short_title = sec_heading[:180]
        for idx, part in enumerate(parts, start=1):
            title = short_title if total_parts == 1 else f"{short_title[:165]} ({idx}/{total_parts})"
            chunks.append((title, _format_chunk_with_meta(sec_heading, part)))

    if not chunks:
        return [
            (f"{doc_title} (chunk {idx})", _format_chunk_with_meta(doc_title, c))
            for idx, c in enumerate(_chunk_text(cleaned, chunk_size=max_chars, overlap=overlap), start=1)
        ]
    return chunks


def _extract_doc_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        raw = "\n".join(page.extract_text() or "" for page in reader.pages)
        return _strip_control_chars(raw)
    if suffix == ".md":
        raw = path.read_text(encoding="utf-8")
        return _clean_markdown(raw)
    raise ValueError(f"Unsupported advisory file type: {path.name}")


def _chunk_text(text: str, chunk_size: int = 900, overlap: int = 150) -> list[str]:
    clean = " ".join(_strip_control_chars(text).split())
    if not clean:
        return []
    chunks = []
    start = 0
    total = len(clean)
    while start < total:
        end = min(total, start + chunk_size)
        if end < total:
            # Prefer ending on a whitespace boundary without shrinking too aggressively.
            ws = clean.rfind(" ", start + max(1, chunk_size - 120), end)
            if ws > start:
                end = ws
        chunk = clean[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= total:
            break
        next_start = max(start + 1, end - overlap)
        ws_next = clean.find(" ", next_start, end)
        start = ws_next + 1 if ws_next != -1 and ws_next + 1 < end else next_start
    return chunks


def _discover_advisories(advisories_dir: Path, doc_filters: Iterable[str] | None = None) -> list[Path]:
    if not advisories_dir.exists():
        return []
    docs = sorted(
        p
        for p in advisories_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() in SUPPORTED_ADVISORY_EXTS
        and p.name.lower() != "readme.md"
    )
    if not doc_filters:
        return docs

    selected: list[Path] = []
    seen: set[Path] = set()
    for raw in doc_filters:
        needle = raw.strip().lower()
        if not needle:
            continue
        matches = [p for p in docs if p.name.lower() == needle or p.stem.lower() == needle]
        if not matches:
            matches = [p for p in docs if needle in p.name.lower()]
        if not matches:
            available = ", ".join(p.name for p in docs) or "(none)"
            raise SystemExit(f"No advisory document matched {raw!r}. Available: {available}")
        for m in matches:
            if m not in seen:
                seen.add(m)
                selected.append(m)
    return selected


def _is_retryable_embed_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return (
        code in {429, 500, 502, 503, 504}
        or "429" in msg
        or "resource_exhausted" in msg
        or "rate limit" in msg
        or "timeout" in msg
        or "temporarily unavailable" in msg
    )


async def _embed_with_retry(text: str, *, max_attempts: int = 5) -> list[float]:
    delay = 2.0
    for attempt in range(1, max_attempts + 1):
        try:
            return await embed_text(text)
        except Exception as exc:
            if attempt >= max_attempts or not _is_retryable_embed_error(exc):
                raise
            logger.warning(
                "Embedding attempt %d/%d failed (%s); retrying in %.1fs.",
                attempt,
                max_attempts,
                exc,
                delay,
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)
    raise RuntimeError("Unreachable retry loop exit.")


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


async def seed_advisories(
    pool,
    *,
    doc_filters: list[str] | None = None,
    truncate: bool = False,
) -> int:
    settings = get_settings()
    advisories_dir = DATA_DIR / "advisories"
    docs = _discover_advisories(advisories_dir, doc_filters)
    if not docs:
        logger.info("No advisory PDF/MD documents found in %s; skipping doc_chunks seed.", advisories_dir)
        return 0
    if not settings.GEMINI_API_KEY or not settings.GEMINI_EMBED_MODEL:
        logger.warning("GEMINI_API_KEY or GEMINI_EMBED_MODEL missing; skipping doc_chunks embeddings.")
        return 0

    inserted = 0
    async with pool.acquire() as conn:
        has_verified = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'doc_chunks'
                  AND column_name = 'verified'
            )
            """
        )
        if not has_verified:
            logger.warning(
                "doc_chunks.verified column not found; inserting without verified flag. "
                "If you later run schema.sql, set verified = true for file:// rows."
            )

        if truncate:
            await conn.execute("TRUNCATE TABLE doc_chunks RESTART IDENTITY")
            logger.info("Truncated doc_chunks.")

        for doc in docs:
            text = _extract_doc_text(doc)
            chunks = _chunk_by_headings(text, doc.stem)
            source_url = f"file://{doc.name}"
            if not chunks:
                logger.warning("No text extracted from %s; skipping.", doc.name)
                continue

            logger.info("Embedding %d chunks from %s ...", len(chunks), doc.name)
            rows: list[tuple[str, str, str, str]] = []
            for idx, (chunk_title, chunk_body) in enumerate(chunks, start=1):
                vec = await _embed_with_retry(chunk_body)
                vec_literal = "[" + ",".join(f"{x:.8f}" for x in vec) + "]"
                rows.append((chunk_title[:200], source_url, chunk_body, vec_literal))
                if idx % 20 == 0 or idx == len(chunks):
                    logger.info("  %s: embedded %d/%d", doc.name, idx, len(chunks))

            async with conn.transaction():
                if not truncate:
                    await conn.execute("DELETE FROM doc_chunks WHERE source_url = $1", source_url)
                if has_verified:
                    await conn.executemany(
                        """
                        INSERT INTO doc_chunks (title, source_url, content, embedding, verified)
                        VALUES ($1, $2, $3, $4::vector, true)
                        """,
                        rows,
                    )
                else:
                    await conn.executemany(
                        """
                        INSERT INTO doc_chunks (title, source_url, content, embedding)
                        VALUES ($1, $2, $3, $4::vector)
                        """,
                        rows,
                    )
            inserted += len(rows)
            logger.info("Stored %d doc_chunks for %s.", len(rows), doc.name)

    logger.info("Seeded %d doc_chunks from %d advisory document(s).", inserted, len(docs))
    return inserted


def _dry_run_advisories(doc_filters: list[str] | None = None) -> None:
    advisories_dir = DATA_DIR / "advisories"
    docs = _discover_advisories(advisories_dir, doc_filters)
    if not docs:
        logger.info("No advisory PDF/MD documents found in %s.", advisories_dir)
        return
    total_chunks = 0
    for doc in docs:
        text = _extract_doc_text(doc)
        chunks = _chunk_by_headings(text, doc.stem)
        total_chunks += len(chunks)
        sample_head = f"{chunks[0][0]} :: {chunks[0][1][:140]}" if chunks else ""
        sample_tail = f"{chunks[-1][0]} :: {chunks[-1][1][:140]}" if chunks else ""
        logger.info(
            "%s: %d clean chars, %d chunks\n  first: %r\n  last:  %r",
            doc.name,
            len(" ".join(text.split())),
            len(chunks),
            sample_head,
            sample_tail,
        )
    logger.info("Dry run complete: %d total chunks across %d document(s).", total_chunks, len(docs))


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed AgreFarm Supabase Postgres tables.")
    parser.add_argument(
        "--doc",
        action="append",
        dest="docs",
        default=None,
        help="Seed only matching advisory document(s) by filename, stem, or substring (repeatable). Skips dose_table/crop_rules.",
    )
    parser.add_argument(
        "--advisories-only",
        action="store_true",
        help="Seed advisory documents into doc_chunks without touching dose_table or crop_rules.",
    )
    parser.add_argument(
        "--truncate",
        action="store_true",
        help="Truncate doc_chunks before inserting (cannot be combined with --doc).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Extract and chunk advisory documents without calling Gemini or Postgres.",
    )
    args = parser.parse_args(argv)
    if args.truncate and args.docs:
        parser.error("--truncate cannot be combined with --doc (use per-document replacement instead).")
    return args


async def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    if args.dry_run:
        _dry_run_advisories(args.docs)
        return

    pool = await init_pool()
    if pool is None:
        raise SystemExit("DATABASE_URL is required to run seed.py")
    try:
        if args.docs or args.advisories_only:
            await seed_advisories(pool, doc_filters=args.docs, truncate=args.truncate)
        else:
            await seed_doses(pool)
            await seed_crop_rules(pool)
            await seed_advisories(pool, truncate=args.truncate)
    finally:
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
