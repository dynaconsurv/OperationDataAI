"""
Precompute direct 2-sensor (Sensor A on X-axis vs. Sensor B on Y-axis) 2D Gaussian KDE
Performance Envelope density grids (50x50 normalized 0..1) and persist them directly into
`data/operating_limits.db` (`sensor_pair_envelopes` and `sensor_correlated_pairs`).

Covers:
  1. All 80 recommended correlated pairs from Tab 3 (`3_Precursor_Correlations`)
  2. Top correlated peer pairs for every one of the 158 sensors from `models/gt2420a_digital_twin.pkl`
"""

import datetime as dt
import json
import re
import warnings
from pathlib import Path
import joblib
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
    SensorPairEnvelopeRecord,
)

PROJECT_ROOT = Path(__file__).resolve().parent
PARQUET_PATH = PROJECT_ROOT / "data" / "historical_data.parquet"
MODEL_PATH = PROJECT_ROOT / "models" / "gt2420a_digital_twin.pkl"
WORKBOOK_PATH = PROJECT_ROOT / "GT2420A_Trip_Focused_Monitoring.xlsx"
HP_SPEED_COL = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\HP Shaft Magnetic Speed Pick Up"
GRID_SIZE = 50
MAX_KDE_SAMPLES = 3000


def compute_density_grid(x_vals: np.ndarray, y_vals: np.ndarray, grid_size: int = GRID_SIZE):
    """Compute normalized 2D density grid [0.0..1.0] for direct Sensor A (X) vs Sensor B (Y)."""
    x_lo, x_hi = np.percentile(x_vals, [0.5, 99.5])
    y_lo, y_hi = np.percentile(y_vals, [0.5, 99.5])
    mask = (x_vals >= x_lo) & (x_vals <= x_hi) & (y_vals >= y_lo) & (y_vals <= y_hi)
    x = x_vals[mask] if mask.sum() >= 50 else x_vals
    y = y_vals[mask] if mask.sum() >= 50 else y_vals

    xmin, xmax = float(x.min()), float(x.max())
    ymin, ymax = float(y.min()), float(y.max())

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

        rng = np.random.default_rng(42)
        x_j = x + rng.normal(0, (xmax - xmin) * 1e-4, size=len(x))
        y_j = y + rng.normal(0, (ymax - ymin) * 1e-4, size=len(y))
        xi, yi = np.meshgrid(x_lin, y_lin)  # row=y (Sensor B), col=x (Sensor A)
        positions = np.vstack([xi.ravel(), yi.ravel()])
        kernel = gaussian_kde(np.vstack([x_j, y_j]))
        zi = np.reshape(kernel(positions), xi.shape)
    except Exception:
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
    running_df = df[df[HP_SPEED_COL] > 3500.0].copy()
    print(f"Filtered running telemetry: {len(running_df):,} rows (from {len(df):,} total rows).")

    kde_df = running_df.sample(n=min(MAX_KDE_SAMPLES, len(running_df)), random_state=42)

    session = sql_mgr.get_session()
    try:
        equipment = session.query(EquipmentRecord).filter_by(name="GT-2420A").first()
        if not equipment:
            raise RuntimeError("Equipment GT-2420A not found in DB. Run seed_precursor_mapping_db.py first.")

        sensors = session.query(SensorCatalogRecord).filter_by(equipment_id=equipment.id).all()
        sensor_by_af = {s.af_path: s for s in sensors}
        sensor_by_name = {s.sensor_name.lower(): s for s in sensors}
        now_utc = dt.datetime.now(dt.timezone.utc)

        # Collect unique unordered pairs (sa, sb) to precompute
        pair_set = {}  # (min_id, max_id) -> (sa, sb)

        # 1. All 80 pairs from Tab 3 (3_Precursor_Correlations) + upsert correlation metadata
        existing_corr = {
            (p.sensor_a_id, p.sensor_b_id): p
            for p in session.query(SensorCorrelatedPairRecord).filter_by(equipment_id=equipment.id).all()
        }
        if WORKBOOK_PATH.exists():
            wb = openpyxl.load_workbook(WORKBOOK_PATH, read_only=True, data_only=True)
            if "3_Precursor_Correlations" in wb.sheetnames:
                ws3 = wb["3_Precursor_Correlations"]
                for row in ws3.iter_rows(min_row=3, values_only=True):
                    if not row or row[0] is None:
                        continue
                    sa = sensor_by_name.get(str(row[2]).strip().lower())
                    sb = sensor_by_name.get(str(row[4]).strip().lower())
                    if not sa or not sb or sa.id == sb.id:
                        continue
                    key_u = (min(sa.id, sb.id), max(sa.id, sb.id))
                    pair_set[key_u] = (sa, sb)

                    rp = float(row[5]) if row[5] is not None else None
                    rs = float(row[6]) if row[6] is not None else None
                    m_lag = re.search(r"(\d+)s", str(row[8] or ""))
                    lag_sec = int(m_lag.group(1)) if m_lag else 0
                    remark = str(row[9] or "")

                    if (sa.id, sb.id) not in existing_corr:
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
                        existing_corr[(sa.id, sb.id)] = prec
            wb.close()

        # 2. Also add top-2 Digital Twin peer pairs for all 158 sensors so every sensor has direct 2-sensor envelopes
        if MODEL_PATH.exists():
            twin = joblib.load(MODEL_PATH)
            peer_map = twin.get("peer_map", {})
            for s_af, peers in peer_map.items():
                sa = sensor_by_af.get(s_af)
                if not sa:
                    continue
                for p_af in peers[:2]:
                    sb = sensor_by_af.get(p_af)
                    if not sb or sa.id == sb.id:
                        continue
                    key_u = (min(sa.id, sb.id), max(sa.id, sb.id))
                    if key_u not in pair_set:
                        pair_set[key_u] = (sa, sb)
                    if (sa.id, sb.id) not in existing_corr and (sb.id, sa.id) not in existing_corr:
                        if sa.af_path in kde_df.columns and sb.af_path in kde_df.columns:
                            rp = float(kde_df[sa.af_path].corr(kde_df[sb.af_path], method="pearson"))
                            rs = float(kde_df[sa.af_path].corr(kde_df[sb.af_path], method="spearman"))
                            if not np.isnan(rp):
                                prec = SensorCorrelatedPairRecord(
                                    equipment_id=equipment.id,
                                    sensor_a_id=sa.id,
                                    sensor_b_id=sb.id,
                                    pearson_r=rp,
                                    spearman_rho=rs if not np.isnan(rs) else rp,
                                    optimal_lag_sec=0,
                                    coupling_remark="Digital Twin Top Peer Pair",
                                    updated_at=now_utc,
                                )
                                session.add(prec)
                                existing_corr[(sa.id, sb.id)] = prec

        print(f"Precomputing direct 2-sensor (Sensor A vs Sensor B) KDE grids for {len(pair_set)} unique pairs...")
        existing_pair_envs = {
            (e.sensor_a_id, e.sensor_b_id): e
            for e in session.query(SensorPairEnvelopeRecord).filter_by(equipment_id=equipment.id).all()
        }

        inserted = 0
        updated = 0
        for (sa, sb) in pair_set.values():
            if sa.af_path not in kde_df.columns or sb.af_path not in kde_df.columns:
                continue
            sub = kde_df[[sa.af_path, sb.af_path]].dropna()
            if len(sub) < 30:
                continue

            x_arr = sub[sa.af_path].to_numpy(dtype=float)
            y_arr = sub[sb.af_path].to_numpy(dtype=float)
            x_list, y_list, z_list, xmin, xmax, ymin, ymax = compute_density_grid(x_arr, y_arr, GRID_SIZE)

            rec = existing_pair_envs.get((sa.id, sb.id)) or existing_pair_envs.get((sb.id, sa.id))
            if not rec:
                rec = SensorPairEnvelopeRecord(
                    equipment_id=equipment.id,
                    sensor_a_id=sa.id,
                    sensor_b_id=sb.id,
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
                existing_pair_envs[(sa.id, sb.id)] = rec
                inserted += 1
            else:
                rec.sensor_a_id = sa.id
                rec.sensor_b_id = sb.id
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
                updated += 1

        session.commit()
        print(
            f"Direct 2-Sensor Pair Envelope DB seeding complete!\n"
            f"  sensor_pair_envelopes:   {inserted} inserted, {updated} updated (Total: {inserted + updated})\n"
            f"  sensor_correlated_pairs: {len(existing_corr)} total pairs in DB"
        )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    main()
