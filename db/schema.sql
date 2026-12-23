-- =====================================================================
-- Perishable Inventory Reallocation: schema (temporal model)
--   valid time       : manufactured_at .. expires_at  (shelf-life interval)
--   transaction time : transfer_logs.logged_at         (when the DB recorded it)
-- =====================================================================

-- Simulated clock so the demo can "advance days" and show triggers firing.
CREATE TABLE sim_clock (
    id      boolean PRIMARY KEY DEFAULT true CHECK (id),   -- single-row table
    now_ts  timestamptz NOT NULL
);

CREATE FUNCTION app_now() RETURNS timestamptz
LANGUAGE sql STABLE AS $$ SELECT now_ts FROM public.sim_clock $$;

CREATE TABLE clinics (
    clinic_id  serial PRIMARY KEY,
    name       text NOT NULL UNIQUE,
    kind       text NOT NULL CHECK (kind IN ('hospital', 'phc', 'pharmacy')),
    map_x      numeric(5,1) NOT NULL,   -- schematic diagram position (0-100), not GPS
    map_y      numeric(5,1) NOT NULL
);

CREATE TABLE drugs (
    drug_code            text PRIMARY KEY,
    name                 text NOT NULL,
    category             text NOT NULL,
    requires_cold_chain  boolean NOT NULL DEFAULT false,
    max_transit_minutes  integer NOT NULL CHECK (max_transit_minutes > 0),  -- cold-chain / handling limit
    unit_volume          integer NOT NULL CHECK (unit_volume > 0),          -- cold-box volume per unit
    criticality          smallint NOT NULL CHECK (criticality BETWEEN 1 AND 10),
    shelf_life_days      integer NOT NULL CHECK (shelf_life_days > 0)
);

CREATE TABLE batches (
    batch_id         serial PRIMARY KEY,
    clinic_id        integer NOT NULL REFERENCES clinics ON DELETE RESTRICT,
    drug_code        text    NOT NULL REFERENCES drugs   ON DELETE RESTRICT,
    batch_no         text    NOT NULL,
    quantity         integer NOT NULL CHECK (quantity >= 0),
    manufactured_at  timestamptz NOT NULL,
    expires_at       timestamptz NOT NULL,
    valid_period     tstzrange GENERATED ALWAYS AS (tstzrange(manufactured_at, expires_at)) STORED,
    CHECK (expires_at > manufactured_at),
    UNIQUE (clinic_id, drug_code, batch_no)
);
CREATE INDEX batches_expiry_idx       ON batches (expires_at) WHERE quantity > 0;
CREATE INDEX batches_clinic_drug_idx  ON batches (clinic_id, drug_code);
CREATE INDEX batches_valid_period_gist ON batches USING gist (valid_period);

-- How much each clinic uses per day and how much it wants on the shelf.
CREATE TABLE stock_policies (
    clinic_id          integer NOT NULL REFERENCES clinics ON DELETE CASCADE,
    drug_code          text    NOT NULL REFERENCES drugs   ON DELETE CASCADE,
    min_level          integer NOT NULL CHECK (min_level >= 0),
    daily_consumption  numeric(8,2) NOT NULL CHECK (daily_consumption >= 0),
    PRIMARY KEY (clinic_id, drug_code)
);

-- Directed road links (asymmetric travel times).
CREATE TABLE road_edges (
    edge_id          serial PRIMARY KEY,
    from_clinic      integer NOT NULL REFERENCES clinics ON DELETE CASCADE,
    to_clinic        integer NOT NULL REFERENCES clinics ON DELETE CASCADE,
    transit_minutes  integer NOT NULL CHECK (transit_minutes > 0),
    CHECK (from_clinic <> to_clinic),
    UNIQUE (from_clinic, to_clinic)
);

-- Active queue: filled by the trigger, never by application polling.
CREATE TABLE urgent_transfers (
    urgent_id       serial PRIMARY KEY,
    batch_id        integer NOT NULL UNIQUE REFERENCES batches ON DELETE CASCADE,
    flagged_at      timestamptz NOT NULL DEFAULT app_now(),
    days_to_expiry  numeric(7,2) NOT NULL,
    priority        smallint NOT NULL CHECK (priority BETWEEN 1 AND 3),   -- 1 = critical
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'resolved', 'expired'))
);
CREATE INDEX urgent_transfers_status_idx ON urgent_transfers (status, priority);

-- Audit log (transaction time = logged_at, simulated time = sim_time).
CREATE TABLE transfer_logs (
    log_id           bigserial PRIMARY KEY,
    batch_id         integer REFERENCES batches ON DELETE SET NULL,
    drug_code        text    NOT NULL REFERENCES drugs,
    from_clinic      integer REFERENCES clinics,
    to_clinic        integer REFERENCES clinics,
    quantity         integer NOT NULL CHECK (quantity >= 0),
    action           text    NOT NULL CHECK (action IN ('flagged', 'dispatched', 'rejected', 'wasted')),
    transit_minutes  integer,
    route            text,
    detail           text,
    sim_time         timestamptz NOT NULL DEFAULT app_now(),
    logged_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX transfer_logs_action_idx ON transfer_logs (action, sim_time);
