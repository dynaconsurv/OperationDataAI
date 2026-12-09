"""
Seed the local SQLite database (data/operating_limits.db) with the full normalized
Asset Ownership Hierarchy (PTTEP -> BORF Field -> GTG -> GT-2420A) and the complete
158-sensor Precursor Family & Functional Sub-Cluster mapping from Tab 8
(`8_All_158_Precursor_Families`) of `GT2420A_Trip_Focused_Monitoring.xlsx`.
"""

import datetime as dt
import re
from pathlib import Path
import openpyxl

from src.config_manager import ConfigManager
from src.module1_pi_ingestion.sql_storage import (
    EquipmentRecord,
    EquipmentTypeRecord,
    FieldRecord,
    FunctionalSubClusterRecord,
    OperatorRecord,
    PrecursorFamilyRecord,
    SQLStorageManager,
    SensorCatalogRecord,
    SubsystemRecord,
)

PROJECT_ROOT = Path(__file__).resolve().parent
WORKBOOK_PATH = PROJECT_ROOT / "GT2420A_Trip_Focused_Monitoring.xlsx"


def parse_events_count(ev_str: str) -> int:
    if not ev_str:
        return 0
    m = re.match(r"^\s*(\d+)\s+event", str(ev_str))
    return int(m.group(1)) if m else 0


