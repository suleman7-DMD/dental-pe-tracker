-- Immutable, minimal office editions. Independent of legacy refresh/sync tables.
create table if not exists public.office_directory_editions (
    edition text primary key check (edition ~ '^[0-9a-f]{64}$'),
    as_of date not null,
    created_at timestamptz not null default now(),
    summary jsonb not null,
    payload text not null check (octet_length(payload) between 100 and 3800000)
);
create table if not exists public.office_directory_current (
    singleton boolean primary key default true check (singleton),
    edition text not null unique references public.office_directory_editions(edition),
    published_at timestamptz not null default now()
);
alter table public.office_directory_editions enable row level security;
alter table public.office_directory_current enable row level security;

revoke all on public.office_directory_editions, public.office_directory_current from public, anon, authenticated;
grant select on public.office_directory_editions, public.office_directory_current to anon, authenticated;
do $$
begin
    if not exists (select 1 from pg_policies where schemaname='public'
                   and tablename='office_directory_current' and policyname='read_pointer') then
        create policy read_pointer on public.office_directory_current for select
            to anon,authenticated using (singleton);
    end if;
    if not exists (select 1 from pg_policies where schemaname='public'
                   and tablename='office_directory_editions' and policyname='current_only') then
        create policy current_only on public.office_directory_editions for select
            to anon,authenticated using (edition = (select c.edition from public.office_directory_current c where c.singleton));
    end if;
end $$;
