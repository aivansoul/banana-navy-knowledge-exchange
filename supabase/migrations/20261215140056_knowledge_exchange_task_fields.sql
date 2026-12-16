alter table public.knowledge_exchange_ideas
  add column if not exists item_type text not null default 'task',
  add column if not exists assignee text not null default 'Moi',
  add column if not exists priority text not null default 'normal',
  add column if not exists due_at timestamptz,
  add column if not exists scheduled_at timestamptz,
  add column if not exists duration_minutes integer,
  add column if not exists calendar_requested boolean not null default false,
  add column if not exists calendar_name text not null default 'Banana Navy',
  add column if not exists calendar_event_id text,
  add column if not exists calendar_status text not null default 'not_requested',
  add column if not exists calendar_error text not null default '',
  add column if not exists delegated_at timestamptz,
  add column if not exists completed_at timestamptz,
  add column if not exists destination text not null default '',
  add column if not exists operation text not null default 'propose',
  add column if not exists resource text not null default '',
  add column if not exists target text not null default '',
  add column if not exists action_status text not null default '',
  add column if not exists action_error text not null default '',
  add column if not exists processed_at timestamptz;

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conname = 'knowledge_exchange_ideas_item_type_check'
      and conrelid = 'public.knowledge_exchange_ideas'::regclass
  ) then
    alter table public.knowledge_exchange_ideas
      add constraint knowledge_exchange_ideas_item_type_check
      check (item_type in ('task', 'project', 'idea', 'event', 'decision'));
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'knowledge_exchange_ideas_priority_check'
      and conrelid = 'public.knowledge_exchange_ideas'::regclass
  ) then
    alter table public.knowledge_exchange_ideas
      add constraint knowledge_exchange_ideas_priority_check
      check (priority in ('low', 'normal', 'high'));
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'knowledge_exchange_ideas_calendar_status_check'
      and conrelid = 'public.knowledge_exchange_ideas'::regclass
  ) then
    alter table public.knowledge_exchange_ideas
      add constraint knowledge_exchange_ideas_calendar_status_check
      check (calendar_status in ('not_requested', 'pending', 'created', 'error', 'skipped'));
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'knowledge_exchange_ideas_duration_check'
      and conrelid = 'public.knowledge_exchange_ideas'::regclass
  ) then
    alter table public.knowledge_exchange_ideas
      add constraint knowledge_exchange_ideas_duration_check
      check (duration_minutes is null or duration_minutes between 5 and 1440);
  end if;
end $$;

create index if not exists knowledge_exchange_ideas_sync_idx
  on public.knowledge_exchange_ideas (workspace_id, status, obsidian_path, updated_at desc);
