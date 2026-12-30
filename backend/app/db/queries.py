"""SQL queries for farm_profile, doses, crop_rules, doc_chunks, api_cache, requests, trace_log."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from app.db.pool import get_pool

logger = logging.getLogger(__name__)
_doc_chunks_verified_cache: dict[int, bool] = {}
_doc_chunks_tsv_cache: dict[int, bool] = {}


async def _doc_chunks_has_tsv(conn: Any, pool: Any) -> bool:
    """Check once per pool whether doc_chunks has the generated `content_tsv` column."""
    pool_id = id(pool)
    if pool_id in _doc_chunks_tsv_cache:
        return _doc_chunks_tsv_cache[pool_id]
    try:
        exists = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'doc_chunks'
                  AND column_name = 'content_tsv'
            )
            """
        )
        has_col = bool(exists)
    except Exception:
        has_col = False
    _doc_chunks_tsv_cache[pool_id] = has_col
    return has_col


async def _doc_chunks_has_verified(conn: Any, pool: Any) -> bool:
    """Check once per pool whether doc_chunks has the `verified` boolean column."""
    pool_id = id(pool)
    if pool_id in _doc_chunks_verified_cache:
        return _doc_chunks_verified_cache[pool_id]
    try:
        exists = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'doc_chunks'
                  AND column_name = 'verified'
            )
            """
        )
        has_col = bool(exists)
    except Exception:
        has_col = False
    _doc_chunks_verified_cache[pool_id] = has_col
    return has_col


def _parse_date(val: Any) -> Optional[date]:
    if val is None or val == "":
        return None
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val))


def _row_to_dict(row: Any) -> dict[str, Any]:
    out = dict(row)
    for k, v in out.items():
        if isinstance(v, (date, datetime)):
            out[k] = v.isoformat()
        elif isinstance(v, uuid.UUID):
            out[k] = str(v)
        elif hasattr(v, "__float__") and type(v).__name__ == "Decimal":
            out[k] = float(v)
    return out


# ---------------- Farm profile ----------------

async def get_farm_profile(session_id: str) -> Optional[dict[str, Any]]:
    pool = get_pool()
    if pool is None:
        return None
    uid = uuid.UUID(session_id)
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM farm_profile WHERE session_id = $1", uid)
        return _row_to_dict(row) if row else None


async def upsert_farm_profile(session_id: str, data: dict[str, Any]) -> dict[str, Any]:
    pool = get_pool()
    if pool is None:
        return {"session_id": session_id, **data}
    uid = uuid.UUID(session_id)
    sowing_date = _parse_date(data.get("sowing_date"))
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO farm_profile (
                session_id, village, district, lat, lon, crop, sowing_date, acres, soil, water, updated_at
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10, now())
            ON CONFLICT (session_id) DO UPDATE SET
                village = COALESCE(EXCLUDED.village, farm_profile.village),
                district = COALESCE(EXCLUDED.district, farm_profile.district),
                lat = COALESCE(EXCLUDED.lat, farm_profile.lat),
                lon = COALESCE(EXCLUDED.lon, farm_profile.lon),
                crop = COALESCE(EXCLUDED.crop, farm_profile.crop),
                sowing_date = COALESCE(EXCLUDED.sowing_date, farm_profile.sowing_date),
                acres = COALESCE(EXCLUDED.acres, farm_profile.acres),
                soil = COALESCE(EXCLUDED.soil, farm_profile.soil),
                water = COALESCE(EXCLUDED.water, farm_profile.water),
                updated_at = now()
            RETURNING *
            """,
            uid,
            data.get("village"),
            data.get("district"),
            data.get("lat"),
            data.get("lon"),
            data.get("crop"),
            sowing_date,
            data.get("acres"),
            data.get("soil"),
            data.get("water"),
        )
        return _row_to_dict(row)


# ---------------- Fertilizer doses ----------------