def main():
    if not WORKBOOK_PATH.exists():
        raise FileNotFoundError(f"Workbook not found: {WORKBOOK_PATH}")

    cm = ConfigManager()
    cfg = cm.load_config()
    sql_mgr = SQLStorageManager(cfg)
    print(f"Connected to DB backend: {sql_mgr.active_backend} ({sql_mgr.sqlite_path})")

    wb = openpyxl.load_workbook(WORKBOOK_PATH, read_only=True, data_only=True)
    ws = wb["8_All_158_Precursor_Families"]

    rows = list(ws.iter_rows(min_row=4, values_only=True))
    wb.close()
    print(f"Loaded {len(rows)} sensor rows from Tab 8 (8_All_158_Precursor_Families).")

    session = sql_mgr.get_session()
    try:
        # 1. Operator: PTTEP
        operator = session.query(OperatorRecord).filter_by(code="PTTEP").first()
        if not operator:
            operator = OperatorRecord(
                code="PTTEP",
                name="PTTEP (PTT Exploration and Production)",
                country="MALAYSIA",
            )
            session.add(operator)
            session.flush()

        # 2. Field: BORF
        field = session.query(FieldRecord).filter_by(operator_id=operator.id, code="BORF").first()
        if not field:
            field = FieldRecord(
                operator_id=operator.id,
                code="BORF",
                name="BORF Field",
            )
            session.add(field)
            session.flush()

        # 3. Equipment Type: GTG
        eq_type = session.query(EquipmentTypeRecord).filter_by(code="GTG").first()
        if not eq_type:
            eq_type = EquipmentTypeRecord(
                code="GTG",
                name="Gas Turbine Generator",
                description="Industrial Gas Turbine Generator / Compressor Drive Package",
            )
            session.add(eq_type)
            session.flush()

        # 4. Equipment: GT-2420A
        equipment = session.query(EquipmentRecord).filter_by(field_id=field.id, name="GT-2420A").first()
        if not equipment:
            equipment = EquipmentRecord(
                field_id=field.id,
                equipment_type_id=eq_type.id,
                name="GT-2420A",
                af_root_path=r"MALAYSIA\BORF\GTG\GT-2420A",
                description="GT-2420A Gas Turbine Package at BORF Field operated by PTTEP",
            )
            session.add(equipment)
            session.flush()

        # Caches for lookup/upsert
        subsystem_cache = {
            s.name: s for s in session.query(SubsystemRecord).filter_by(equipment_id=equipment.id).all()
        }
        family_cache = {
            f.name: f for f in session.query(PrecursorFamilyRecord).all()
        }
        subcluster_cache = {
            (sc.family_id, sc.name): sc for sc in session.query(FunctionalSubClusterRecord).all()
        }
        sensor_cache = {
            sn.af_path: sn for sn in session.query(SensorCatalogRecord).filter_by(equipment_id=equipment.id).all()
        }

        now_utc = dt.datetime.now(dt.timezone.utc)
        inserted = 0
        updated = 0

        for r in rows:
            if not r or r[0] is None:
                continue
            (
                catalog_no,
                fam_name,
                sub_cluster_name,
                overlay_group,
                watchdog_tier,
                subsystem_name,
                sensor_name,
                af_path,
                ev_str,
                avg_lead,
                max_z,
                why_remark,
                b0,
                sd_r,
                eq_formula,
                z_formula,
            ) = r[:16]

            fam_name = str(fam_name).strip()
            sub_cluster_name = str(sub_cluster_name).strip()
            subsystem_name = str(subsystem_name).strip()
            sensor_name = str(sensor_name).strip()
            af_path = str(af_path).strip()

            # Upsert Precursor Family
            fam_code = fam_name.split(".")[0].strip()
            fam_obj = family_cache.get(fam_name)
            if not fam_obj:
                fam_obj = PrecursorFamilyRecord(
                    code=fam_code,
                    name=fam_name,
                    description=f"Precursor Family {fam_code}: {fam_name}",
                )
                session.add(fam_obj)
                session.flush()
                family_cache[fam_name] = fam_obj

            # Upsert Functional Sub-Cluster
            sc_key = (fam_obj.id, sub_cluster_name)
            sc_obj = subcluster_cache.get(sc_key)
            sc_code = sub_cluster_name.split(".")[0].strip()
            if not sc_obj:
                sc_obj = FunctionalSubClusterRecord(
                    family_id=fam_obj.id,
                    code=sc_code,
                    name=sub_cluster_name,
                    overlay_group=str(overlay_group or ""),
                    grouping_remark=str(why_remark or ""),
                )
                session.add(sc_obj)
                session.flush()
                subcluster_cache[sc_key] = sc_obj
            else:
                sc_obj.overlay_group = str(overlay_group or "")
                sc_obj.grouping_remark = str(why_remark or "")

            # Upsert Subsystem
            sub_obj = subsystem_cache.get(subsystem_name)
            if not sub_obj:
                sub_obj = SubsystemRecord(
                    equipment_id=equipment.id,
                    name=subsystem_name,
                )
                session.add(sub_obj)
                session.flush()
                subsystem_cache[subsystem_name] = sub_obj

            # Upsert Sensor
            is_top26 = str(watchdog_tier).startswith("Tier 1")
            ev_cnt = parse_events_count(ev_str)

            sn_obj = sensor_cache.get(af_path)
            if not sn_obj:
                sn_obj = SensorCatalogRecord(
                    equipment_id=equipment.id,
                    subsystem_id=sub_obj.id,
                    sub_cluster_id=sc_obj.id,
                    catalog_no=int(catalog_no),
                    sensor_name=sensor_name,
                    af_path=af_path,
                    watchdog_tier=str(watchdog_tier),
                    is_top26_watchdog=is_top26,
                    events_triggered_count=ev_cnt,
                    events_triggered_list=str(ev_str or ""),
                    avg_lead_time_min=float(avg_lead or 0.0),
                    max_pre_trip_z=float(max_z or 0.0),
                    intercept_b0=float(b0) if b0 is not None else None,
                    residual_std=float(sd_r) if sd_r is not None else None,
                    expected_formula=str(eq_formula or ""),
                    zscore_formula=str(z_formula or ""),
                    updated_at=now_utc,
                )
                session.add(sn_obj)
                sensor_cache[af_path] = sn_obj
                inserted += 1
            else:
                sn_obj.subsystem_id = sub_obj.id
                sn_obj.sub_cluster_id = sc_obj.id
                sn_obj.catalog_no = int(catalog_no)
                sn_obj.sensor_name = sensor_name
                sn_obj.watchdog_tier = str(watchdog_tier)
                sn_obj.is_top26_watchdog = is_top26
                sn_obj.events_triggered_count = ev_cnt
                sn_obj.events_triggered_list = str(ev_str or "")
                sn_obj.avg_lead_time_min = float(avg_lead or 0.0)
                sn_obj.max_pre_trip_z = float(max_z or 0.0)
                sn_obj.intercept_b0 = float(b0) if b0 is not None else None
                sn_obj.residual_std = float(sd_r) if sd_r is not None else None
                sn_obj.expected_formula = str(eq_formula or "")
                sn_obj.zscore_formula = str(z_formula or "")
                sn_obj.updated_at = now_utc
                updated += 1

        session.commit()
        print(
            f"Database seeding complete!\n"
            f"  Operators: 1 (PTTEP)\n"
            f"  Fields: 1 (BORF)\n"
            f"  Equipment Types: 1 (GTG)\n"
            f"  Equipment: 1 (GT-2420A)\n"
            f"  Subsystems: {len(subsystem_cache)}\n"
            f"  Precursor Families: {len(family_cache)}\n"
            f"  Functional Sub-Clusters: {len(subcluster_cache)}\n"
            f"  Sensors: {inserted} inserted, {updated} updated (Total: {len(sensor_cache)})"
        )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    main()
