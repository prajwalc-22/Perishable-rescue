-- =====================================================================
-- Views, window queries and the materialized waste summary
-- =====================================================================

-- Per-batch surplus: units that the clinic cannot consume before expiry
-- (FEFO: older batches are consumed first). Window function over the shelf.
CREATE VIEW v_batch_surplus AS
WITH base AS (
    SELECT b.batch_id, b.clinic_id, b.drug_code, b.quantity, b.expires_at,
           GREATEST(EXTRACT(EPOCH FROM (b.expires_at - app_now())) / 86400.0, 0) AS days_left,
           COALESCE(p.daily_consumption, 0) AS rate,
           COALESCE(SUM(b.quantity) OVER (
                PARTITION BY b.clinic_id, b.drug_code
                ORDER BY b.expires_at, b.batch_id
                ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS earlier_qty
      FROM batches b
      LEFT JOIN stock_policies p USING (clinic_id, drug_code)
     WHERE b.quantity > 0 AND b.expires_at > app_now()
)
SELECT batch_id, clinic_id, drug_code, quantity, expires_at,
       days_left::float8 AS days_left,
       (days_left * 24)::float8 AS hours_left,
       rate,
       GREATEST(0, FLOOR(rate * days_left - earlier_qty))::int AS consumable_qty,
       GREATEST(0, quantity - GREATEST(0, FLOOR(rate * days_left - earlier_qty)))::int AS surplus_qty
  FROM base;

-- Per clinic and drug: how far below the minimum shelf level the clinic is,
-- ignoring stock that is already doomed to expire unused.
CREATE VIEW v_clinic_deficit AS
SELECT p.clinic_id, p.drug_code, p.min_level, p.daily_consumption,
       COALESCE(oh.on_hand, 0)::int AS on_hand,
       COALESCE(sp.surplus, 0)::int AS doomed_qty,
       GREATEST(0, p.min_level - (COALESCE(oh.on_hand, 0) - COALESCE(sp.surplus, 0)))::int AS deficit_qty
  FROM stock_policies p
  LEFT JOIN (SELECT clinic_id, drug_code, SUM(quantity) AS on_hand
               FROM batches WHERE quantity > 0 AND expires_at > app_now()
              GROUP BY clinic_id, drug_code) oh USING (clinic_id, drug_code)
  LEFT JOIN (SELECT clinic_id, drug_code, SUM(surplus_qty) AS surplus
               FROM v_batch_surplus GROUP BY clinic_id, drug_code) sp USING (clinic_id, drug_code);

-- Window query: running total of units expiring per clinic over the next 7 days.
CREATE VIEW v_expiry_exposure AS
SELECT b.clinic_id, c.name AS clinic_name, b.batch_id, b.drug_code, b.quantity, b.expires_at,
       SUM(b.quantity) OVER (PARTITION BY b.clinic_id ORDER BY b.expires_at, b.batch_id) AS cumulative_units_expiring,
       RANK() OVER (PARTITION BY b.clinic_id ORDER BY b.expires_at) AS expiry_rank
  FROM batches b JOIN clinics c USING (clinic_id)
 WHERE b.quantity > 0
   AND b.expires_at > app_now()
   AND b.expires_at <= app_now() + INTERVAL '7 days';

-- Materialized view: waste and rescue efficiency per clinic (refresh on demand).
CREATE MATERIALIZED VIEW clinic_waste_summary AS
SELECT c.clinic_id, c.name, c.kind,
       COALESCE(x.at_risk_units, 0)::int   AS at_risk_units_7d,
       COALESCE(l.wasted_units, 0)::int    AS wasted_units,
       COALESCE(l.rescued_units, 0)::int   AS rescued_out_units,
       COALESCE(r.received_units, 0)::int  AS received_units,
       CASE WHEN COALESCE(l.wasted_units, 0) + COALESCE(l.rescued_units, 0) = 0 THEN NULL
            ELSE ROUND(100.0 * COALESCE(l.rescued_units, 0)
                       / (COALESCE(l.wasted_units, 0) + COALESCE(l.rescued_units, 0)), 1)
       END AS rescue_efficiency_pct,
       app_now() AS refreshed_at
  FROM clinics c
  LEFT JOIN (SELECT clinic_id, SUM(surplus_qty) AS at_risk_units
               FROM v_batch_surplus
              WHERE expires_at <= app_now() + INTERVAL '7 days'
              GROUP BY clinic_id) x USING (clinic_id)
  LEFT JOIN (SELECT from_clinic AS clinic_id,
                    SUM(quantity) FILTER (WHERE action = 'wasted')     AS wasted_units,
                    SUM(quantity) FILTER (WHERE action = 'dispatched') AS rescued_units
               FROM transfer_logs
              WHERE action IN ('wasted', 'dispatched')
              GROUP BY from_clinic) l USING (clinic_id)
  LEFT JOIN (SELECT to_clinic AS clinic_id, SUM(quantity) AS received_units
               FROM transfer_logs WHERE action = 'dispatched'
              GROUP BY to_clinic) r USING (clinic_id);
CREATE UNIQUE INDEX clinic_waste_summary_pk ON clinic_waste_summary (clinic_id);

-- Window query on top of the materialized view: rank clinics by waste.
CREATE VIEW v_clinic_waste_rank AS
SELECT s.*,
       RANK() OVER (ORDER BY wasted_units DESC) AS waste_rank,
       SUM(wasted_units) OVER (PARTITION BY kind) AS kind_wasted_units
  FROM clinic_waste_summary s;
