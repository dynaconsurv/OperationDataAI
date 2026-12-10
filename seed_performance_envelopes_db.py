"""
Precompute 2D Gaussian KDE Performance Envelope density grids (50x50 normalized 0..1)
for all 158 GT-2420A sensors against the primary operating load/speed reference axis
(`HP Shaft Magnetic Speed Pick Up`, running state > 3500 RPM) and persist them directly
into `data/operating_limits.db` (`sensor_performance_envelopes` and `sensor_correlated_pairs`).

Output format matches HybridPdM's `custom_symbol/sym-perfenvelope.js` Plotly contour symbol.
"""

import datetime as dt
import json
import re
import warnings
from pathlib import Path
import numpy as np
import pandas as pd
import openpyxl

warnings.filterwarnings("ignore")

from src.config_manager import ConfigManager
from src.module1_pi_ingestion.sql_storage import (
    EquipmentRecord,
    SQLStorageManager,
    SensorCatalogRecord,
    SensorCorrelatedPairRecord,
    SensorPerformanceEnvelopeRecord,
)

PROJECT_ROOT = Path(__file__).resolve().parent
PARQUET_PATH = PROJECT_ROOT / "data" / "historical_data.parquet"
WORKBOOK_PATH = PROJECT_ROOT / "GT2420A_Trip_Focused_Monitoring.xlsx"
X_AXIS_AF_PATH = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\HP Shaft Magnetic Speed Pick Up"
X_AXIS_UNIT = "RPM"
GRID_SIZE = 50
MAX_KDE_SAMPLES = 3000


def compute_density_grid(x_vals: np.ndarray, y_vals: np.ndarray, grid_size: int = GRID_SIZE):
    """Compute normalized 2D density grid [0.0..1.0] for Plotly contour rendering.
    Returns (x_list, y_list, z_matrix_2d, xmin, xmax, ymin, ymax).
    """
    # Clip extreme 0.5% - 99.5% outliers so sensor spikes don't crush the healthy envelope
    x_lo, x_hi = np.percentile(x_vals, [0.5, 99.5])
    y_lo, y_hi = np.percentile(y_vals, [0.5, 99.5])
    mask = (x_vals >= x_lo) & (x_vals <= x_hi) & (y_vals >= y_lo) & (y_vals <= y_hi)
    x = x_vals[mask] if mask.sum() >= 50 else x_vals
    y = y_vals[mask] if mask.sum() >= 50 else y_vals

    xmin, xmax = float(x.min()), float(x.max())
    ymin, ymax = float(y.min()), float(y.max())

    # Guard against constant sensors (zero variance)
    if abs(xmax - xmin) < 1e-6:
        xmin -= 1.0
        xmax += 1.0
    if abs(ymax - ymin) < 1e-6:
        ymin -= 1.0
        ymax += 1.0

    x_lin = np.linspace(xmin, xmax, grid_size)
    y_lin = np.linspace(ymin, ymax, grid_size)

    try:
        from scipy.stats import gaussian_kde

        # Add tiny jitter if near-collinear/constant to avoid LinAlgError
        x_j = x + np.random.default_rng(42).normal(0, (xmax - xmin) * 1e-4, size=len(x))
        y_j = y + np.random.default_rng(43).normal(0, (ymax - ymin) * 1e-4, size=len(y))
        xi, yi = np.meshgrid(x_lin, y_lin)  # shape (grid_size, grid_size): row=y, col=x for Plotly
        positions = np.vstack([xi.ravel(), yi.ravel()])
        kernel = gaussian_kde(np.vstack([x_j, y_j]))
        zi = np.reshape(kernel(positions), xi.shape)
    except Exception:
        # Pure-numpy 2D histogram fallback
        H, _, _ = np.histogram2d(x, y, bins=[grid_size, grid_size], range=[[xmin, xmax], [ymin, ymax]])
        zi = H.T

    z_min, z_max = float(zi.min()), float(zi.max())
    if z_max > z_min:
        zi = (zi - z_min) / (z_max - z_min)
    else:
        zi = np.zeros_like(zi)

    x_list = [round(float(v), 4) for v in x_lin]
    y_list = [round(float(v), 4) for v in y_lin]
    z_list = [[round(float(v), 4) for v in row] for row in zi]
    return x_list, y_list, z_list, xmin, xmax, ymin, ymax


