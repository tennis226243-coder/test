-- API を使わずに得た株価（CSV の手動取り込み・MARKETSPEED II RSS の中継）。提供元ごとに分けて保存する。
create table if not exists external_bars (
  id bigserial primary key,
  source varchar(10) not null,
  code varchar(10) not null,
  tf varchar(4) not null,
  t timestamptz not null,
  o double precision not null,
  h double precision not null,
  l double precision not null,
  c double precision not null,
  v double precision not null,
  va double precision,
  received_at timestamptz not null,
  constraint uq_external_bar unique (source, code, tf, t)
);

create table if not exists external_quotes (
  id bigserial primary key,
  source varchar(10) not null,
  code varchar(10) not null,
  price double precision not null,
  prev_close double precision,
  bid double precision,
  ask double precision,
  as_of timestamptz not null,
  received_at timestamptz not null,
  constraint uq_external_quote unique (source, code)
);

create table if not exists external_stocks (
  id bigserial primary key,
  source varchar(10) not null,
  code varchar(10) not null,
  name varchar(100) not null default '',
  market varchar(10) not null default '不明',
  topix100 boolean not null default false,
  shortable boolean not null default false,
  updated_at timestamptz not null default now(),
  filename varchar(200) not null default '',
  constraint uq_external_stock unique (source, code)
);

alter table external_bars enable row level security;
alter table external_quotes enable row level security;
alter table external_stocks enable row level security;