async def find_doses(
    crop: str,
    stage: str,
    *,
    season: Optional[str] = None,
    soil: Optional[str] = None,
) -> list[dict[str, Any]]:
    pool = get_pool()
    if pool is None:
        return []
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, crop, stage, season, soil,
                   n_kg_acre, p2o5_kg_acre, k2o_kg_acre,
                   source_url, source_page, reviewed
            FROM dose_table
            WHERE lower(crop) = lower($1)
              AND lower(stage) = lower($2)
              AND ($3::text IS NULL OR season IS NULL OR lower(season) = lower($3))
              AND ($4::text IS NULL OR soil IS NULL OR lower(soil) = lower($4))
            ORDER BY reviewed DESC, (soil IS NOT NULL)::int DESC, (season IS NOT NULL)::int DESC
            LIMIT 5
            """,
            crop.strip(),
            stage.strip(),
            season.strip() if season else None,
            soil.strip() if soil else None,
        )
        return [_row_to_dict(r) for r in rows]


# ---------------- Crop rules & advisory documents ----------------

async def find_crop_rules(
    *,
    district: Optional[str] = None,
    season: Optional[str] = None,
    soil: Optional[str] = None,
    limit: int = 15,
) -> list[dict[str, Any]]:
    pool = get_pool()
    if pool is None:
        return []
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, crop, district, season, soil, water_need, notes, source_url
            FROM crop_rules
            WHERE ($1::text IS NULL OR district IS NULL OR lower(district) = lower($1))
              AND ($2::text IS NULL OR season IS NULL OR lower(season) = lower($2))
              AND ($3::text IS NULL OR soil IS NULL OR lower(soil) = lower($3))
            ORDER BY (district IS NOT NULL)::int DESC, (soil IS NOT NULL)::int DESC
            LIMIT $4
            """,
            district.strip() if district else None,
            season.strip() if season else None,
            soil.strip() if soil else None,
            limit,
        )
        return [_row_to_dict(r) for r in rows]


async def search_doc_chunks(
    embedding: list[float],
    *,
    limit: int = 4,
    min_similarity: float = 0.35,
    verified_only: bool = False,
    query_text: Optional[str] = None,
) -> list[dict[str, Any]]:
    pool = get_pool()
    if pool is None or not embedding:
        return []
    vec_literal = "[" + ",".join(f"{x:.8f}" for x in embedding) + "]"
    clean_query = (query_text or "").strip()
    async with pool.acquire() as conn:
        has_verified = await _doc_chunks_has_verified(conn, pool)
        has_tsv = bool(clean_query) and await _doc_chunks_has_tsv(conn, pool)
        where_verified = "AND verified = true" if (has_verified and verified_only) else ""
        verified_col = "verified," if has_verified else ""

        if has_tsv:
            rows = await conn.fetch(
                f"""
                WITH vec_candidates AS (
                    SELECT id, title, source_url, content, {verified_col}
                           1 - (embedding <=> $1::vector) AS similarity,
                           COALESCE(ts_rank_cd(content_tsv, plainto_tsquery('english', $3)), 0.0) AS fts_rank
                    FROM doc_chunks
                    WHERE embedding IS NOT NULL {where_verified}
                    ORDER BY embedding <=> $1::vector
                    LIMIT $4
                ),
                fts_candidates AS (
                    SELECT id, title, source_url, content, {verified_col}
                           1 - (embedding <=> $1::vector) AS similarity,
                           COALESCE(ts_rank_cd(content_tsv, plainto_tsquery('english', $3)), 0.0) AS fts_rank
                    FROM doc_chunks
                    WHERE embedding IS NOT NULL {where_verified}
                      AND content_tsv @@ plainto_tsquery('english', $3)
                    ORDER BY fts_rank DESC
                    LIMIT $4
                ),
                combined AS (
                    SELECT * FROM vec_candidates
                    UNION
                    SELECT * FROM fts_candidates
                )
                SELECT id, title, source_url, content, {verified_col}
                       similarity,
                       fts_rank,
                       (0.75 * similarity + 0.25 * LEAST(1.0, fts_rank)) AS hybrid_score
                FROM combined
                WHERE similarity >= $5 OR fts_rank > 0.05
                ORDER BY hybrid_score DESC
                LIMIT $2
                """,
                vec_literal,
                limit,
                clean_query,
                max(limit * 4, 16),
                min_similarity,
            )
            return [_row_to_dict(r) for r in rows]

        rows = await conn.fetch(
            f"""
            SELECT id, title, source_url, content, {verified_col}
                   1 - (embedding <=> $1::vector) AS similarity
            FROM doc_chunks
            WHERE embedding IS NOT NULL {where_verified}
            ORDER BY embedding <=> $1::vector
            LIMIT $2
            """,
            vec_literal,
            limit,
        )
        results = [_row_to_dict(r) for r in rows]
        return [r for r in results if float(r.get("similarity", 0)) >= min_similarity]


