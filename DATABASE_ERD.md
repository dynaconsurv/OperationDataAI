# Local Database Entity-Relationship Diagram (`DATABASE_ERD.md`)

**Database File:** [`data/operating_limits.db`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/data/operating_limits.db) (SQLite / MS SQL Server compatible via [`sql_storage.py`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/src/module1_pi_ingestion/sql_storage.py))  
**Seeding Scripts:** [`seed_precursor_mapping_db.py`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/seed_precursor_mapping_db.py) | [`seed_performance_envelopes_db.py`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/seed_performance_envelopes_db.py)  
**REST API Endpoints:**
- `GET /module/sunburst/{field}/{equipment_name}` (e.g., `/module/sunburst/borf/GT-2420A`)
- `GET /module/envelope/{field}/{sensor_a}/{sensor_b}` (e.g., `/module/envelope/borf/Exhaust%20Temperature%207/Exhaust%20Temperature%206`)

---

## 1. Entity-Relationship Diagram (ERD)

```mermaid
erDiagram
    operators ||--o{ fields : "operates"
    fields ||--o{ equipment : "hosts"
    equipment_types ||--o{ equipment : "classifies"
    equipment ||--o{ subsystems : "contains"
    equipment ||--o{ sensors : "monitored_by"
    subsystems ||--o{ sensors : "groups"
    precursor_families ||--o{ functional_sub_clusters : "divided_into"
    functional_sub_clusters ||--o{ sensors : "classifies"
    sensors ||--o| sensor_performance_envelopes : "has_2d_kde_envelope"
    sensors ||--o{ sensor_performance_envelopes : "x_axis_reference"
    equipment ||--o{ sensor_pair_envelopes : "stores_2sensor_envelopes"
    sensors ||--o{ sensor_pair_envelopes : "pair_x_axis_sensor_a"
    sensors ||--o{ sensor_pair_envelopes : "pair_y_axis_sensor_b"
    equipment ||--o{ sensor_correlated_pairs : "tracks_pairs"
    sensors ||--o{ sensor_correlated_pairs : "sensor_a_precursor"
    sensors ||--o{ sensor_correlated_pairs : "sensor_b_partner"
    sensors ||--o{ operating_limits : "af_path_ref"
    equipment ||--o{ predictive_advisories : "asset_id_ref"

    operators {
        INTEGER id PK
        VARCHAR code UK "e.g. PTTEP"
        VARCHAR name "e.g. PTTEP (PTT Exploration and Production)"
        VARCHAR country "e.g. MALAYSIA"
        DATETIME created_at
    }

    fields {
        INTEGER id PK
        INTEGER operator_id FK
        VARCHAR code "e.g. BORF"
        VARCHAR name "e.g. BORF Field"
        DATETIME created_at
    }

    equipment_types {
        INTEGER id PK
        VARCHAR code UK "e.g. GTG"
        VARCHAR name "e.g. Gas Turbine Generator"
        TEXT description
    }

    equipment {
        INTEGER id PK
        INTEGER field_id FK
        INTEGER equipment_type_id FK
        VARCHAR name "e.g. GT-2420A"
        VARCHAR af_root_path "MALAYSIA\\BORF\\GTG\\GT-2420A"
        TEXT description
        DATETIME created_at
    }

    subsystems {
        INTEGER id PK
        INTEGER equipment_id FK
        VARCHAR name "e.g. Gas Turbine Engine, Fuel Gas System"
        DATETIME created_at
    }

    precursor_families {
        INTEGER id PK
        VARCHAR code UK "A, B, C, D, E"
        VARCHAR name UK "e.g. A. Speed, Fuel & Combustion"
        TEXT description
    }

    functional_sub_clusters {
        INTEGER id PK
        INTEGER family_id FK
        VARCHAR code "e.g. A1, A2, B1, C1, D1, E1"
        VARCHAR name "e.g. A1. Rotor Speed & Geometry Control"
        VARCHAR overlay_group "e.g. Overlay Group 2 (Fuel & Flame Cluster)"
        TEXT grouping_remark
    }

    sensors {
        INTEGER id PK
        INTEGER equipment_id FK
        INTEGER subsystem_id FK
        INTEGER sub_cluster_id FK
        INTEGER catalog_no "1..158"
        VARCHAR sensor_name "e.g. LP Shaft Magnetic Speed Pick Up"
        VARCHAR af_path UK "Full PI AF tag path"
        VARCHAR watchdog_tier "Tier 1 (Top 26) / Tier 2 / Tier 3"
        BOOLEAN is_top26_watchdog
        INTEGER events_triggered_count
        VARCHAR events_triggered_list
        FLOAT avg_lead_time_min
        FLOAT max_pre_trip_z
        FLOAT intercept_b0
        FLOAT residual_std
        TEXT expected_formula
        TEXT zscore_formula
        DATETIME updated_at
    }

    operating_limits {
        INTEGER id PK
        VARCHAR af_path "Matches sensors.af_path"
        FLOAT value
        VARCHAR type "LL, L, Normal, H, HH"
        DATETIME updated_at
    }

    sensor_performance_envelopes {
        INTEGER id PK
        INTEGER sensor_id FK "UK -> sensors.id (1 row per sensor)"
        INTEGER x_axis_sensor_id FK "-> sensors.id (HP Shaft Magnetic Speed Pick Up)"
        VARCHAR x_axis_name "HP Shaft Magnetic Speed Pick Up"
        VARCHAR x_axis_unit "RPM"
        INTEGER grid_size "50 (50x50 Plotly contour grid)"
        INTEGER sample_count "Running-state samples used for 2D KDE"
        FLOAT x_min
        FLOAT x_max
        FLOAT y_min
        FLOAT y_max
        TEXT x_grid_json "JSON array[50] of X coordinates"
        TEXT y_grid_json "JSON array[50] of Y coordinates"
        TEXT z_grid_json "JSON matrix[50][50] normalized 0.0..1.0"
        DATETIME updated_at
    }

    sensor_pair_envelopes {
        INTEGER id PK
        INTEGER equipment_id FK "-> equipment.id"
        INTEGER sensor_a_id FK "-> sensors.id (X-Axis Sensor A)"
        INTEGER sensor_b_id FK "-> sensors.id (Y-Axis Sensor B)"
        INTEGER grid_size "50 (50x50 Plotly contour grid)"
        INTEGER sample_count "Running-state samples used for 2D KDE"
        FLOAT x_min
        FLOAT x_max
        FLOAT y_min
        FLOAT y_max
        TEXT x_grid_json "JSON array[50] of Sensor A values"
        TEXT y_grid_json "JSON array[50] of Sensor B values"
        TEXT z_grid_json "JSON matrix[50][50] normalized 0.0..1.0"
        DATETIME updated_at
    }

    sensor_correlated_pairs {
        INTEGER id PK
        INTEGER equipment_id FK "-> equipment.id"
        INTEGER sensor_a_id FK "-> sensors.id (Trip Precursor)"
        INTEGER sensor_b_id FK "-> sensors.id (Correlated Partner)"
        FLOAT pearson_r
        FLOAT spearman_rho
        INTEGER optimal_lag_sec
        VARCHAR coupling_remark
        DATETIME updated_at
    }

    predictive_advisories {
        INTEGER id PK
        DATETIME timestamp
        VARCHAR asset_id "Matches equipment.name (GT-2420A)"
        FLOAT health_score
        FLOAT anomaly_score
        FLOAT threshold
        BOOLEAN is_anomaly
        VARCHAR severity
        VARCHAR predicted_incident
        FLOAT lead_time_hours
        VARCHAR culprit_sensor
        VARCHAR culprit_tag
        VARCHAR culprit_subsystem
        FLOAT culprit_sci_pct
        FLOAT culprit_residual
        FLOAT culprit_z_score
        TEXT root_cause_diagnosis
        TEXT payload_json
        DATETIME created_at
    }
```

