-- =====================================================================
-- Active database rules (PL/pgSQL)
-- =====================================================================

CREATE FUNCTION expiry_priority(days numeric) RETURNS smallint
LANGUAGE sql IMMUTABLE AS $$
    SELECT (CASE WHEN days <= 1 THEN 1 WHEN days <= 3 THEN 2 ELSE 3 END)::smallint
$$;

-- Row trigger: whenever a batch is inserted or its quantity / expiry changes,
-- decide whether it belongs in the urgent queue. Idempotent (ON CONFLICT).
CREATE FUNCTION flag_expiring_batch() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_now      timestamptz := app_now();
    v_days     numeric;
    v_inserted boolean;
BEGIN
    v_days := ROUND(EXTRACT(EPOCH FROM (NEW.expires_at - v_now)) / 86400.0, 2);

    IF NEW.quantity = 0 THEN
        -- Emptied (consumed or fully rescued): close the queue entry.
        UPDATE urgent_transfers SET status = 'resolved'
         WHERE batch_id = NEW.batch_id AND status = 'pending';

    ELSIF NEW.expires_at <= v_now THEN
        -- Already expired: refresh_urgent_transfers() records the waste.
        RETURN NEW;

    ELSIF NEW.expires_at - v_now <= INTERVAL '7 days' THEN
        INSERT INTO urgent_transfers (batch_id, flagged_at, days_to_expiry, priority, status)
        VALUES (NEW.batch_id, v_now, v_days, expiry_priority(v_days), 'pending')
        ON CONFLICT (batch_id) DO UPDATE
           SET days_to_expiry = EXCLUDED.days_to_expiry,
               priority       = EXCLUDED.priority,
               status         = 'pending'
         WHERE urgent_transfers.status <> 'expired'
        RETURNING (xmax = 0) INTO v_inserted;

        IF v_inserted THEN   -- first time this batch is flagged
            INSERT INTO transfer_logs (batch_id, drug_code, from_clinic, quantity, action, detail)
            VALUES (NEW.batch_id, NEW.drug_code, NEW.clinic_id, NEW.quantity, 'flagged',
                    'entered 7-day expiry window (' || v_days || ' days left)');
        END IF;

    ELSE
        -- Expiry moved out of the window: drop the pending flag.
        DELETE FROM urgent_transfers WHERE batch_id = NEW.batch_id AND status = 'pending';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_flag_expiring_batch
AFTER INSERT OR UPDATE OF quantity, expires_at ON batches
FOR EACH ROW EXECUTE FUNCTION flag_expiring_batch();

-- Time passing does not touch rows, so a row trigger alone cannot notice a
-- batch drifting into the window. This sweep covers that case (run it from
-- pg_cron in production; the simulated clock calls it on every advance).
CREATE FUNCTION refresh_urgent_transfers() RETURNS TABLE (newly_flagged int, newly_expired int)
LANGUAGE plpgsql AS $$
DECLARE
    v_now     timestamptz := app_now();
    v_flagged int;
    v_expired int;
BEGIN
    WITH up AS (
        INSERT INTO urgent_transfers (batch_id, flagged_at, days_to_expiry, priority, status)
        SELECT b.batch_id, v_now, d.days, expiry_priority(d.days), 'pending'
          FROM batches b
          CROSS JOIN LATERAL (
                SELECT ROUND(EXTRACT(EPOCH FROM (b.expires_at - v_now)) / 86400.0, 2) AS days) d
         WHERE b.quantity > 0
           AND b.expires_at > v_now
           AND b.expires_at - v_now <= INTERVAL '7 days'
        ON CONFLICT (batch_id) DO UPDATE
           SET days_to_expiry = EXCLUDED.days_to_expiry,
               priority       = EXCLUDED.priority
         WHERE urgent_transfers.status = 'pending'
        RETURNING batch_id, (xmax = 0) AS inserted
    ), lg AS (
        INSERT INTO transfer_logs (batch_id, drug_code, from_clinic, quantity, action, detail)
        SELECT b.batch_id, b.drug_code, b.clinic_id, b.quantity, 'flagged',
               'entered 7-day expiry window (sweep)'
          FROM up JOIN batches b USING (batch_id)
         WHERE up.inserted
        RETURNING 1
    )
    SELECT count(*) INTO v_flagged FROM lg;

    WITH gone AS (
        INSERT INTO urgent_transfers (batch_id, flagged_at, days_to_expiry, priority, status)
        SELECT b.batch_id, v_now, 0, 1, 'expired'
          FROM batches b
         WHERE b.quantity > 0 AND b.expires_at <= v_now
        ON CONFLICT (batch_id) DO UPDATE
           SET status = 'expired', days_to_expiry = 0
         WHERE urgent_transfers.status <> 'expired'
        RETURNING batch_id
    ), lg AS (
        INSERT INTO transfer_logs (batch_id, drug_code, from_clinic, quantity, action, detail)
        SELECT b.batch_id, b.drug_code, b.clinic_id, b.quantity, 'wasted', 'expired on the shelf'
          FROM gone JOIN batches b USING (batch_id)
        RETURNING 1
    )
    SELECT count(*) INTO v_expired FROM lg;

    RETURN QUERY SELECT v_flagged, v_expired;
END $$;

-- Simulated daily consumption: each clinic uses its oldest stock first (FEFO).
CREATE FUNCTION consume_daily() RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    v_now   timestamptz := app_now();
    v_units int;
BEGIN
    WITH ordered AS (
        SELECT b.batch_id, b.quantity, ROUND(p.daily_consumption)::int AS demand,
               COALESCE(SUM(b.quantity) OVER (
                    PARTITION BY b.clinic_id, b.drug_code
                    ORDER BY b.expires_at, b.batch_id
                    ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS earlier
          FROM batches b
          JOIN stock_policies p USING (clinic_id, drug_code)
         WHERE b.quantity > 0 AND b.expires_at > v_now
    ), take AS (
        SELECT batch_id, LEAST(quantity, GREATEST(0, demand - earlier))::int AS used FROM ordered
    ), upd AS (
        UPDATE batches b SET quantity = b.quantity - t.used
          FROM take t
         WHERE b.batch_id = t.batch_id AND t.used > 0
        RETURNING t.used
    )
    SELECT COALESCE(SUM(used), 0) INTO v_units FROM upd;
    RETURN v_units;
END $$;

-- Move the simulated clock forward one day at a time: consume, tick, sweep.
CREATE FUNCTION advance_clock(p_days int) RETURNS timestamptz
LANGUAGE plpgsql AS $$
BEGIN
    FOR i IN 1..p_days LOOP
        PERFORM consume_daily();
        UPDATE sim_clock SET now_ts = now_ts + INTERVAL '1 day';
        PERFORM refresh_urgent_transfers();
    END LOOP;
    RETURN app_now();
END $$;