async def insert_doc_chunk(
    title: str,
    source_url: str,
    content: str,
    embedding: list[float],
    *,
    verified: bool = False,
    dedupe_similarity: float = 0.92,
) -> Optional[int]:
    """Persist a grounded chunk into doc_chunks with duplicate prevention.

    If the `verified` column has not been migrated yet and `verified=False`,
    ingestion is skipped so unreviewed web answers never pollute crop advisory RAG.
    """
    pool = get_pool()
    clean_content = (content or "").strip()
    clean_url = (source_url or "").strip()
    if pool is None or not embedding or not clean_content or not clean_url:
        return None
    vec_literal = "[" + ",".join(f"{x:.8f}" for x in embedding) + "]"
    async with pool.acquire() as conn:
        has_verified = await _doc_chunks_has_verified(conn, pool)
        if not verified and not has_verified:
            logger.info("Skipping unverified doc_chunk ingestion; run schema.sql to add doc_chunks.verified.")
            return None

        dup_id = await conn.fetchval(
            """
            SELECT id
            FROM doc_chunks
            WHERE source_url = $1
              AND embedding IS NOT NULL
              AND (1 - (embedding <=> $2::vector)) >= $3
            LIMIT 1
            """,
            clean_url,
            vec_literal,
            dedupe_similarity,
        )
        if dup_id is not None:
            return int(dup_id)

        if has_verified:
            new_id = await conn.fetchval(
                """
                INSERT INTO doc_chunks (title, source_url, content, embedding, verified)
                VALUES ($1, $2, $3, $4::vector, $5)
                RETURNING id
                """,
                (title or "").strip()[:200],
                clean_url,
                clean_content[:2000],
                vec_literal,
                bool(verified),
            )
        else:
            new_id = await conn.fetchval(
                """
                INSERT INTO doc_chunks (title, source_url, content, embedding)
                VALUES ($1, $2, $3, $4::vector)
                RETURNING id
                """,
                (title or "").strip()[:200],
                clean_url,
                clean_content[:2000],
                vec_literal,
            )
        return int(new_id) if new_id is not None else None


# ---------------- API cache ----------------

async def get_cache(key: str) -> Optional[dict[str, Any]]:
    pool = get_pool()
    if pool is None:
        return None
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT value FROM api_cache WHERE key = $1 AND expires_at > now()",
            key,
        )
        if not row:
            return None
        val = row["value"]
        return json.loads(val) if isinstance(val, str) else val


async def set_cache(key: str, value: dict[str, Any], ttl_seconds: int = 3600) -> None:
    pool = get_pool()
    if pool is None:
        return
    expires = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
    payload = json.dumps(value)
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO api_cache (key, value, expires_at)
            VALUES ($1, $2::jsonb, $3)
            ON CONFLICT (key) DO UPDATE SET
                value = EXCLUDED.value,
                expires_at = EXCLUDED.expires_at
            """,
            key,
            payload,
            expires,
        )


# ---------------- Requests & Trace Log ----------------

async def create_request(
    session_id: Optional[str],
    transcript: str,
    answer: str,
    agents: list[str],
    request_id: Optional[str] = None,
) -> str:
    rid = uuid.UUID(request_id) if request_id else uuid.uuid4()
    pool = get_pool()
    if pool is None:
        return str(rid)
    sid = uuid.UUID(session_id) if session_id else None
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO requests (id, session_id, transcript, answer, agents)
            VALUES ($1, $2, $3, $4, $5)
            """,
            rid,
            sid,
            transcript,
            answer,
            agents,
        )
    return str(rid)


