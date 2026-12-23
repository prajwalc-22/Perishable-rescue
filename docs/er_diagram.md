# ER diagram

```mermaid
erDiagram
    CLINICS ||--o{ BATCHES : holds
    DRUGS ||--o{ BATCHES : "is a batch of"
    CLINICS ||--o{ STOCK_POLICIES : "sets min level and daily use"
    DRUGS ||--o{ STOCK_POLICIES : "for"
    CLINICS ||--o{ ROAD_EDGES : "from_clinic / to_clinic"
    BATCHES ||--o| URGENT_TRANSFERS : "queued by trigger"
    BATCHES ||--o{ TRANSFER_LOGS : "audited in"
    CLINICS ||--o{ TRANSFER_LOGS : "from / to"
    DRUGS ||--o{ TRANSFER_LOGS : "for"

    CLINICS { int clinic_id PK
              text name
              text kind "hospital | phc | pharmacy"
              numeric map_x
              numeric map_y }
    DRUGS { text drug_code PK
            bool requires_cold_chain
            int max_transit_minutes
            int unit_volume
            smallint criticality
            int shelf_life_days }
    BATCHES { int batch_id PK
              int clinic_id FK
              text drug_code FK
              text batch_no
              int quantity "CHECK >= 0"
              timestamptz manufactured_at "valid time start"
              timestamptz expires_at "valid time end"
              tstzrange valid_period "generated" }
    STOCK_POLICIES { int clinic_id PK
                     text drug_code PK
                     int min_level
                     numeric daily_consumption }
    ROAD_EDGES { int from_clinic FK
                 int to_clinic FK
                 int transit_minutes "directed" }
    URGENT_TRANSFERS { int batch_id UK
                       numeric days_to_expiry
                       smallint priority
                       text status "pending | resolved | expired" }
    TRANSFER_LOGS { bigint log_id PK
                    text action "flagged | dispatched | rejected | wasted"
                    int quantity
                    timestamptz sim_time "simulated clock"
                    timestamptz logged_at "transaction time" }
```

`sim_clock` is a one-row table behind `app_now()`, so the demo can move time forward.

## Temporal modelling

* **Valid time:** `manufactured_at .. expires_at` (also stored as the generated range `valid_period`, with a GiST index).
* **Transaction time:** `transfer_logs.logged_at` (real wall clock) next to `sim_time` (simulated clock).
