# PTTEP Gas Turbine (GT-2420A) PI Analytics & Predictive Digital Twin Framework

An enterprise Python analytics framework, **FastAPI REST service**, **Streamlit dashboard**, and **Trip-Focused Monitoring toolkit** developed for **PTTEP** (BORF Field — Asset `GT-2420A`, Equipment Type `GTG`) to:
1. Ingest historical & high-resolution (`1m`, `5m`, `10s`) telemetry from **OSIsoft PI Web API** with streaming Apache Parquet checkpointing.
2. Compute statistical operating limits (**Normal, HH, H, L, LL**) and persist asset hierarchies, 158-sensor **Precursor Family** mappings, and predictive advisories to a relational **SQLite / MS SQL Server** database.
3. Perform **Many-to-Many Pearson/Spearman correlation analysis** and calibrate a 158-sensor **CorrelationDigitalTwin** (Ridge Regression virtual sensing) for early-warning anomaly detection and dynamic **"Sweet Spot"** operating envelopes.
4. Serve live advisory payloads and **Sunburst visualization JSON** (`/module/sunburst/{field}/{equipment_name}`) to OSIsoft PI Vision and frontend dashboards.

---

## 📑 Table of Contents
1. [System Architecture](#system-architecture)
2. [Project Structure & Key Deliverables](#project-structure--key-deliverables)
3. [Module Details](#module-details)
   - [Module 1: PI Ingestion, Streaming Parquet & SQL Storage](#module-1-pi-ingestion-streaming-parquet--sql-storage)
   - [Module 2: Multi-Sensor Correlation & Precursor Families](#module-2-multi-sensor-correlation--precursor-families)
   - [Module 3: CorrelationDigitalTwin, 10s Trip Forensics & Sweet Spot Guide](#module-3-correlationdigitaltwin-10s-trip-forensics--sweet-spot-guide)
   - [REST API Service (FastAPI & Sunburst Module)](#rest-api-service-fastapi--sunburst-module)
4. [Database Schema & ERD](#database-schema--erd)
5. [Installation & How to Run](#installation--how-to-run)
6. [Scenario (Q&A Knowledge Base)](#scenario-qa-knowledge-base)
7. [Verification & Automated Tests](#verification--automated-tests)
8. [Troubleshooting & FAQ](#troubleshooting--faq)

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    subgraph PI_System [OSIsoft PI System]
        PI_API["PI Web API\nhttps://kul-pivision.pttep.com/piwebapi/"]
        PI_AF["PI AF Database\n\\\\KUL-PIAF\\GEG RPM\\"]
        TAGS["158 Active Sensor Attributes\nPTTEP -> BORF -> GTG -> GT-2420A"]
    end

    subgraph Module1 [Module 1: Ingestion & Storage]
        PI_CLIENT["PI Web API Client\n(Batch, Throttling, Streaming float32 Parquet)"]
        PARQUET["Apache Parquet Storage\ndata/historical_data.parquet\ndata/trip_events_10s_combined.parquet"]
        STAT_ENG["Statistical Limits Engine\n(Normal, HH, H, L, LL)"]
        SQL_ENG["SQL Storage Manager\n(MS SQL Server / SQLite Fallback)"]
    end

    subgraph SQL_Database [Relational Database: data/operating_limits.db]
        ASSET_DB[("Asset & Precursor Mapping\noperators -> fields -> equipment_types -> equipment\nsubsystems, precursor_families, functional_sub_clusters, sensors")]
        LIMITS_DB[("operating_limits &\npredictive_advisories")]
    end

    subgraph Module2_3 [Modules 2 & 3: Correlation, Digital Twin & Trip Forensics]
        CORR_ENG["Pearson / Spearman\nCorrelation & 10s Lead/Lag"]
        TWIN["CorrelationDigitalTwin\n(models/gt2420a_digital_twin.pkl)"]
        EXCEL["Trip-Focused Excel Workbooks\n(21-Tab Monitoring, Overlays & Sweet Spot)"]
    end

    subgraph Interfaces [REST API, Streamlit UI & CLI]
        API["⚡ FastAPI Service (src/api/app.py)\n/api/v1/advisory/latest\n/module/sunburst/borf/GT-2420A"]
        UI["📊 Streamlit App (app.py)"]
        CLI["💻 CLI Runner (main.py)"]
    end

    PI_AF & TAGS --> PI_API
    PI_API -->|Live Pull 1m / 5m / 10s| PI_CLIENT
    PI_CLIENT --> PARQUET
    PARQUET --> STAT_ENG --> SQL_ENG
    SQL_ENG --> LIMITS_DB & ASSET_DB
    PARQUET --> CORR_ENG & TWIN
    TWIN & CORR_ENG --> EXCEL
    TWIN & ASSET_DB & LIMITS_DB --> API
    PARQUET & LIMITS_DB --> UI & CLI
```

---

## 📂 Project Structure & Key Deliverables

```
PTTEP AI/
├── config/
│   ├── config.json                                     # PI API, SQL connection, statistical parameters
│   ├── sensors.json                                    # GT-2420A AF attributes across 10 subsystems
│   └── last_run_meta.json                              # Runtime ingestion metrics
├── data/
│   ├── historical_data.parquet                         # Master historical PI telemetry (float32, Snappy)
│   ├── trip_events_10s_combined.parquet                # 10s telemetry (-40m to +10m) for all 13 Stop/Trip events
│   ├── trip_events_10s/                                # 13 individual 10s event Parquet files
│   ├── operating_limits.db                             # Local SQLite DB (10 relational tables)
│   ├── operating_limits.csv                            # Exported statistical limits
│   └── correlation_matrix.csv                          # Full 158x158 correlation matrix
├── models/
│   └── gt2420a_digital_twin.pkl                        # Calibrated 158-sensor Ridge CorrelationDigitalTwin
├── src/
│   ├── api/app.py                                      # FastAPI REST service (Advisory + Sunburst endpoints)
│   ├── config_manager.py                               # JSON configuration & path resolver
│   ├── module1_pi_ingestion/
│   │   ├── pi_client.py                                # Streaming Parquet checkpointing, throttling, VPN guard
│   │   ├── limits_calculator.py                        # Normal, HH, H, L, LL threshold calculator
│   │   ├── sql_storage.py                              # SQLAlchemy ORM (10 tables) + Sunburst/Hierarchy queries
│   │   └── pipeline.py                                 # Module 1 orchestrator
│   ├── module2_correlation/                            # Pearson/Spearman engine & hierarchical clustering
│   ├── module3_prediction/                             # CorrelationDigitalTwin, SCI attribution & fault trees
│   └── utils/                                          # Logger & synthetic mock telemetry generator
├── pull_trip_events_10s.py                             # Pulls 10s PI telemetry for all 13 stop/trip events
├── generate_trip_focused_workbook.py                   # Builds 21-tab Trip-Focused Monitoring & Sweet Spot Excel
├── generate_correlations_and_formulas_excel.py         # Builds full 158-sensor Correlations & Formulas Excel
├── generate_event_visualizations.py                    # Generates PNG trend figures & Chart.js dashboard
├── seed_precursor_mapping_db.py                        # Seeds PTTEP->BORF->GTG->GT-2420A & 158 sensors into DB
├── GT2420A_Trip_Focused_Monitoring.xlsx                # 21-tab Trip-Focused Monitoring, Overlays & Sweet Spot Workbook
├── GT2420A_Correlations_and_Prediction_Formulas.xlsx   # Full 158-sensor Correlations & Ridge Formulas Workbook
├── DATABASE_ERD.md                                     # Mermaid ERD & SQL queries for data/operating_limits.db
├── ALL_158_SENSORS_PRECURSOR_FAMILIES.md               # Full 158-sensor Precursor Family (A-E) catalog
├── HOW_TO_READ_TRIP_FOCUSED_WORKBOOK.md                # Plain-English guide for management & non-engineers
├── trip_events_log.md                                  # Forensic log of all 13 historical Stop/Trip events
├── focusplan.md                                        # Step-by-step Trip-Focused Monitoring execution plan
├── MODULE3_PREDICTIVE_DIGITAL_TWIN.md                  # Module 3 Digital Twin technical manual
├── app.py                                              # Streamlit web application
└── main.py                                             # Headless CLI runner
```

---

## ⚙️ Module Details

### Module 1: PI Ingestion, Streaming Parquet & SQL Storage
- **Memory-Safe Streaming Checkpointing:** Pulls live PI Web API batches (`POST /batch`) with configurable throttling for concurrent PI Vision users, downcasts chunks to `float32`, merges on disk into Apache Parquet (`data/historical_data.parquet`), and tracks completed slices in `data/completed_slices.json` for gap-aware resume.
- **Operating Limits Engine:** Computes **Normal, HH, H, L, LL** thresholds with change-detection deduplication (`|old - new| <= 1e-4` skips insert).
- **10-Second Event Extraction ([`pull_trip_events_10s.py`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/pull_trip_events_10s.py)):** Extracts `10s` interpolated telemetry (`-40 min` to `+10 min`) across all 158 sensors for all 13 historical Stop/Trip events into [`data/trip_events_10s_combined.parquet`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/data/trip_events_10s_combined.parquet).

### Module 2: Multi-Sensor Correlation & Precursor Families
- Computes **Pearson ($r$)**, **Spearman ($\rho$)**, and **10-second Lead/Lag cross-correlation ($\Delta\tau$)** matrices.
- Classifies all **158 GT-2420A sensors** into **5 Precursor Families (`A–E`)**, **17 Functional Sub-Clusters**, **6 Overlay Groups**, and **3 Watchdog Tiers** (Tier 1: Top 26 Watchdogs, Tier 2: 118 Correlated Cluster Partners, Tier 3: 14 Auxiliary Intake/Enclosure tags). See [`ALL_158_SENSORS_PRECURSOR_FAMILIES.md`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/ALL_158_SENSORS_PRECURSOR_FAMILIES.md).

### Module 3: CorrelationDigitalTwin, 10s Trip Forensics & Sweet Spot Guide
- **Closed-Form Digital Twin Equations:** Every sensor $i$ has a calibrated Ridge Regression baseline $\hat{Y}_i(t) = \beta_{i,0} + \sum_{m=1}^{5} \beta_{i,m} X_{i,m}(t)$, residual $r_i(t) = Y_i(t) - \hat{Y}_i(t)$, and standardized Z-score $Z_i(t) = (r_i(t) - \mu_{r,i}) / \sigma_{r,i}$.
- **Trip-Focused Monitoring Workbook ([`GT2420A_Trip_Focused_Monitoring.xlsx`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/GT2420A_Trip_Focused_Monitoring.xlsx)):**
  - **Tab 1 (`1_Trip_Events_Summary_10s`):** All 13 Stop/Trip events with exact `t-0` marker sensor name, detection rule, and `t-10s → t-0` value transition.
  - **Tab 2 (`2_Trip_Contributor_Sensors`):** Focused catalog of the **26 Watchdog Sensors**, events triggered, average lead time, peak pre-trip `|Z|`, and copy-paste formulas.
  - **Tab 3 (`3_Precursor_Correlations`):** Pearson $r$, Spearman $\rho$, and 10s Lead/Lag among the 26 sensors.
  - **Tab 4 (`4_Live_Trip_Monitor_Calculator`):** Live Excel formula calculators for 4 historical trip scenarios.
  - **Tab 5 (`5_10s_HardTrip_Timeline`):** 10-second replay of Hard Emergency Trip #1 (`2026-01-05 01:23:20 UTC`).
  - **Tab 6 (`6_Sweet_Spot_Operating_Guide`):** Turbine-level **Golden Operating Regimes** and dynamic sensor **Sweet Spot Bands ($\hat{Y} \pm 2\sigma_r$)** vs. static Manufacturer limits.
  - **Tab 7 (`7_Contributor_Signal_Overlays`):** Maps all 26 Tab 2 sensors into **6 Overlay Groups + 4 `t-0` Markers** with engineering remarks and embeds native Excel Line Charts overlaying matching events (`-2400s` to `0s`).
  - **Tab 8 (`8_All_158_Precursor_Families`):** Complete 158-sensor Precursor Family catalog with formulas.
  - **Tabs 9–21 (`Ev01_10s_20251007` .. `Ev13_10s_20260902`):** Complete 10-second telemetry for 40 minutes prior to `t-0` for every one of the 13 events.

### REST API Service (FastAPI & Sunburst Module)
Launch the REST API via:
```powershell
uvicorn src.api.app:app --host 0.0.0.0 --port 8000 --reload
```
Key Endpoints:
- **`GET /health`** & **`GET /api/v1/health`**: Model readiness, threshold, and server UTC time.
- **`GET /api/v1/sensors`**: Modeled sensors, subsystems, and peer clusters.
- **`GET /api/v1/advisory/latest`**: Live or historical (`?timestamp=...`) Digital Twin early-warning advisory payload.
- **`POST /api/v1/diagnose`** & **`POST /api/v1/sync`**: On-demand scoring and live PI sync.
- **`GET /module/{module_name}/{field}/{equipment_name}`** *(alias `/api/v1/module/...`)*:
  - Example: **`GET /module/sunburst/borf/GT-2420A`**
  - Queries the relational DB (`PTTEP → BORF → GTG → GT-2420A`) and returns a 4-level nested JSON structure (`Precursor Family → Functional Sub-Cluster → Subsystem → Sensor Name: anomaly_count`) for frontend Sunburst charts (currently returning placeholder random counts `1–2` per sensor until live anomaly counting is attached).
- **`GET /module/envelope/{field}/{sensor_a}/{sensor_b}`** *(alias `/api/v1/module/envelope/...`)*:
  - Example: **`GET /module/envelope/borf/Exhaust%20Temperature%207/Exhaust%20Temperature%206`**
  - Retrieves precomputed 50×50 2D Gaussian KDE performance envelope grids directly from `data/operating_limits.db` (`~2 ms` response) in the exact Plotly contour JSON format expected by `sym-perfenvelope.js`.

---

## 🛠️ Running the REST API as a Windows Service (WinSW)

To run the FastAPI REST API (`uvicorn src.api.app:app`) automatically in the background on Windows Server—starting on boot and auto-restarting on failure—use **WinSW (Windows Service Wrapper)**.

A ready-to-use configuration template is included at [`service/pttep_api_service.xml`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/service/pttep_api_service.xml).

### Step 1: Download WinSW
1. Download **`WinSW-x64.exe`** (v2.12.0 or v3.x) from the official GitHub releases:
   - `https://github.com/winsw/winsw/releases`
2. Copy `WinSW-x64.exe` into the `service\` folder of the repository (e.g., `D:\OperationDataAI-main\service\`).
3. **Rename** `WinSW-x64.exe` to match the XML filename exactly:
   ```
   D:\OperationDataAI-main\service\pttep_api_service.exe
   D:\OperationDataAI-main\service\pttep_api_service.xml
   ```

### Step 2: Verify Paths in `service/pttep_api_service.xml`
Open `service\pttep_api_service.xml` and confirm `<executable>`, `<workingdirectory>`, and `<logpath>` match your server:
- To check your exact Python path in PowerShell:
  ```powershell
  (Get-Command python).Source
  ```
- Confirm `uvicorn` is installed in that Python environment:
  ```powershell
  python -m uvicorn --version
  ```
- Confirm the local DB is seeded before starting the service:
  ```powershell
  python seed_precursor_mapping_db.py
  python seed_performance_envelopes_db.py
  ```

### Step 3: Install & Start the Windows Service (Run PowerShell as Administrator)
```powershell
cd "D:\OperationDataAI-main\service"

# 1. Install the service
.\pttep_api_service.exe install

# 2. Start the service
.\pttep_api_service.exe start

# 3. Check service status
.\pttep_api_service.exe status
```

### Step 4: Verify the API & Open Firewall Port (if accessed from PI Vision / other machines)
```powershell
# Verify locally
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/module/sunburst/borf/GT-2420A

# Allow inbound TCP port 8000 in Windows Firewall (Run as Administrator)
New-NetFirewallRule -DisplayName "PTTEP GT-2420A REST API (8000)" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
```

### Common WinSW Management Commands
```powershell
cd "D:\OperationDataAI-main\service"
.\pttep_api_service.exe stop       # Stop the API service
.\pttep_api_service.exe restart    # Restart after git pull or config changes
.\pttep_api_service.exe uninstall  # Remove the Windows service
```
Logs are written automatically with size-based rotation to `D:\OperationDataAI-main\logs\pttep_api_service.out.log` and `pttep_api_service.err.log`.

---

## 🗄️ Database Schema & ERD

The local SQLite database ([`data/operating_limits.db`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/data/operating_limits.db), MS SQL Server compatible) stores **10 relational tables**:
- **Asset Ownership Hierarchy:** `operators` (`PTTEP`) → `fields` (`BORF`) → `equipment_types` (`GTG`) → `equipment` (`GT-2420A`) → `subsystems` (10 subsystems) → `sensors` (158 sensors).
- **Precursor Family Classification:** `precursor_families` (`A–E`) → `functional_sub_clusters` (17 sub-clusters) → `sensors` (158 sensors).
- **Operational Data:** `operating_limits` and `predictive_advisories`.

To re-seed or update the mapping from Tab 8 of the workbook:
```powershell
python seed_precursor_mapping_db.py
```
See **[`DATABASE_ERD.md`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/DATABASE_ERD.md)** for the full Mermaid Entity-Relationship Diagram and ready-to-run SQL queries.

---

## 🚀 Installation & How to Run

```powershell
# 1. Install dependencies
pip install -r requirements.txt

# 2. Launch Streamlit Web UI (http://localhost:8501)
streamlit run app.py

# 3. Launch FastAPI REST Server (http://localhost:8000/docs)
uvicorn src.api.app:app --host 0.0.0.0 --port 8000

# 4. Run CLI Modules
python main.py status
python main.py run-module1 --start "2024-10-14 00:00" --end "2026-10-19 00:00" --interval 1m --live
python main.py run-module2 --method pearson --top-n 20
python main.py run-module3 --load-model models/gt2420a_digital_twin.pkl
```

---

## 💡 Scenario (Q&A Knowledge Base)

Summary of key operational, analytical, and architectural questions resolved during project development:

### 1. Operations & PI Data Ingestion Scenarios
- **Q: Stopping a Windows Task Scheduler ingestion job doesn't stop the ingestion log, and I cannot run `Stop-Process -Name python -Force` because other Python projects run on the same server. How do I stop only this script?**
  - **A:** Stopping a Task Scheduler `.bat` wrapper only terminates `cmd.exe`, leaving its child `python.exe` running. Terminate selectively by filtering on command-line arguments via PowerShell (`Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*main.py*' } | Invoke-CimMethod -MethodName Terminate`).
- **Q: Why did a 2025–2026 ingestion start at 85%+, will there be timeline gaps, and how do I re-download 2024–2026 at 1-minute resolution?**
  - **A:** The gap-aware checkpoint ledger (`data/completed_slices.json`) skips hourly slices already present in `data/historical_data.parquet`, ensuring zero gaps between runs. To switch cleanly from `5m` to `1m` resolution across 2024–2026, delete `data/historical_data.parquet` and `data/completed_slices.json` before launching with `--interval 1m`.
- **Q: Long 1-minute ingestion crashed with `MemoryError: Unable to allocate 412 MiB` during checkpointing. How was it resolved?**
  - **A:** Refactored `PIWebApiClient.pull_data()` in [`src/module1_pi_ingestion/pi_client.py`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/src/module1_pi_ingestion/pi_client.py) to keep only the active 10-hour slice buffer in RAM, downcast values to `float32`, merge directly on disk with Apache Parquet, and run `gc.collect()`.

### 2. Correlation Formulas & Digital Twin Interpretation Scenarios
- **Q: Can the Digital Twin predictions be expressed as mathematical formulas in Excel, and where does the denominator (e.g., `1.795795`) in the Z-Score formula come from?**
  - **A:** Yes—each sensor has an explicit Ridge Regression baseline $\hat{Y}_i = \beta_0 + \sum \beta_m X_m$ and Z-Score $Z_i = (Y_i - \hat{Y}_i - \mu_r) / \sigma_r$. The denominator is the sensor's **Residual Standard Deviation ($\sigma_r$)** measured on healthy historical training data. Dividing by $\sigma_r$ puts sensors of different units (`°C`, `bar`, `µm`) on the same universal $\pm 3\sigma / \pm 4\sigma$ alarm scale.
- **Q: Does $\sigma_r$ stay fixed until the next model training?**
  - **A:** Yes, $\beta_0$, $\beta_m$, $\mu_r$, and $\sigma_r$ stay frozen inside `models/gt2420a_digital_twin.pkl` until intentional re-training (e.g., after an overhaul). Keeping $\sigma_r$ fixed prevents developing faults from inflating $\sigma_r$ and masking anomalies.
- **Q: How do I read the Color-Coded Correlation Heatmap (`-1`, `0`, `+1`)?**
  - **A:** `+1.00` (Deep Blue) = sensors move up/down together in lockstep; `0.00` (White) = independent; `-1.00` (Deep Red) = sensors move in exact opposite directions. Both strong positive and strong negative partners make excellent Digital Twin predictors.

### 3. Trip-Event Forensics, Overlays & Operating "Sweet Spot" Scenarios
- **Q: The 158-sensor workbook is too broad—how do we narrow monitoring down to actual Trip events and prove the contributor signals are valid?**
  - **A:** We scanned PI history using 4 physical signatures (`HP/LP Speed → 0 RPM`, instantaneous `SRV` solenoid cut to `-2.8%` & `IGV → 29.9°` vs. 3-minute fired shutdown via `IGV = 34.0°`, pre-stop load profile, and subsystem anomalies) to find **13 Stop/Trip events** (**2 Hard Emergency Trips** on `2026-01-05` + **11 Fired Shutdowns**), pulled **`10s` PI data (`-40m` to `+10m`)** for all 13 events, and narrowed monitoring to **26 Watchdog Sensors** in [`GT2420A_Trip_Focused_Monitoring.xlsx`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/GT2420A_Trip_Focused_Monitoring.xlsx).
- **Q: How do non-engineering readers interpret Tab 2 Columns E & G and Tab 7's Multi-Event Overlay Charts?**
  - **A:** Documented in [`HOW_TO_READ_TRIP_FOCUSED_WORKBOOK.md`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/HOW_TO_READ_TRIP_FOCUSED_WORKBOOK.md):
    - **Tab 2:** Column E counts **how often** (and which `#1..#13` Tab 1 events) a sensor warned before the stop; Column F shows **how early** (minutes); Column G shows **how strong** (`Max |Z|`) the signal was compared to the `3.0–4.0` alarm threshold.
    - **Tab 7:** Aligns multiple independent events that share the same contributor sensor on a `-2400s` to `0s` countdown clock to prove signal repeatability (`5/5` or `6/6` events). All 26 Tab 2 sensors are grouped into **6 Overlay Groups + 4 `t-0` Markers** with explicit grouping remarks. To hide the `Multi-Event Overlay Mean |Z|` line without deleting it, click the chart's **Funnel (`Chart Filters`)** icon and uncheck it (or hide the column).
- **Q: Can the formula help operators find the optimum "Sweet Spot" to run the turbine instead of only avoiding Manufacturer limits?**
  - **A:** Yes—**Tab 6 (`6_Sweet_Spot_Operating_Guide`)** uses $\hat{Y}_i$ as the dynamic optimum target for the current speed/load and $\hat{Y}_i \pm 2\sigma_r$ as the tight **Green Sweet-Spot Band**, alongside machine-level **Golden Operating Regimes** (`HP/LP Speed`, `IGV`, `SRV/FCV`, `TTXS < 18°C`, `Seal Filter DP < 1.2 bar`) and a live Excel calculator.

### 4. Full 158-Sensor Mapping, Database & REST API Scenarios
- **Q: How are all 158 sensors stored in the local database with PTTEP/BORF/GTG/GT-2420A hierarchy and exposed to the frontend Sunburst chart?**
  - **A:** All 158 sensors are classified into 5 Precursor Families (`A–E`) and 17 Sub-Clusters (Tab 8 & [`ALL_158_SENSORS_PRECURSOR_FAMILIES.md`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/ALL_158_SENSORS_PRECURSOR_FAMILIES.md)), stored in a normalized 10-table schema in [`data/operating_limits.db`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/data/operating_limits.db) (documented in [`DATABASE_ERD.md`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/DATABASE_ERD.md)), and served via **`GET /module/sunburst/{field}/{equipment_name}`** (e.g., `/module/sunburst/borf/GT-2420A`) returning the 4-level nested JSON payload ready for frontend Sunburst rendering.

---

## 🧪 Verification & Automated Tests

```powershell
python -m pytest tests/ -v
```

---

## ❓ Troubleshooting & FAQ

1. **SSL Certificate Verification Error:** Set `"verify_ssl": false` in `config/config.json` for internal PTTEP root certificates.
2. **MS SQL Server Connection Failure:** When running outside the corporate network, the framework automatically falls back to [`data/operating_limits.db`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/data/operating_limits.db).
3. **Authentication Type:** Switch `"auth_type": "ntlm"` in `config/config.json` if Basic Auth is disabled on PI Web API.
4. **Excel File Locked (`PermissionError`):** Close open Excel workbooks before re-running generator scripts; `generate_trip_focused_workbook.py` also writes a backup copy to `GT2420A_Trip_Focused_Monitoring_v2_SweetSpot.xlsx` and `reports/`.