async def get_recent_conversation(session_id: str, *, limit: int = 5) -> list[dict[str, Any]]:
    """Return up to `limit` (max 5) recent conversation turns in chronological order."""
    pool = get_pool()
    capped = max(0, min(int(limit), 5))
    if pool is None or capped == 0:
        return []
    sid = uuid.UUID(session_id)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT transcript, answer, agents, created_at
            FROM requests
            WHERE session_id = $1
              AND COALESCE(BTRIM(transcript), '') <> ''
              AND COALESCE(BTRIM(answer), '') <> ''
            ORDER BY created_at DESC
            LIMIT $2
            """,
            sid,
            capped,
        )
    pairs: list[dict[str, Any]] = []
    for r in reversed(rows):
        created = r["created_at"]
        created_iso = created.isoformat() if isinstance(created, (date, datetime)) else (str(created) if created else None)
        pairs.append(
            {
                "human": str(r["transcript"]).strip(),
                "ai": str(r["answer"]).strip(),
                "agents": list(r["agents"] or []),
                "created_at": created_iso,
            }
        )
    return pairs[-capped:]


async def insert_trace_logs(request_id: str, traces: list[dict[str, Any]]) -> None:
    pool = get_pool()
    if pool is None or not traces:
        return
    rid = uuid.UUID(request_id)
    async with pool.acquire() as conn:
        await conn.executemany(
            """
            INSERT INTO trace_log (request_id, step, model, latency_ms, error)
            VALUES ($1, $2, $3, $4, $5)
            """,
            [
                (
                    rid,
                    t.get("step"),
                    t.get("model"),
                    int(t.get("latency_ms", 0)),
                    t.get("error"),
                )
                for t in traces
            ],
        )


def _extract_sources_from_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    for step in steps:
        if step.get("step") != "web_source":
            continue
        raw_model = str(step.get("model") or "").strip()
        if not raw_model:
            continue
        if "|" in raw_model:
            tag, url = raw_model.split("|", 1)
        else:
            tag, url = "web", raw_model
        url = url.strip()
        if not url or url in seen:
            continue
        seen.add(url)
        tag_l = tag.strip().lower()
        sources.append(
            {
                "url": url,
                "source_type": tag_l,
                "trusted": tag_l in {"trusted", "doc_cache"},
            }
        )
    return sources


async def get_trace(request_id: str) -> dict[str, Any]:
    pool = get_pool()
    if pool is None:
        return {"request_id": request_id, "steps": [], "sources": []}
    rid = uuid.UUID(request_id)
    async with pool.acquire() as conn:
        req_row = await conn.fetchrow("SELECT * FROM requests WHERE id = $1", rid)
        step_rows = await conn.fetch(
            "SELECT id, step, model, latency_ms, error, created_at FROM trace_log WHERE request_id = $1 ORDER BY id ASC",
            rid,
        )
        steps = [_row_to_dict(r) for r in step_rows]
        return {
            "request_id": request_id,
            "request": _row_to_dict(req_row) if req_row else None,
            "steps": steps,
            "sources": _extract_sources_from_steps(steps),
        }


async def prune_old_traces(days: int = 30) -> int:
    """Free-tier housekeeping: remove requests/traces older than N days."""
    pool = get_pool()
    if pool is None:
        return 0
    async with pool.acquire() as conn:
        res = await conn.execute(
            "DELETE FROM requests WHERE created_at < now() - make_interval(days => $1)",
            days,
        )
        return int(res.split()[-1])


async def prune_expired_cache() -> int:
    """Delete expired api_cache rows (free-tier housekeeping)."""
    pool = get_pool()
    if pool is None:
        return 0
    async with pool.acquire() as conn:
        res = await conn.execute("DELETE FROM api_cache WHERE expires_at < now()")
        return int(res.split()[-1])


async def get_conversation_history(session_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Return up to `limit` most recent answered turns for a session in chronological order."""
    pool = get_pool()
    capped = max(0, min(int(limit), 50))
    if pool is None or capped == 0:
        return []
    sid = uuid.UUID(session_id)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, transcript, answer, agents, created_at
            FROM requests
            WHERE session_id = $1
              AND COALESCE(BTRIM(transcript), '') <> ''
              AND COALESCE(BTRIM(answer), '') <> ''
            ORDER BY created_at DESC
            LIMIT $2
            """,
            sid,
            capped,
        )
    return [_row_to_dict(r) for r in reversed(rows)]