---

## 2. Table Summary & Purpose

| Table Name | Role | Current Row Count (`GT-2420A`) |
| :--- | :--- | :---: |
| **`operators`** | Top-level operating company (`PTTEP`, Country: `MALAYSIA`). | `1` |
| **`fields`** | Producing field / facility (`BORF Field`, linked to `PTTEP`). | `1` |
| **`equipment_types`** | Equipment category (`GTG` = Gas Turbine Generator). | `1` |
| **`equipment`** | Physical asset (`GT-2420A`, linked to `BORF` Field and `GTG` equipment type). | `1` |
| **`subsystems`** | PI AF subsystems inside `GT-2420A` (`Gas Turbine Engine`, `Fuel Gas System`, `Dry Gas Seal System`, `Compressor Process`, `Compressor`, `Gearbox`, `Hydraulic System`, `Lube Oil System`, `Air Filter System`, `Enclosure System`). | `10` |
| **`precursor_families`** | The 5 high-level Precursor Families (`A` through `E`). | `5` |
| **`functional_sub_clusters`** | The 17 functional sub-clusters under Families `A`–`E` (with Overlay Group mapping and engineering grouping remarks). | `17` |
| **`sensors`** | Master catalog of all **158 sensors**, linking each tag to its `equipment`, `subsystem`, `functional_sub_cluster`, Digital Twin formulas ($\beta_0, \sigma_r, \hat{Y}, Z$), and historical trip lead-time statistics. | `158` |
| **`sensor_performance_envelopes`** | Precomputed **50×50 2D Gaussian KDE density grids** (`x_grid_json`, `y_grid_json`, `z_grid_json` normalized `0.0–1.0`) per sensor against `HP Shaft Magnetic Speed Pick Up` (RPM). Stores 1 row per sensor ($O(N)=158$) to serve any of the 12,403 `(Sensor A, Sensor B)` pairs in <5 ms directly from DB. | `158` |
| **`sensor_correlated_pairs`** | Ranked pairwise correlation metadata (`pearson_r`, `spearman_rho`, `optimal_lag_sec`, `coupling_remark`) between Trip Precursor Sensor A and Partner Sensor B. | `80` |
| **`operating_limits`** | Existing statistical operating limits (`LL`, `L`, `Normal`, `H`, `HH`) per `af_path`. | Existing |
| **`predictive_advisories`** | Existing historical Digital Twin anomaly advisories per `asset_id`. | Existing |

