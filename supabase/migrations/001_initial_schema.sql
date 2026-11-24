-- Supabase Postgres migration for ph-meeting-action-assistant
-- Run with Supabase CLI (`supabase db push`) or psql against your Supabase Postgres database.

create extension if not exists "pgcrypto";

create table if not exists public.meetings (
  id uuid primary key default gen_random_uuid(),
  title text not null,
  audio_filename text not null,
  storage_path text not null,
  audio_sha256 text not null,
  duration_sec double precision,
  original_offset_sec double precision not null default 0,
  status text not null check (status in ('queued', 'transcribing', 'extracting', 'ready', 'failed')) default 'queued',
  detected_language text,
  error_message text,
  attempt_count integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.transcript_segments (
  id text primary key,
  meeting_id uuid not null references public.meetings(id) on delete cascade,
  seq_index integer not null,
  speaker text not null default 'Speaker (unidentified)',
  start_sec double precision not null,
  end_sec double precision not null,
  text text not null,
  unique (meeting_id, seq_index)
);

create table if not exists public.summary_bullets (
  id uuid primary key default gen_random_uuid(),
  meeting_id uuid not null references public.meetings(id) on delete cascade,
  seq_index integer not null,
  text text not null,
  supporting_segment_ids jsonb not null default '[]'::jsonb,
  start_sec double precision not null,
  end_sec double precision not null,
  unique (meeting_id, seq_index)
);

create table if not exists public.decisions (
  id uuid primary key default gen_random_uuid(),
  meeting_id uuid not null references public.meetings(id) on delete cascade,
  seq_index integer not null,
  statement text not null,
  quote text not null,
  supporting_segment_ids jsonb not null default '[]'::jsonb,
  start_sec double precision not null,
  end_sec double precision not null,
  unique (meeting_id, seq_index)
);

create table if not exists public.action_items (
  id uuid primary key default gen_random_uuid(),
  meeting_id uuid not null references public.meetings(id) on delete cascade,
  seq_index integer not null,
  task text not null,
  assignee text,
  deadline text,
  quote text not null,
  supporting_segment_ids jsonb not null default '[]'::jsonb,
  start_sec double precision not null,
  end_sec double precision not null,
  review_status text not null check (review_status in ('unreviewed', 'confirmed', 'dismissed')) default 'unreviewed',
  updated_at timestamptz not null default now(),
  unique (meeting_id, seq_index)
);

create index if not exists idx_segments_meeting on public.transcript_segments(meeting_id, seq_index);
create index if not exists idx_decisions_meeting on public.decisions(meeting_id, seq_index);
create index if not exists idx_actions_meeting on public.action_items(meeting_id, seq_index);
