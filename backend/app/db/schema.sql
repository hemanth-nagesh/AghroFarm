-- Run this once in the Supabase SQL editor.
-- Use the session pooler connection string (IPv4 compatible) in DATABASE_URL.
-- Also create a private Storage bucket named: tts-cache

create extension if not exists vector;

create table if not exists farm_profile (
  session_id uuid primary key,
  village text,
  district text,
  lat double precision,
  lon double precision,
  crop text,
  sowing_date date,
  acres numeric,
  soil text,
  water text,
  updated_at timestamptz default now()
);

create table if not exists dose_table (
  id bigint generated always as identity primary key,
  crop text not null,
  stage text not null,
  season text,
  soil text,
  n_kg_acre numeric,
  p2o5_kg_acre numeric,
  k2o_kg_acre numeric,
  source_url text not null,
  source_page int,
  reviewed boolean default false
);

create table if not exists crop_rules (
  id bigint generated always as identity primary key,
  crop text,
  district text,
  season text,
  soil text,
  water_need text,
  notes text,
  source_url text not null
);

create table if not exists doc_chunks (
  id bigint generated always as identity primary key,
  title text,
  source_url text,
  content text,
  embedding vector(768),
  verified boolean default false
);
alter table doc_chunks add column if not exists verified boolean default false;

create table if not exists api_cache (
  key text primary key,
  value jsonb,
  expires_at timestamptz
);

create table if not exists requests (
  id uuid primary key default gen_random_uuid(),
  session_id uuid,
  transcript text,
  answer text,
  agents text[],
  created_at timestamptz default now()
);

create table if not exists trace_log (
  id bigint generated always as identity primary key,
  request_id uuid references requests(id) on delete cascade,
  step text,
  model text,
  latency_ms int,
  error text,
  created_at timestamptz default now()
);

-- Enable RLS with no policies so only the backend (service role / direct DB user) can access tables.
alter table farm_profile enable row level security;
alter table dose_table enable row level security;
alter table crop_rules enable row level security;
alter table doc_chunks enable row level security;
alter table api_cache enable row level security;
alter table requests enable row level security;
alter table trace_log enable row level security;