---

## 3. Useful SQL Queries

### Query 1: Verify Asset Ownership (`GT-2420A` → `GTG` → `BORF` → `PTTEP`)
```sql
SELECT
    o.code  AS operator_code,
    o.name  AS operator_name,
    f.code  AS field_code,
    f.name  AS field_name,
    et.code AS equipment_type,
    et.name AS equipment_type_name,
    e.name  AS equipment_name,
    e.af_root_path
FROM equipment e
JOIN fields f           ON e.field_id = f.id
JOIN operators o        ON f.operator_id = o.id
JOIN equipment_types et ON e.equipment_type_id = et.id
WHERE e.name = 'GT-2420A';
```

### Query 2: Fetch Full Sunburst Hierarchy for `BORF` / `GT-2420A`
```sql
SELECT
    pf.name  AS precursor_family,
    fsc.name AS functional_sub_cluster,
    sub.name AS subsystem,
    s.sensor_name,
    s.watchdog_tier,
    s.max_pre_trip_z
FROM sensors s
JOIN equipment e               ON s.equipment_id = e.id
JOIN fields f                  ON e.field_id = f.id
JOIN subsystems sub            ON s.subsystem_id = sub.id
JOIN functional_sub_clusters fsc ON s.sub_cluster_id = fsc.id
JOIN precursor_families pf     ON fsc.family_id = pf.id
WHERE LOWER(f.code) = 'borf'
  AND LOWER(e.name) = 'gt-2420a'
ORDER BY pf.code, fsc.name, sub.name, s.catalog_no;
```
