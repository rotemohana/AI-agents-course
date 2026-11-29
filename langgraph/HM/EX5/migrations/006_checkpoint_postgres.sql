-- Supabase migration version: 20261128191729. Frozen schema for langgraph-checkpoint-postgres==3.2.1.
-- Upstream: https://github.com/langchain-ai/langgraph/blob/checkpointpostgres%3D%3D3.2.1/libs/checkpoint-postgres/langgraph/checkpoint/postgres/base.py
-- Equivalent final state of upstream migrations 0..9. Indexes are built normally,
-- not CONCURRENTLY, because Supabase applies this migration in a transaction.
create schema inventory_checkpoints;
revoke all on schema inventory_checkpoints from public, anon, authenticated;
grant usage on schema inventory_checkpoints to service_role;

create table inventory_checkpoints.checkpoint_migrations (v integer primary key);
create table inventory_checkpoints.checkpoints (
  thread_id text not null,
  checkpoint_ns text not null default '',
  checkpoint_id text not null,
  parent_checkpoint_id text,
  type text,
  checkpoint jsonb not null,
  metadata jsonb not null default '{}',
  primary key (thread_id, checkpoint_ns, checkpoint_id)
);
create table inventory_checkpoints.checkpoint_blobs (
  thread_id text not null,
  checkpoint_ns text not null default '',
  channel text not null,
  version text not null,
  type text not null,
  blob bytea,
  primary key (thread_id, checkpoint_ns, channel, version)
);
create table inventory_checkpoints.checkpoint_writes (
  thread_id text not null,
  checkpoint_ns text not null default '',
  checkpoint_id text not null,
  task_id text not null,
  idx integer not null,
  channel text not null,
  type text,
  blob bytea not null,
  task_path text not null default '',
  primary key (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
create index checkpoints_thread_id_idx on inventory_checkpoints.checkpoints(thread_id);
create index checkpoint_blobs_thread_id_idx on inventory_checkpoints.checkpoint_blobs(thread_id);
create index checkpoint_writes_thread_id_idx on inventory_checkpoints.checkpoint_writes(thread_id);
insert into inventory_checkpoints.checkpoint_migrations(v) select generate_series(0,9);

do $$
declare t text;
begin
  foreach t in array array['checkpoint_migrations','checkpoints','checkpoint_blobs','checkpoint_writes']
  loop
    execute format('alter table inventory_checkpoints.%I enable row level security', t);
    execute format('revoke all on table inventory_checkpoints.%I from public, anon, authenticated', t);
    execute format('grant select, insert, update, delete on table inventory_checkpoints.%I to service_role', t);
  end loop;
end $$;