def main():
    cm = ConfigManager()
    cfg = cm.load_config()
    sql_mgr = SQLStorageManager(cfg)
    print(f"Connected to DB: {sql_mgr.active_backend} ({sql_mgr.sqlite_path})")

    print(f"Loading running-state telemetry from {PARQUET_PATH} (HP Speed > 3500 RPM)...")
    df = pd.read_parquet(PARQUET_PATH)
    running_df = df[df[X_AXIS_AF_PATH] > 3500.0].copy()
    print(f"Filtered running telemetry: {len(running_df):,} rows (from {len(df):,} total rows).")

    # Deterministic subsample for fast, smooth 2D KDE
    if len(running_df) > MAX_KDE_SAMPLES:
        kde_df = running_df.sample(n=MAX_KDE_SAMPLES, random_state=42)
    else:
        kde_df = running_df

    session = sql_mgr.get_session()
    try:
        equipment = session.query(EquipmentRecord).filter_by(name="GT-2420A").first()
        if not equipment:
            raise RuntimeError("Equipment GT-2420A not found in DB. Run seed_precursor_mapping_db.py first.")

        sensors = session.query(SensorCatalogRecord).filter_by(equipment_id=equipment.id).all()
        sensor_by_af = {s.af_path: s for s in sensors}
        sensor_by_name = {s.sensor_name.lower(): s for s in sensors}

        x_axis_sensor = sensor_by_af.get(X_AXIS_AF_PATH)
        if not x_axis_sensor:
            raise RuntimeError(f"X-axis sensor not found in DB: {X_AXIS_AF_PATH}")

        existing_envs = {
            e.sensor_id: e for e in session.query(SensorPerformanceEnvelopeRecord).all()
        }

        now_utc = dt.datetime.now(dt.timezone.utc)
        env_inserted = 0
        env_updated = 0

        for s in sensors:
            if s.af_path not in kde_df.columns:
                continue
            sub = kde_df[[X_AXIS_AF_PATH, s.af_path]].dropna()
            if len(sub) < 30:
                continue

            x_arr = sub[X_AXIS_AF_PATH].to_numpy(dtype=float)
            y_arr = sub[s.af_path].to_numpy(dtype=float)
            x_list, y_list, z_list, xmin, xmax, ymin, ymax = compute_density_grid(x_arr, y_arr, GRID_SIZE)

            rec = existing_envs.get(s.id)
            if not rec:
                rec = SensorPerformanceEnvelopeRecord(
                    sensor_id=s.id,
                    x_axis_sensor_id=x_axis_sensor.id,
                    x_axis_name=x_axis_sensor.sensor_name,
                    x_axis_unit=X_AXIS_UNIT,
                    grid_size=GRID_SIZE,
                    sample_count=len(sub),
                    x_min=xmin,
                    x_max=xmax,
                    y_min=ymin,
                    y_max=ymax,
                    x_grid_json=json.dumps(x_list),
                    y_grid_json=json.dumps(y_list),
                    z_grid_json=json.dumps(z_list),
                    updated_at=now_utc,
                )
                session.add(rec)
                env_inserted += 1
            else:
                rec.x_axis_sensor_id = x_axis_sensor.id
                rec.x_axis_name = x_axis_sensor.sensor_name
                rec.x_axis_unit = X_AXIS_UNIT
                rec.grid_size = GRID_SIZE
                rec.sample_count = len(sub)
                rec.x_min = xmin
                rec.x_max = xmax
                rec.y_min = ymin
                rec.y_max = ymax
                rec.x_grid_json = json.dumps(x_list)
                rec.y_grid_json = json.dumps(y_list)
                rec.z_grid_json = json.dumps(z_list)
                rec.updated_at = now_utc
                env_updated += 1

        # Seed top correlated pairs from Tab 3 (3_Precursor_Correlations) of the workbook
        pair_inserted = 0
        pair_updated = 0
        if WORKBOOK_PATH.exists():
            wb = openpyxl.load_workbook(WORKBOOK_PATH, read_only=True, data_only=True)
            if "3_Precursor_Correlations" in wb.sheetnames:
                ws3 = wb["3_Precursor_Correlations"]
                existing_pairs = {
                    (p.sensor_a_id, p.sensor_b_id): p
                    for p in session.query(SensorCorrelatedPairRecord).filter_by(equipment_id=equipment.id).all()
                }
                for row in ws3.iter_rows(min_row=3, values_only=True):
                    if not row or row[0] is None:
                        continue
                    name_a = str(row[2]).strip().lower()
                    name_b = str(row[4]).strip().lower()
                    sa = sensor_by_name.get(name_a)
                    sb = sensor_by_name.get(name_b)
                    if not sa or not sb:
                        continue
                    rp = float(row[5]) if row[5] is not None else None
                    rs = float(row[6]) if row[6] is not None else None
                    lag_txt = str(row[8] or "")
                    m_lag = re.search(r"(\d+)s", lag_txt)
                    lag_sec = int(m_lag.group(1)) if m_lag else 0
                    remark = str(row[9] or "")

                    p_key = (sa.id, sb.id)
                    prec = existing_pairs.get(p_key)
                    if not prec:
                        prec = SensorCorrelatedPairRecord(
                            equipment_id=equipment.id,
                            sensor_a_id=sa.id,
                            sensor_b_id=sb.id,
                            pearson_r=rp,
                            spearman_rho=rs,
                            optimal_lag_sec=lag_sec,
                            coupling_remark=remark,
                            updated_at=now_utc,
                        )
                        session.add(prec)
                        existing_pairs[p_key] = prec
                        pair_inserted += 1
                    else:
                        prec.pearson_r = rp
                        prec.spearman_rho = rs
                        prec.optimal_lag_sec = lag_sec
                        prec.coupling_remark = remark
                        prec.updated_at = now_utc
                        pair_updated += 1
            wb.close()

        session.commit()
        print(
            f"Performance Envelope DB seeding complete!\n"
            f"  sensor_performance_envelopes: {env_inserted} inserted, {env_updated} updated (Total: {env_inserted + env_updated})\n"
            f"  sensor_correlated_pairs:      {pair_inserted} inserted, {pair_updated} updated (Total: {pair_inserted + pair_updated})"
        )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    main()
