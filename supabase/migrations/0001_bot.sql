-- Puente entre el bot (Mac mini) y la app del iPhone a través de Supabase.
--
--   bot_snapshots: copia de lo que la app muestra (estado, capital, gráfico...). Solo la escribe
--                  el bot; cada usuario solo puede leer las suyas.
--   bot_commands:  bandeja de órdenes de la app (pausar, reanudar, ajustes...). La app solo puede
--                  añadir órdenes pendientes y leer las suyas; el bot las valida con las mismas
--                  reglas que la API local y anota el resultado.
--
-- Nada aquí permite pasar a dinero real, ver claves del exchange ni mover fondos: esas cosas no
-- existen en Supabase. Ejecútalo una vez en Supabase → SQL Editor.

create table if not exists public.bot_snapshots (
  owner       uuid        not null references auth.users (id) on delete cascade,
  kind        text        not null check (kind ~ '^[a-z0-9_]{1,40}$'),
  data        jsonb       not null,
  updated_at  timestamptz not null default now(),
  primary key (owner, kind)
);

alter table public.bot_snapshots enable row level security;

drop policy if exists "bot_snapshots: el dueño lee" on public.bot_snapshots;
create policy "bot_snapshots: el dueño lee" on public.bot_snapshots
  for select to authenticated using (owner = (select auth.uid()));

create table if not exists public.bot_commands (
  id           bigint generated always as identity primary key,
  owner        uuid        not null default auth.uid() references auth.users (id) on delete cascade,
  action       text        not null check (action in ('pause', 'resume', 'reset_halt', 'settings')),
  payload      jsonb       not null default '{}'::jsonb check (pg_column_size(payload) < 2000),
  status       text        not null default 'pending'
                           check (status in ('pending', 'done', 'error', 'expired')),
  result       jsonb,
  created_at   timestamptz not null default now(),
  processed_at timestamptz
);

create index if not exists bot_commands_pending on public.bot_commands (owner, status, id);

alter table public.bot_commands enable row level security;

drop policy if exists "bot_commands: el dueño lee" on public.bot_commands;
create policy "bot_commands: el dueño lee" on public.bot_commands
  for select to authenticated using (owner = (select auth.uid()));

drop policy if exists "bot_commands: el dueño crea órdenes" on public.bot_commands;
create policy "bot_commands: el dueño crea órdenes" on public.bot_commands
  for insert to authenticated with check (owner = (select auth.uid()));
-- Sin políticas de update/delete: la app no puede cambiar ni borrar órdenes.

-- Una orden nueva siempre entra pendiente, sin resultado y con la hora del servidor.
create or replace function public.bot_commands_sanitize() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.status := 'pending';
  new.result := null;
  new.processed_at := null;
  new.created_at := now();
  return new;
end $$;

drop trigger if exists bot_commands_sanitize on public.bot_commands;
create trigger bot_commands_sanitize before insert on public.bot_commands
  for each row execute function public.bot_commands_sanitize();

-- Los visitantes sin sesión no ven nada.
revoke all on public.bot_snapshots, public.bot_commands from anon;
revoke insert, update, delete, truncate on public.bot_snapshots from authenticated;
revoke update, delete, truncate on public.bot_commands from authenticated;
grant select on public.bot_snapshots to authenticated;
grant select, insert on public.bot_commands to authenticated;
