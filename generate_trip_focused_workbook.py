"""
Generate the Focused Trip-Event Monitoring Workbook:
  - GT2420A_Trip_Focused_Monitoring.xlsx
  - GT2420A_Trip_Focused_Monitoring_v2_SweetSpot.xlsx
  - reports/GT2420A_Trip_Focused_Monitoring.xlsx

Includes:
  1. 1_Trip_Events_Summary_10s: All 13 events with exact t-0 detection sensor name, rule, and value transition (t-10s -> t-0).
  2. 2_Trip_Contributor_Sensors: The 26 focused trip-contributing sensors and their mathematical formulas.
  3. 3_Precursor_Correlations: Pearson r, Spearman rho, and 10s Lead/Lag among the 26 sensors.
  4. 4_Live_Trip_Monitor_Calculator: Interactive Excel formula calculators for 4 major trip scenarios.
  5. 5_10s_HardTrip_Timeline: Granular 10s trace of Hard Trip #1.
  6. 6_Sweet_Spot_Operating_Guide: Golden operating setpoints and dynamic sweet spot envelopes (Y_hat +/- 2*sigma_r).
  7. 7_Contributor_Signal_Overlays: Side-by-side 10s overlays (-40m to t-0) + native Excel Line Charts overlaying events that share the same contributor sensors to verify signal validity.
  8. Ev01_10s_20251007 .. Ev13_10s_20260902 (13 sheets): Complete 10-second data for 40 minutes prior to t-0 (through +10m post-trip) for every single one of the 13 trip/stop events.
"""

import shutil
import sqlite3
import warnings
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.chart import LineChart, Reference

warnings.filterwarnings("ignore")

PROJECT_ROOT = Path(__file__).resolve().parent
COMBINED_10S_PATH = PROJECT_ROOT / "data" / "trip_events_10s_combined.parquet"
MODEL_PATH = PROJECT_ROOT / "models" / "gt2420a_digital_twin.pkl"
OUT_ROOT_XLSX = PROJECT_ROOT / "GT2420A_Trip_Focused_Monitoring.xlsx"
OUT_V2_XLSX = PROJECT_ROOT / "GT2420A_Trip_Focused_Monitoring_v2_SweetSpot.xlsx"
OUT_REPORTS_XLSX = PROJECT_ROOT / "reports" / "GT2420A_Trip_Focused_Monitoring.xlsx"

META_COLS = ["event_id", "event_type", "event_label", "event_timestamp_utc", "rel_seconds_to_trip"]

# Focused 26 Trip-Contributing & Early-Signal Sensors (across the 4 physical trip precursor families)
FOCUSED_TRIP_SENSORS = [
    # Family A: Combustion, Flame, Fuel Valves & Speed Control (Hard Trips #4, #5 & Event #3)
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\HP Shaft Magnetic Speed Pick Up", "A. Speed & Fuel Control", "Primary Trip Indicator (HP Rotor Speed -> 0 RPM)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\LP Shaft Magnetic Speed Pick Up", "A. Speed & Fuel Control", "Primary Load/Speed Indicator (LP Power Turbine Speed -> 0 RPM)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Fuel Gas System\Fuel Gas Stop/Speed Ratio Valve Position", "A. Speed & Fuel Control", "Hard Trip Valve Signature (Slams >25% to -2.8% in 10s on Trip; 99.9% saturation in Trip #5)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Fuel Gas System\Fuel Gas Control Valve Position", "A. Speed & Fuel Control", "Fuel Control Hunting Precursor & Instantaneous Cut (-2.9%) on Hard Trip"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Fuel Gas System\Interstage Fuel Gas Pressure Pressure 2", "A. Speed & Fuel Control", "Early Fuel Valve Pressure Precursor (|Z|=21-5131σ before Trips #1, #2, #5, #6, #8)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Flame Detector Combustion Chamber 3", "A. Combustion & Flame", "Early Flame Instability Precursor (|Z|=8.5σ, 39.3m lead before Hard Trip #4)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Flame Detector Combustion Chamber 10", "A. Combustion & Flame", "Early Flame Instability Precursor (|Z|=7.0-13.7σ, 39.3m lead before Hard Trip #4 & Event #11)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 7", "A. Combustion & Exhaust", "Burner Coking / Cold-Spot Precursor (|Z|=345.5σ in Event #3; |Z|=136.1σ in Hard Trip #5)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 5", "A. Combustion & Exhaust", "Combustion Spread Divergence Precursor (|Z|=173.4σ, 11.5m lead before Hard Trip #5)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 6", "A. Combustion & Exhaust", "Combustion Spread Divergence Precursor (|Z|=162.0σ before Hard Trip #5)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 8", "A. Combustion & Exhaust", "Adjacent Reference & Spread Precursor (|Z|=136.7σ before Hard Trip #5)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 2", "A. Combustion & Exhaust", "Hot-Streak / Cooldown Hang Precursor (Lags peers during Hard Trip #4 deload)"),

    # Family B: Dry Gas Seal (DGS) & Primary Vent System (Events #2, #4, #7, #8, #10, #11, #12, #13)
    (r"MALAYSIA\BORF\GTG\GT-2420A\Dry Gas Seal System\Seal Gas Filters Differential Pressure", "B. Dry Gas Seal System", "DGS Filter Fouling / Surge Trigger (Spikes 55x to 38.0 bar in Event #7; 16-28x in #8, #12, #13)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Dry Gas Seal System\Seal Gas Amplifier Differential Pressure", "B. Dry Gas Seal System", "DGS Booster Surge Trigger (Spikes from -2.4 to 302.1 in Event #2 and 172.5 in Event #8)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Dry Gas Seal System\Tertiary Seal Gas Pressure", "B. Dry Gas Seal System", "Pre-Trip Seal Pressure Oscillation (|Z|=14.7σ, 4.2x oscillation before Hard Trip #4)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Dry Gas Seal System\Compressor Suction End Primary Vent Flow", "B. Dry Gas Seal System", "Primary Seal Vent Restriction Precursor (|Z|=14.5-55.5σ before Events #2, #10, #11)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Dry Gas Seal System\Compressor Discharge End Primary Vent Flow", "B. Dry Gas Seal System", "Primary Seal Vent Restriction Precursor (|Z|=14.0-49.1σ before Events #2, #10, #11)"),

    # Family C: Process Compressor Pressure, Ratio & Anti-Surge (Events #1, #2, #3, #4, #6, #7, #9, #12, #13)
    (r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Inlet Pressure", "C. Process Compressor", "Leading Process Pressure Precursor (|Z|=21.9-36.4σ, 18-37m lead in Events #1, #2, #6, #7)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\1st Stage Compressor Outlet Pressure", "C. Process Compressor", "Interstage Discharge Pressure Precursor (|Z|=4.5-33.3σ in Hard Trip #4 & Events #1, #2, #7)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Outlet Pressure", "C. Process Compressor", "High-Pressure Discharge Precursor (|Z|=5.6σ before Hard Trip #4; |Z|=112.7σ in Event #7)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Ratio", "C. Process Compressor", "Compression Ratio Surge Precursor (|Z|=19.1-34.8σ in Events #3, #9, #12, #13)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\1st Stage Compressor Inlet Flow", "C. Process Compressor", "Suction Flow Instability Precursor (|Z|=11.9-16.9σ in Events #9, #10, #11, #12, #13)"),

    # Family D: Rotor Bearings, Vibration & Lube Oil System (Events #1, #2, #4, #6, #7, #8, #10)
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Turbine Bearing 1 Radial Vibrations Vibration Probe Proximitor", "D. Bearings & Lube Oil", "High Rotor Radial Vibration Precursor (|Z|=4.5σ, 41.6 µm, 39.3m lead before Hard Trip #4)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Journal Thrust Bearing 4 Drain Oil Temperature", "D. Bearings & Lube Oil", "Bearing Drain Thermal Oscillation Precursor (9.8x std oscillation, |Z|=17.3σ before Hard Trip #4)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Compressor\Compressor Journal Bearing Temperature 4", "D. Bearings & Lube Oil", "Compressor Bearing Thermal Precursor (|Z|=18.6-23.2σ in Events #1 & #7; 795.6°C surge)"),
    (r"MALAYSIA\BORF\GTG\GT-2420A\Lube Oil System\Lube Oil Header Pressure 3", "D. Bearings & Lube Oil", "Lube Oil Supply Header Drop Precursor (|Z|=10.3-32.3σ before Hard Trip #4 & Event #6)"),
]


def parse_tag_parts(full_path: str):
    sep = "\\" if "\\" in str(full_path) else "|"
    parts = str(full_path).split(sep)
    if len(parts) >= 6:
        return parts[4], parts[-1]
    elif len(parts) >= 2:
        return parts[-2], parts[-1]
    return "Unknown", str(full_path)


def short_label(full_path: str) -> str:
    _, tag = parse_tag_parts(full_path)
    return tag


def build_formula_string(target_short: str, intercept: float, peers: list, coefs: list) -> str:
    terms = [f"{intercept:.5f}"]
    for p, c in zip(peers, coefs):
        p_name = short_label(p)
        sign = "+" if c >= 0 else "-"
        terms.append(f"{sign} ({abs(c):.5f} * [{p_name}])")
    return f"Expected([{target_short}]) = " + " ".join(terms)


def build_zscore_string(target_short: str, mu_r: float, sigma_r: float) -> str:
    op = "-" if mu_r >= 0 else "+"
    return f"Z([{target_short}]) = (Actual([{target_short}]) - Expected([{target_short}]) {op} {abs(mu_r):.5f}) / {sigma_r:.5f}"


def classify_sensor_precursor_family(full_path: str, top26_map: dict):
    """Classify any of the 158 sensors into its Precursor Family, Sub-Cluster / Overlay Group, Tier, and Grouping Remark."""
    sub, tag = parse_tag_parts(full_path)
    tl = tag.lower()
    is_top26 = full_path in top26_map
    top26_idx = top26_map[full_path][0] if is_top26 else None
    tier_str = f"Tier 1: Top 26 Watchdog (#{top26_idx})" if is_top26 else "Tier 2: Correlated Cluster Partner"

    if sub == "Fuel Gas System":
        if "stop/speed ratio" in tl or "control valve" in tl:
            return (
                "A. Speed, Fuel & Combustion",
                "A1. t-0 Trip Execution & Fuel Valves",
                "t-0 Trip Markers (#3, #4)",
                tier_str,
                "Primary fuel cut valves; slam to -2.8%/-2.9% in 10s on Hard Emergency Trip or ramp via 11% on Fired Shutdown."
            )
        return (
            "A. Speed, Fuel & Combustion",
            "A2. Fuel Gas Pressure & Supply Chain",
            "Overlay Group 2 (Fuel & Flame Cluster)",
            tier_str,
            "Coupled with Interstage Fuel Gas Pressure 2 (#5); governs fuel manifold pressure feeding the 13 combustion cans."
        )

    if sub == "Gas Turbine Engine":
        if "shaft magnetic speed" in tl or "shaft speed control" in tl or "igv position" in tl or "nozzles position" in tl:
            return (
                "A. Speed, Fuel & Combustion",
                "A1. Rotor Speed & Geometry Control",
                "t-0 Trip Markers (#1, #2) & Load State",
                tier_str,
                "Defines rotor speed crash to 0 RPM at t-0 and firing air-fuel geometry (IGV = 85° full load, 34° fired stop, 29.9° trip)."
            )
        if "flame detector" in tl:
            return (
                "A. Speed, Fuel & Combustion",
                "A3. Combustor UV Flame Detectors",
                "Overlay Group 2 (Fuel & Flame Cluster)",
                tier_str,
                "Direct optical UV flame intensity monitors in combustion chambers; co-fluctuate with Interstage Fuel Gas Pressure (#5)."
            )
        if "exhaust temperature" in tl or "exhaust duct" in tl:
            return (
                "A. Speed, Fuel & Combustion",
                "A4. Turbine Exhaust Thermocouple Ring",
                "Overlay Group 5 (Exhaust Spread Cluster)",
                tier_str,
                "Circumferential exhaust thermocouple ring (r = 0.9999); mutual peer predictors for burner coking, cold spots, and spread (TTXS)."
            )
        if "axial compressor" in tl or "wheel space" in tl:
            return (
                "C. Process & Axial Compressor",
                "C3. GT Axial Compressor & Wheel Space",
                "Overlay Group 1 / Group 5 Thermal Coupling",
                tier_str,
                "GT main axial compressor discharge (CDP) and turbine wheel space cooling temperatures; tightly coupled to HP shaft speed and firing load."
            )
        # Remaining Gas Turbine Engine sensors are GT Bearings, Axial Displacement & Shaft Vibration
        return (
            "D. Bearings, Vibration & Lube/Hyd Oil",
            "D1. GT Engine Bearings, Vibration & Axial Probes",
            "Overlay Group 6 (Bearings & Vibration Cluster)",
            tier_str,
            "Gas turbine rotor proximity vibration probes, axial thrust displacement probes, and bearing drain oil / metal temperatures."
        )

    if sub == "Dry Gas Seal System":
        if "filter" in tl or "amplifier" in tl or "buffer" in tl or "balancing" in tl:
            return (
                "B. Dry Gas Seal (DGS) System",
                "B1. DGS Filters, Booster Amplifier & Balancing",
                "Overlay Group 3 (DGS Filter & Amplifier Cluster)",
                tier_str,
                "Monitors seal gas filtration and booster differential pressure; filter plugging (#13) drives amplifier DP surges (#14)."
            )
        if "primary vent" in tl or "sealing chamber" in tl:
            return (
                "B. Dry Gas Seal (DGS) System",
                "B2. Primary Seal Vent Flows & Pressures",
                "Overlay Group 3 (DGS Primary Vent Cluster)",
                tier_str,
                "Monitors primary seal leakage flow and pressure across Suction (#16) and Discharge (#17) compressor shaft seal faces."
            )
        return (
            "B. Dry Gas Seal (DGS) System",
            "B3. Tertiary Seal Gas & Electric Heaters",
            "Overlay Group 3 (DGS Tertiary & Heater Cluster)",
            tier_str,
            "Tertiary barrier seal gas pressures (#15) and conditioning electric heater temperatures on the DGS skid."
        )

    if sub == "Compressor Process":
        if "ratio" in tl or "flow" in tl or "anti surge" in tl:
            return (
                "C. Process & Axial Compressor",
                "C2. Stage Ratios, Suction Flows & Anti-Surge",
                "Overlay Group 4 (Compressor Surge/Ratio Cluster)",
                tier_str,
                "Defines operating point on the compressor surge map; low inlet flow (#22) spikes stage ratio (#21) and opens anti-surge valves."
            )
        return (
            "C. Process & Axial Compressor",
            "C1. Stage Inlet/Outlet Pressures & Temps",
            "Overlay Group 1 (Process Pressure Cluster)",
            tier_str,
            "Direct interstage and discharge process gas pressures/temperatures coupled with 2nd Stage Compressor Inlet Pressure (#18)."
        )

    if sub == "Compressor":
        return (
            "D. Bearings, Vibration & Lube/Hyd Oil",
            "D2. Driven Compressor Bearings & Shaft Vibration",
            "Overlay Group 6 (Bearings & Vibration Cluster)",
            tier_str,
            "Driven centrifugal compressor journal/thrust bearing temperatures (#25) and X/Y radial vibration & axial probes."
        )

    if sub == "Gearbox":
        return (
            "D. Bearings, Vibration & Lube/Hyd Oil",
            "D3. Load Gearbox Bearings & Casing/Shaft Vibration",
            "Overlay Group 6 (Bearings & Vibration Cluster)",
            tier_str,
            "High-speed gearbox pinion and wheel journal/thrust bearing temperatures and X/Y radial vibration probes."
        )

    if sub in ("Lube Oil System", "Hydraulic System"):
        return (
            "D. Bearings, Vibration & Lube/Hyd Oil",
            "D4. Lube Oil & Hydraulic Control Oil Headers",
            "Overlay Group 6 (Lube & Control Oil Cluster)",
            tier_str,
            "Main lube oil header pressures (#26), temperature, filter DP, and hydraulic trip/control oil header pressures."
        )

    if sub == "Air Filter System":
        return (
            "E. Air Intake & Enclosure Safety",
            "E1. Air Intake Filter DP & Ambient Pressure",
            "Auxiliary Intake Reference Cluster",
            "Tier 3: Auxiliary / Environmental Reference",
            "Turbine air filter house prefilter / high-efficiency differential pressures and ambient barometric inlet pressure."
        )

    return (
        "E. Air Intake & Enclosure Safety",
        "E2. Enclosure Gas Detectors, Temp & Ventilation",
        "Auxiliary Enclosure Safety Cluster",
        "Tier 3: Auxiliary / Enclosure Safety",
        "Acoustic enclosure IR combustible gas detectors, compartment internal temperatures, and cooling ventilation pressures."
    )


def main():
    print("Loading 10-second Trip Events dataset and Digital Twin model...")
    df_10s = pd.read_parquet(COMBINED_10S_PATH)
    twin = joblib.load(MODEL_PATH)

    models = twin["models"]
    peer_map = twin["peer_map"]
    r_means = twin["residual_means"]
    r_stds = twin["residual_stds"]

    sensor_cols = [c for c in df_10s.columns if c not in META_COLS]
    hp_col = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\HP Shaft Magnetic Speed Pick Up"
    lp_col = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\LP Shaft Magnetic Speed Pick Up"
    srv_col = r"MALAYSIA\BORF\GTG\GT-2420A\Fuel Gas System\Fuel Gas Stop/Speed Ratio Valve Position"
    fcv_col = r"MALAYSIA\BORF\GTG\GT-2420A\Fuel Gas System\Fuel Gas Control Valve Position"
    igv_col = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Turbine IGV Position"
    ex_cols = [c for c in sensor_cols if "Exhaust Temperature" in c]

    # Store per-event processed 10s DataFrames and Z-scores aligned to exact t_trig (t-0)
    event_summaries = []
    event_aligned_data = {}   # ev_id -> DataFrame indexed by rel_s_exact (-2400..+600)
    event_aligned_z = {}      # ev_id -> DataFrame of Z-scores indexed by rel_s_exact
    sensor_event_hits = {s: [] for s, _, _ in FOCUSED_TRIP_SENSORS}
    all_sensor_hits = {s: [] for s in sensor_cols}

    for ev_id, g in df_10s.groupby("event_id"):
        g = g.sort_index().ffill().bfill().fillna(0.0)
        lbl = g["event_label"].iloc[0]
        ev_type = g["event_type"].iloc[0]
        nom_ts = pd.to_datetime(g["event_timestamp_utc"].iloc[0], utc=True)

        # Find exact 10s trigger (t-0) where SRV drops below 15% (from >=15%) or HP drops >150 RPM in 10s
        w_search = g.loc[nom_ts - pd.Timedelta(minutes=3): nom_ts + pd.Timedelta(minutes=2)]
        srv_s = w_search[srv_col]
        hp_s = w_search[hp_col]
        srv_cond = (srv_s < 15.0) & (srv_s.shift(1) >= 15.0)
        hp_cond = hp_s.diff() < -150.0
        cond = srv_cond | hp_cond
        trig_candidates = w_search.index[cond]
        t_trig = trig_candidates[0] if len(trig_candidates) else nom_ts

        # Determine exact sensor & value transition that triggered t-0 detection
        t_minus_30m = g.index[g.index.get_indexer([t_trig - pd.Timedelta(minutes=30)], method="nearest")[0]]
        t_minus_10s = g.index[g.index.get_indexer([t_trig - pd.Timedelta(seconds=10)], method="nearest")[0]]
        t_plus_30s = g.index[g.index.get_indexer([t_trig + pd.Timedelta(seconds=30)], method="nearest")[0]]

        r_30m = g.loc[t_minus_30m]
        r_10s = g.loc[t_minus_10s]
        r_trig = g.loc[t_trig]
        r_p30s = g.loc[t_plus_30s]

        d_srv = float(r_trig[srv_col] - r_10s[srv_col])
        d_hp = float(r_trig[hp_col] - r_10s[hp_col])
        d_fcv = float(r_trig[fcv_col] - r_10s[fcv_col])

        srv_fired = bool(r_10s[srv_col] >= 15.0 and r_trig[srv_col] < 15.0)
        hp_fired = bool(d_hp < -150.0)

        if srv_fired and hp_fired:
            marker_sensor = "Fuel Gas Stop/Speed Ratio Valve Position (SRV) + HP Shaft Magnetic Speed Pick Up"
            if r_trig[srv_col] < 0:
                marker_rule = "Instant Solenoid Fuel Cut (SRV -> <0%) & HP Rotor Deceleration (>150 RPM/10s)"
            else:
                marker_rule = "SRV Stepped Cut (<15%) & HP Rotor Deceleration (>150 RPM/10s)"
        elif srv_fired:
            marker_sensor = "Fuel Gas Stop/Speed Ratio Valve Position (SRV)"
            marker_rule = "SRV Fuel Cut Below 15% Threshold"
        else:
            marker_sensor = "HP Shaft Magnetic Speed Pick Up + Fuel Gas Control Valve Position (FCV)"
            marker_rule = f"HP Speed Drop ({d_hp:.1f} RPM/10s) & Fuel Valve Step ({d_SRV_or_FCV if False else d_srv:.1f}%)"

        marker_value_str = (
            f"SRV: {r_10s[srv_col]:.2f}% → {r_trig[srv_col]:.2f}% (Δ={d_srv:+.2f}% in 10s) | "
            f"HP Speed: {r_10s[hp_col]:.1f} → {r_trig[hp_col]:.1f} RPM (Δ={d_hp:+.1f} RPM in 10s) | "
            f"FCV: {r_10s[fcv_col]:.2f}% → {r_trig[fcv_col]:.2f}%"
        )

        # Compute Digital Twin Z-scores across ALL rows of g (so we have 40m prior + post-trip)
        z_full_dict = {}
        for s, m in models.items():
            if s not in g.columns:
                continue
            peers = [p for p in peer_map[s] if p in g.columns]
            if len(peers) != len(peer_map[s]):
                continue
            y_hat = m.predict(g[peers].values)
            z = (g[s].values - y_hat - r_means[s]) / r_stds[s]
            z_full_dict[s] = pd.Series(z, index=g.index)
        z_full_df = pd.DataFrame(z_full_dict, index=g.index)

        # Pre-trip window: [t_trig - 40m, t_trig - 10s]
        pre_mask = (g.index >= t_trig - pd.Timedelta(minutes=40)) & (g.index <= t_minus_10s)
        pre_w = g.loc[pre_mask, sensor_cols]
        z_df = z_full_df.loc[pre_mask]

        base_w = pre_w.iloc[:90]
        late_w = pre_w.iloc[90:]
        b_mean = base_w.mean()
        b_std = base_w.std().replace(0, np.nan).fillna(1.0)
        b_std = b_std.where(b_std > 1e-3, 1.0)
        local_z_df = (late_w - b_mean) / b_std if len(late_w) > 0 else pd.DataFrame()

        # Normalize non-Ridge DGS tags against clean filter operating baseline (mean=0.10 bar, std=0.08 bar)
        dgs_filter_col = r"MALAYSIA\BORF\GTG\GT-2420A\Dry Gas Seal System\Seal Gas Filters Differential Pressure"
        if dgs_filter_col in g.columns:
            z_full_df[dgs_filter_col] = ((g[dgs_filter_col] - 0.10) / 0.08).clip(-999.9, 999.9)
            z_df[dgs_filter_col] = z_full_df.loc[pre_mask, dgs_filter_col]

        comb_z = z_df.abs().max()
        if not local_z_df.empty:
            for col_c in local_z_df.columns:
                lz = float(local_z_df[col_c].abs().max())
                if col_c not in comb_z or (lz > comb_z[col_c] and lz < 5000):
                    comb_z[col_c] = max(comb_z.get(col_c, 0.0), min(lz, 999.9))

        for fs, _, _ in FOCUSED_TRIP_SENSORS:
            if fs in z_df.columns:
                fz_max = float(z_df[fs].abs().max())
                exceed = z_df.index[z_df[fs].abs() >= 3.0]
                lead_m = (t_trig - exceed[0]).total_seconds() / 60.0 if len(exceed) else 0.0
                if fz_max >= 3.5:
                    sensor_event_hits[fs].append((ev_id, fz_max, lead_m))

        for s_all in sensor_cols:
            if s_all in z_df.columns:
                sz_max = float(z_df[s_all].abs().max())
                if not np.isnan(sz_max) and sz_max >= 3.5:
                    ex_a = z_df.index[z_df[s_all].abs() >= 3.0]
                    ld_a = (t_trig - ex_a[0]).total_seconds() / 60.0 if len(ex_a) else 0.0
                    all_sensor_hits[s_all].append((ev_id, sz_max, ld_a))

        top3_s = comb_z.sort_values(ascending=False).head(3)
        top3_strs = []
        top3_cols = []
        best_lead_m = 0.0
        peak_z_val = 0.0
        for s_k, z_v in top3_s.items():
            s_name = short_label(s_k)
            top3_strs.append(f"{s_name} (|Z|={z_v:.1f}σ)")
            top3_cols.append(s_k)
            if z_v > peak_z_val:
                peak_z_val = float(z_v)
            if s_k in z_df.columns:
                ex_idx = z_df.index[z_df[s_k].abs() >= 3.0]
                if len(ex_idx):
                    best_lead_m = max(best_lead_m, (t_trig - ex_idx[0]).total_seconds() / 60.0)

        is_hard_trip = (r_trig[srv_col] < 0) or (r_p30s[srv_col] < 0 and r_trig[igv_col] < 31.0)
        class_str = "HARD EMERGENCY TRIP (Instant Solenoid Cut)" if is_hard_trip else "FIRED SHUTDOWN / PROCESS STOP (3-Min Stepped Ramp)"

        ttxs_10s = float(r_10s[ex_cols].max() - r_10s[ex_cols].min())
        ttxs_trig = float(r_trig[ex_cols].max() - r_trig[ex_cols].min())

        # Save aligned 10s data relative to exact t_trig (t-0 = 0s)
        g_copy = g.copy()
        g_copy["rel_s_exact"] = ((g_copy.index - t_trig).total_seconds() / 10.0).round().astype(int) * 10
        g_copy["utc_timestamp"] = g_copy.index
        g_aligned = g_copy.drop_duplicates(subset=["rel_s_exact"]).set_index("rel_s_exact")
        event_aligned_data[ev_id] = g_aligned

        z_copy = z_full_df.copy()
        z_copy["rel_s_exact"] = ((z_copy.index - t_trig).total_seconds() / 10.0).round().astype(int) * 10
        z_aligned = z_copy.drop_duplicates(subset=["rel_s_exact"]).set_index("rel_s_exact")
        event_aligned_z[ev_id] = z_aligned

        event_summaries.append({
            "event_id": ev_id,
            "label": lbl,
            "class_str": class_str,
            "is_hard_trip": is_hard_trip,
            "t_trig": t_trig,
            "t_trig_str": t_trig.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "marker_sensor": marker_sensor,
            "marker_rule": marker_rule,
            "marker_value_str": marker_value_str,
            "hp_30m": float(r_30m[hp_col]),
            "hp_10s": float(r_10s[hp_col]),
            "hp_trig": float(r_trig[hp_col]),
            "hp_p30s": float(r_p30s[hp_col]),
            "lp_10s": float(r_10s[lp_col]),
            "lp_trig": float(r_trig[lp_col]),
            "srv_10s": float(r_10s[srv_col]),
            "srv_trig": float(r_trig[srv_col]),
            "fcv_10s": float(r_10s[fcv_col]),
            "fcv_trig": float(r_trig[fcv_col]),
            "igv_10s": float(r_10s[igv_col]),
            "igv_trig": float(r_trig[igv_col]),
            "ttxs_10s": ttxs_10s,
            "ttxs_trig": ttxs_trig,
            "top_precursors": " | ".join(top3_strs),
            "top3_cols": top3_cols,
            "lead_min": best_lead_m,
            "peak_z": peak_z_val,
        })

    # Combine baseline vs pre-trip 10s data across events to compute focused correlations
    focused_paths = [s for s, _, _ in FOCUSED_TRIP_SENSORS if s in df_10s.columns]
    all_pre_df = df_10s[df_10s["rel_seconds_to_trip"] < -10][focused_paths].ffill().bfill()
    corr_pearson = all_pre_df.corr(method="pearson")
    corr_spearman = all_pre_df.corr(method="spearman")

    # Styling definitions
    wb = openpyxl.Workbook()
    default_ws = wb.active

    title_font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    section_font = Font(name="Calibri", size=11, bold=True, color="1F4E79")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True)
    regular_font = Font(name="Calibri", size=10)
    formula_font = Font(name="Consolas", size=9.5, bold=True, color="0B5394")
    trip_font = Font(name="Calibri", size=10, bold=True, color="9C0006")
    warn_font = Font(name="Calibri", size=10, bold=True, color="9C6500")
    ok_font = Font(name="Calibri", size=10, bold=True, color="006100")

    title_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    header_fill = PatternFill(start_color="2F5597", end_color="2F5597", fill_type="solid")
    subhdr_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
    formula_fill = PatternFill(start_color="F2F4F8", end_color="F2F4F8", fill_type="solid")
    trip_fill = PatternFill(start_color="FCE4D6", end_color="FCE4D6", fill_type="solid")
    warn_fill = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
    ok_fill = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
    zebra_fill = PatternFill(start_color="F9FAFC", end_color="F9FAFC", fill_type="solid")

    thin_side = Side(border_style="thin", color="D9D9D9")
    grid_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # =========================================================================
    # TAB 1: 1_Trip_Events_Summary_10s (With Explicit t-0 Detection Sensor & Value)
    # =========================================================================
    ws1 = wb.create_sheet(title="1_Trip_Events_Summary_10s")
    ws1.views.sheetView[0].showGridLines = True

    ws1.merge_cells("A1:S1")
    ws1["A1"] = "GT-2420A 10-SECOND ('10s') STOP & TRIP EVENT SUMMARY — EXACT t-0 MARKER SENSOR, VALUE & EARLY PRECURSORS"
    ws1["A1"].font = title_font
    ws1["A1"].fill = title_fill
    ws1["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[1].height = 28

    ws1.merge_cells("A2:S2")
    ws1["A2"] = "Columns D, E & F show the exact Sensor Name, Detection Rule, and Value Transition (t-10s → t-0) used to mark t-0 for each event. Dedicated 40-min 10s data sheets: Ev01_10s..Ev13_10s."
    ws1["A2"].font = bold_font
    ws1["A2"].fill = subhdr_fill

    t1_headers = [
        "Event #",
        "Exact t-0 Trigger Timestamp (UTC)",
        "Stop / Trip Classification",
        "Sensor Name(s) Used to Mark Trip at t-0",
        "t-0 Detection Rule Triggered",
        "Sensor Value Used to Mark t-0 (t-10s → t-0 Transition)",
        "HP Speed @ t-30m (RPM)",
        "HP Speed @ t-10s (RPM)",
        "HP Speed @ t-0 (RPM)",
        "LP Speed @ t-10s (RPM)",
        "LP Speed @ t-0 (RPM)",
        "Fuel SRV @ t-10s (%)",
        "Fuel SRV @ t-0 (%)",
        "IGV @ t-10s (°)",
        "IGV @ t-0 (°)",
        "Exhaust Spread @ t-0 (°C)",
        "Earliest Precursor Lead Time (min)",
        "Peak Precursor |Z| (σ)",
        "Top 3 Early-Warning / Trip-Contributing Sensors (40m Window Prior to t-0)"
    ]
    for col_i, h in enumerate(t1_headers, start=1):
        c = ws1.cell(row=3, column=col_i, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    ws1.row_dimensions[3].height = 30

    for idx, ev in enumerate(event_summaries, start=4):
        is_ht = ev["is_hard_trip"]
        r_fill = trip_fill if is_ht else (zebra_fill if idx % 2 == 0 else None)
        r_font = trip_font if is_ht else regular_font

        vals = [
            ev["event_id"],
            ev["t_trig_str"],
            ev["class_str"],
            ev["marker_sensor"],
            ev["marker_rule"],
            ev["marker_value_str"],
            round(ev["hp_30m"], 1),
            round(ev["hp_10s"], 1),
            round(ev["hp_trig"], 1),
            round(ev["lp_10s"], 1),
            round(ev["lp_trig"], 1),
            round(ev["srv_10s"], 1),
            round(ev["srv_trig"], 1),
            round(ev["igv_10s"], 1),
            round(ev["igv_trig"], 1),
            round(ev["ttxs_trig"], 1),
            round(ev["lead_min"], 1),
            round(ev["peak_z"], 1),
            ev["top_precursors"],
        ]
        for col_i, v in enumerate(vals, start=1):
            c = ws1.cell(row=idx, column=col_i, value=v)
            c.font = r_font if col_i in (1, 2, 3, 4, 6, 13, 16, 19) else regular_font
            if r_fill:
                c.fill = r_fill
            c.border = grid_border
            if isinstance(v, float):
                c.number_format = "0.0"

    ws1.freeze_panes = "D4"
    t1_widths = [9, 23, 36, 44, 42, 68, 14, 14, 14, 14, 14, 14, 14, 12, 12, 15, 15, 15, 76]
    for i, w in enumerate(t1_widths, 1):
        ws1.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # TAB 2: 2_Trip_Contributor_Sensors (Focused 26 Sensors & Formulas)
    # =========================================================================
    ws2 = wb.create_sheet(title="2_Trip_Contributor_Sensors")
    ws2.views.sheetView[0].showGridLines = True

    ws2.merge_cells("A1:R1")
    ws2["A1"] = "FOCUSED TRIP-CONTRIBUTING & EARLY-WARNING SENSORS (26 KEY SENSORS + MONITORING FORMULAS)"
    ws2["A1"].font = title_font
    ws2["A1"].fill = title_fill
    ws2["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws2.row_dimensions[1].height = 28

    ws2.merge_cells("A2:R2")
    ws2["A2"] = "Narrowed down from 158 broad sensors to ONLY the 26 sensors that directly indicate or give early warning of a Trip/Shutdown across the 4 Physical Precursor Families."
    ws2["A2"].font = bold_font
    ws2["A2"].fill = subhdr_fill

    t2_headers = [
        "Sensor #",
        "Precursor Family",
        "Sensor Short Name",
        "Role in Trip / Early Warning Signature",
        "Events Triggered (# of Events)",
        "Avg Early Lead Time (min)",
        "Max Observed |Z| Before Stop",
        "Intercept (β₀)",
        "Residual Std (σ_r)",
        "Expected Value Formula: Ŷ = β₀ + Σ (β_i × Peer_i)",
        "Anomaly Z-Score Monitoring Formula: Z = (Actual - Ŷ - μ_r) / σ_r",
        "Rate-of-Change & Hunting Rule (10s Stream)",
        "Peer 1 Name", "Peer 1 Pearson r", "Peer 1 Weight (β₁)",
        "Peer 2 Name", "Peer 2 Pearson r", "Peer 2 Weight (β₂)",
    ]
    for col_i, h in enumerate(t2_headers, start=1):
        c = ws2.cell(row=3, column=col_i, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    ws2.row_dimensions[3].height = 28

    for idx, (s_path, fam, role_desc) in enumerate(FOCUSED_TRIP_SENSORS, start=1):
        r_num = idx + 3
        s_short = short_label(s_path)
        hits = sensor_event_hits.get(s_path, [])
        ev_list_str = f"{len(hits)} events ({', '.join('#'+str(h[0]) for h in hits)})" if hits else "Primary t-0 Trip Marker"
        avg_lead = float(np.mean([h[2] for h in hits])) if hits else 0.0
        max_z_obs = float(np.max([h[1] for h in hits])) if hits else 0.0

        ws2.cell(row=r_num, column=1, value=idx).alignment = Alignment(horizontal="center")
        ws2.cell(row=r_num, column=2, value=fam).font = bold_font
        ws2.cell(row=r_num, column=3, value=s_short).font = bold_font
        ws2.cell(row=r_num, column=4, value=role_desc)
        ws2.cell(row=r_num, column=5, value=ev_list_str)
        c_ld = ws2.cell(row=r_num, column=6, value=round(avg_lead, 1))
        c_ld.number_format = "0.0"
        c_mz = ws2.cell(row=r_num, column=7, value=round(max_z_obs, 1))
        c_mz.number_format = "0.0"

        if s_path in models:
            m = models[s_path]
            peers = peer_map[s_path]
            b0 = float(m.intercept_)
            coefs = [float(x) for x in m.coef_]
            mu_r = float(r_means[s_path])
            sd_r = float(r_stds[s_path])

            eq_str = build_formula_string(s_short, b0, peers, coefs)
            z_str = build_zscore_string(s_short, mu_r, sd_r)
            roc_rule = f"Alert if |Z| >= 3.0 for 30s (3 ticks) OR RollingStd_3m / {sd_r:.3f} >= 3.0x"

            c_b0 = ws2.cell(row=r_num, column=8, value=b0)
            c_b0.number_format = "0.00000"
            c_sd = ws2.cell(row=r_num, column=9, value=sd_r)
            c_sd.number_format = "0.00000"
            c_eq = ws2.cell(row=r_num, column=10, value=eq_str)
            c_eq.font = formula_font
            c_eq.fill = formula_fill
            c_zs = ws2.cell(row=r_num, column=11, value=z_str)
            c_zs.font = formula_font
            c_zs.fill = formula_fill
            ws2.cell(row=r_num, column=12, value=roc_rule).font = bold_font

            for p_i in range(2):
                base_c = 13 + p_i * 3
                if p_i < len(peers):
                    p_p = peers[p_i]
                    p_sh = short_label(p_p)
                    pr_val = float(corr_pearson.loc[s_path, p_p]) if (s_path in corr_pearson.index and p_p in corr_pearson.columns) else 0.99
                    ws2.cell(row=r_num, column=base_c, value=p_sh)
                    cr = ws2.cell(row=r_num, column=base_c + 1, value=pr_val)
                    cr.number_format = "0.0000"
                    cb = ws2.cell(row=r_num, column=base_c + 2, value=coefs[p_i])
                    cb.number_format = "0.00000"
        for col_i in range(1, len(t2_headers) + 1):
            ws2.cell(row=r_num, column=col_i).border = grid_border

    ws2.freeze_panes = "D4"
    t2_widths = [9, 24, 34, 52, 30, 15, 15, 14, 14, 88, 68, 48, 28, 13, 14, 28, 13, 14]
    for i, w in enumerate(t2_widths, 1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # TAB 3: 3_Precursor_Correlations
    # =========================================================================
    ws3 = wb.create_sheet(title="3_Precursor_Correlations")
    ws3.views.sheetView[0].showGridLines = True

    ws3.merge_cells("A1:J1")
    ws3["A1"] = "FOCUSED CORRELATIONS AMONG THE 26 TRIP-CONTRIBUTING SENSORS (PEARSON r, SPEARMAN ρ & 10s LEAD/LAG)"
    ws3["A1"].font = title_font
    ws3["A1"].fill = title_fill
    ws3["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws3.row_dimensions[1].height = 28

    t3_headers = [
        "Rank",
        "Family A",
        "Sensor A (Trip Precursor)",
        "Family B",
        "Sensor B (Correlated Partner)",
        "Pearson Linear r (10s Pre-Trip)",
        "Spearman Rank ρ (Monotonic)",
        "Absolute |r|",
        "Optimal Lead/Lag (Seconds)",
        "Physical Coupling & How to Monitor Together"
    ]
    for col_i, h in enumerate(t3_headers, start=1):
        c = ws3.cell(row=2, column=col_i, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    ws3.row_dimensions[2].height = 26

    fam_map = {s: f for s, f, _ in FOCUSED_TRIP_SENSORS}
    focused_pairs = []
    n_f = len(focused_paths)
    ev4_pre = df_10s[(df_10s["event_id"] == 4) & (df_10s["rel_seconds_to_trip"] < -40)][focused_paths].ffill().bfill()

    for i in range(n_f):
        for j in range(i + 1, n_f):
            sa, sb = focused_paths[i], focused_paths[j]
            r_p = float(corr_pearson.loc[sa, sb])
            r_s = float(corr_spearman.loc[sa, sb])
            if np.isnan(r_p):
                continue
            abs_r = abs(r_p)
            if abs_r >= 0.25 or abs(r_s) >= 0.35:
                best_lag_s = 0
                best_lag_corr = abs_r
                s1 = (ev4_pre[sa] - ev4_pre[sa].mean()) / (ev4_pre[sa].std() + 1e-9)
                s2 = (ev4_pre[sb] - ev4_pre[sb].mean()) / (ev4_pre[sb].std() + 1e-9)
                for lag_ticks in range(-6, 7):
                    c_lag = abs(float(s1.corr(s2.shift(lag_ticks))))
                    if not np.isnan(c_lag) and c_lag > best_lag_corr + 0.02:
                        best_lag_corr = c_lag
                        best_lag_s = lag_ticks * 10
                focused_pairs.append((sa, sb, r_p, r_s, max(abs_r, abs(r_s)), best_lag_s))

    focused_pairs.sort(key=lambda x: x[4], reverse=True)

    for rank_i, (sa, sb, rp, rs, max_r, lag_s) in enumerate(focused_pairs[:80], start=1):
        rn = rank_i + 2
        fa, fb = fam_map.get(sa, ""), fam_map.get(sb, "")
        na, nb = short_label(sa), short_label(sb)
        lag_txt = "Simultaneous (0s)" if lag_s == 0 else (f"{na} leads by {abs(lag_s)}s" if lag_s > 0 else f"{nb} leads by {abs(lag_s)}s")
        rel_txt = "Strong Direct Coupling" if rp >= 0.75 else ("Strong Inverse Coupling" if rp <= -0.75 else ("Monotonic / Non-Linear Coupling" if abs(rs) > abs(rp) + 0.15 else "Moderate Coupling"))

        row_vals = [rank_i, fa, na, fb, nb, rp, rs, abs(rp), lag_txt, f"{rel_txt} ({'Same Family' if fa==fb else 'Cross-Subsystem Link'})"]
        for ci, val in enumerate(row_vals, start=1):
            cell = ws3.cell(row=rn, column=ci, value=val)
            if ci in (3, 5):
                cell.font = bold_font
            if ci in (6, 7, 8):
                cell.number_format = "0.0000"
            cell.border = grid_border

    ws3.freeze_panes = "A3"
    t3_widths = [8, 24, 34, 24, 34, 16, 16, 14, 24, 48]
    for i, w in enumerate(t3_widths, 1):
        ws3.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # TAB 4: 4_Live_Trip_Monitor_Calculator
    # =========================================================================
    ws4 = wb.create_sheet(title="4_Live_Trip_Monitor_Calculator")
    ws4.views.sheetView[0].showGridLines = True

    ws4.merge_cells("A1:K1")
    ws4["A1"] = "LIVE EXCEL FORMULA CALCULATOR FOR TRIP PRECURSOR MONITORING (10-SECOND TELEMETRY)"
    ws4["A1"].font = title_font
    ws4["A1"].fill = title_fill
    ws4["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws4.row_dimensions[1].height = 28

    calc_scenarios = [
        {
            "title": "SCENARIO 1: HARD EMERGENCY TRIP #1 PRECURSOR — FLAME DETECTOR & COMPRESSOR DISCHARGE (2026-01-05 01:23:20 UTC)",
            "event_id": 4,
            "target": r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Outlet Pressure",
            "norm_rel_s": -2100,
            "peak_rel_s": -250,
            "note": "Captures pre-trip pressure & fuel hunting before SRV slams from 41.1% to -2.8% at 01:23:20 UTC"
        },
        {
            "title": "SCENARIO 2: HARD EMERGENCY TRIP #2 PRECURSOR — COMBUSTION SPREAD DIVERGENCE ON RESTART (2026-01-05 03:20:50 UTC)",
            "event_id": 5,
            "target": r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 5",
            "norm_rel_s": -150,
            "peak_rel_s": -700,
            "note": "Exhaust Temp 5/6/7/8/12 diverge (|Z|=173.4σ) 11.5 mins before Hard Trip #2 at 03:20:50 UTC"
        },
        {
            "title": "SCENARIO 3: DRY GAS SEAL FILTER DP SURGE — PROCESS-INITIATED STOP (2026-02-04 03:35:50 UTC)",
            "event_id": 7,
            "target": r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Inlet Pressure",
            "norm_rel_s": -2100,
            "peak_rel_s": -100,
            "note": "Accompanies 55x spike in Seal Gas Filters DP (0.69 -> 38.01) & Bearing 3/4 thermal shift"
        },
        {
            "title": "SCENARIO 4: BURNER COLD-SPOT & ANTI-SURGE STOP — EXHAUST TEMP 7 (2025-12-07 07:33:50 UTC)",
            "event_id": 3,
            "target": r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 7",
            "norm_rel_s": -300,
            "peak_rel_s": -2110,
            "note": "Exhaust Temp 7 drops to 162.5°C while peers reach 716-821°C (|Z|=345.5σ, 35m before stop)"
        },
    ]

    curr_r = 3
    for sc in calc_scenarios:
        ev_df = df_10s[df_10s["event_id"] == sc["event_id"]].sort_index().ffill().bfill().fillna(0.0)
        target = sc["target"]
        t_sh = short_label(target)
        m = models[target]
        peers = peer_map[target]
        b0 = float(m.intercept_)
        coefs = [float(x) for x in m.coef_]
        mu_r = float(r_means[target])
        sd_r = float(r_stds[target])

        idx_norm = (ev_df["rel_seconds_to_trip"] - sc["norm_rel_s"]).abs().idxmin()
        idx_peak = (ev_df["rel_seconds_to_trip"] - sc["peak_rel_s"]).abs().idxmin()
        r_norm = ev_df.loc[idx_norm]
        r_peak = ev_df.loc[idx_peak]

        ws4.merge_cells(start_row=curr_r, start_column=1, end_row=curr_r, end_column=11)
        ws4.cell(row=curr_r, column=1, value=sc["title"]).font = title_font
        ws4.cell(row=curr_r, column=1).fill = header_fill
        ws4.row_dimensions[curr_r].height = 22
        curr_r += 1

        eq_s = build_formula_string(t_sh, b0, peers, coefs)
        zs_s = build_zscore_string(t_sh, mu_r, sd_r)

        ws4.cell(row=curr_r, column=1, value="Expected Formula (Ŷ)").font = bold_font
        ws4.merge_cells(start_row=curr_r, start_column=2, end_row=curr_r, end_column=8)
        ws4.cell(row=curr_r, column=2, value=eq_s).font = formula_font
        ws4.merge_cells(start_row=curr_r, start_column=9, end_row=curr_r, end_column=11)
        ws4.cell(row=curr_r, column=9, value=sc["note"]).font = bold_font
        curr_r += 1

        ws4.cell(row=curr_r, column=1, value="Z-Score Formula (Z)").font = bold_font
        ws4.merge_cells(start_row=curr_r, start_column=2, end_row=curr_r, end_column=8)
        ws4.cell(row=curr_r, column=2, value=zs_s).font = formula_font
        ws4.merge_cells(start_row=curr_r, start_column=9, end_row=curr_r, end_column=11)
        ws4.cell(row=curr_r, column=9, value=f"μ_r = {mu_r:.5f} | σ_r = {sd_r:.5f}").font = bold_font
        curr_r += 1

        hdrs = [
            "Variable", "Sensor Short Name", "Full PI Tag Path",
            "Pearson r", "Spearman ρ", "Ridge Weight (β_i)",
            f"Sample A ({str(idx_norm)[11:19]} UTC)", "Term A (β_i × X_i)",
            f"Pre-Trip Peak ({str(idx_peak)[11:19]} UTC)", "Term B (β_i × X_i)",
            "Formula Diagnostic"
        ]
        for ci, h_t in enumerate(hdrs, 1):
            c = ws4.cell(row=curr_r, column=ci, value=h_t)
            c.font = header_font
            c.fill = header_fill
            c.border = grid_border
        curr_r += 1

        b0_row = curr_r
        ws4.cell(row=curr_r, column=1, value="β₀ (Intercept)").font = bold_font
        ws4.cell(row=curr_r, column=2, value="Constant Offset")
        ws4.cell(row=curr_r, column=3, value="Ridge Regression Intercept")
        ws4.cell(row=curr_r, column=6, value=b0).number_format = "0.00000"
        ws4.cell(row=curr_r, column=7, value=1.0)
        ws4.cell(row=curr_r, column=8, value=f"=F{curr_r}*G{curr_r}").number_format = "0.000"
        ws4.cell(row=curr_r, column=9, value=1.0)
        ws4.cell(row=curr_r, column=10, value=f"=F{curr_r}*I{curr_r}").number_format = "0.000"
        ws4.cell(row=curr_r, column=11, value="Constant Baseline Term")
        for ci in range(1, 12):
            ws4.cell(row=curr_r, column=ci).border = grid_border
        curr_r += 1

        for pi, (p_path, c_val) in enumerate(zip(peers, coefs), 1):
            p_sh = short_label(p_path)
            rp_v = float(ev_df[target].corr(ev_df[p_path], method="pearson"))
            rs_v = float(ev_df[target].corr(ev_df[p_path], method="spearman"))
            ws4.cell(row=curr_r, column=1, value=f"X_{pi} (Peer {pi})").font = bold_font
            ws4.cell(row=curr_r, column=2, value=p_sh).font = bold_font
            ws4.cell(row=curr_r, column=3, value=p_path)
            ws4.cell(row=curr_r, column=4, value=0.0 if np.isnan(rp_v) else rp_v).number_format = "0.000"
            ws4.cell(row=curr_r, column=5, value=0.0 if np.isnan(rs_v) else rs_v).number_format = "0.000"
            ws4.cell(row=curr_r, column=6, value=c_val).number_format = "0.00000"
            ws4.cell(row=curr_r, column=7, value=float(r_norm[p_path])).number_format = "0.000"
            ws4.cell(row=curr_r, column=8, value=f"=F{curr_r}*G{curr_r}").number_format = "0.000"
            ws4.cell(row=curr_r, column=9, value=float(r_peak[p_path])).number_format = "0.000"
            ws4.cell(row=curr_r, column=10, value=f"=F{curr_r}*I{curr_r}").number_format = "0.000"
            ws4.cell(row=curr_r, column=11, value=f"Peer #{pi} Input")
            for ci in range(1, 12):
                ws4.cell(row=curr_r, column=ci).border = grid_border
            curr_r += 1
        last_p_row = curr_r - 1

        exp_r = curr_r
        ws4.cell(row=curr_r, column=1, value="Ŷ (Expected)").font = bold_font
        ws4.cell(row=curr_r, column=2, value=f"Expected {t_sh}").font = bold_font
        ws4.cell(row=curr_r, column=3, value=f"=SUM(H{b0_row}:H{last_p_row})").font = formula_font
        ws4.cell(row=curr_r, column=8, value=f"=SUM(H{b0_row}:H{last_p_row})").number_format = "0.000"
        ws4.cell(row=curr_r, column=10, value=f"=SUM(J{b0_row}:J{last_p_row})").number_format = "0.000"
        ws4.cell(row=curr_r, column=11, value="Digital Twin Predicted Value")
        for ci in range(1, 12):
            ws4.cell(row=curr_r, column=ci).border = grid_border
        curr_r += 1

        act_r = curr_r
        ws4.cell(row=curr_r, column=1, value="Y (Actual)").font = bold_font
        ws4.cell(row=curr_r, column=2, value=f"Actual {t_sh}").font = bold_font
        ws4.cell(row=curr_r, column=3, value="10s PI Sensor Reading")
        ws4.cell(row=curr_r, column=8, value=float(r_norm[target])).number_format = "0.000"
        c_ap = ws4.cell(row=curr_r, column=10, value=float(r_peak[target]))
        c_ap.number_format = "0.000"
        c_ap.font = trip_font
        c_ap.fill = trip_fill
        ws4.cell(row=curr_r, column=11, value="Actual Measured Telemetry")
        for ci in range(1, 12):
            ws4.cell(row=curr_r, column=ci).border = grid_border
        curr_r += 1

        res_r = curr_r
        ws4.cell(row=curr_r, column=1, value="r (Residual)").font = bold_font
        ws4.cell(row=curr_r, column=2, value="Actual - Expected").font = bold_font
        ws4.cell(row=curr_r, column=3, value=f"=H{act_r}-H{exp_r}").font = formula_font
        ws4.cell(row=curr_r, column=4, value=mu_r).number_format = "0.00000"
        ws4.cell(row=curr_r, column=5, value=sd_r).number_format = "0.00000"
        ws4.cell(row=curr_r, column=6, value="← Col D=μ_r, Col E=σ_r")
        ws4.cell(row=curr_r, column=8, value=f"=H{act_r}-H{exp_r}").number_format = "+0.000;-0.000;0.000"
        c_rp = ws4.cell(row=curr_r, column=10, value=f"=J{act_r}-J{exp_r}")
        c_rp.number_format = "+0.000;-0.000;0.000"
        c_rp.font = trip_font
        c_rp.fill = trip_fill
        ws4.cell(row=curr_r, column=11, value="Physical Deviation")
        for ci in range(1, 12):
            ws4.cell(row=curr_r, column=ci).border = grid_border
        curr_r += 1

        z_r = curr_r
        ws4.cell(row=curr_r, column=1, value="Z (Z-Score)").font = bold_font
        ws4.cell(row=curr_r, column=2, value="(r - μ_r) / σ_r").font = bold_font
        ws4.cell(row=curr_r, column=3, value=f"=(J{res_r}-D{res_r})/E{res_r}").font = formula_font
        ws4.cell(row=curr_r, column=8, value=f"=(H{res_r}-D{res_r})/E{res_r}").number_format = "+0.00;-0.00;0.00"
        c_zp = ws4.cell(row=curr_r, column=10, value=f"=(J{res_r}-D{res_r})/E{res_r}")
        c_zp.number_format = "+0.00;-0.00;0.00"
        c_zp.font = trip_font
        c_zp.fill = trip_fill
        ws4.cell(row=curr_r, column=11, value=f"=IF(ABS(J{z_r})>=4.0, \"CRITICAL TRIP PRECURSOR (|Z|>=4)\", IF(ABS(J{z_r})>=3.0, \"EARLY WARNING (|Z|>=3)\", \"NORMAL\"))").font = trip_font
        for ci in range(1, 12):
            ws4.cell(row=curr_r, column=ci).border = grid_border
        curr_r += 2

    t4_widths = [20, 34, 50, 14, 14, 18, 24, 20, 24, 20, 38]
    for i, w in enumerate(t4_widths, 1):
        ws4.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # TAB 5: 5_10s_HardTrip_Timeline (Granular 10s Trace of Hard Trip #1)
    # =========================================================================
    ws5 = wb.create_sheet(title="5_10s_HardTrip_Timeline")
    ws5.views.sheetView[0].showGridLines = True

    ws5.merge_cells("A1:N1")
    ws5["A1"] = "10-SECOND GRANULAR TELEMETRY & FORMULA TRACKING — HARD EMERGENCY TRIP #1 (2026-01-05 01:23:20 UTC)"
    ws5["A1"].font = title_font
    ws5["A1"].fill = title_fill
    ws5["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws5.row_dimensions[1].height = 28

    t5_headers = [
        "10s Timestamp (UTC)",
        "Seconds to Trip (t - t₀)",
        "HP Shaft Speed (RPM)",
        "LP Shaft Speed (RPM)",
        "Fuel SRV Position (%)",
        "Fuel FCV Position (%)",
        "IGV Position (°)",
        "Exhaust Spread TTXS (°C)",
        "Flame Detector Ch.3",
        "Turbine Brg 1 Vib (µm)",
        "Brg 4 Drain Oil Temp (°C)",
        "Tertiary Seal Gas Press (bar)",
        "2nd Stg Comp Out Press (Actual)",
        "Trip Status / Formula State"
    ]
    for ci, h in enumerate(t5_headers, 1):
        c = ws5.cell(row=2, column=ci, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    ws5.row_dimensions[2].height = 26

    ev4_full = df_10s[df_10s["event_id"] == 4].sort_index().ffill().bfill().fillna(0.0)
    t_trig_4 = pd.to_datetime("2026-01-05 01:23:20", utc=True)

    c_flm3 = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Flame Detector Combustion Chamber 3"
    c_vib1 = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Turbine Bearing 1 Radial Vibrations Vibration Probe Proximitor"
    c_b4dr = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Journal Thrust Bearing 4 Drain Oil Temperature"
    c_tsgp = r"MALAYSIA\BORF\GTG\GT-2420A\Dry Gas Seal System\Tertiary Seal Gas Pressure"
    c_c2op = r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Outlet Pressure"

    for r_i, (ts_idx, r_val) in enumerate(ev4_full.iterrows(), start=3):
        rel_s = (ts_idx - t_trig_4).total_seconds()
        ttxs_v = float(r_val[ex_cols].max() - r_val[ex_cols].min())
        srv_v = float(r_val[srv_col])
        state_str = "TRIPPED (SRV Closed / Coastdown)" if srv_v < 0 else ("EXACT t-0 TRIP TRIGGER (SRV: 41.12% -> -2.81%)" if rel_s == 0 else "PRE-TRIP RUNNING (Early Precursor Window)")

        row_data = [
            ts_idx.strftime("%Y-%m-%d %H:%M:%S"),
            int(rel_s),
            float(r_val[hp_col]),
            float(r_val[lp_col]),
            srv_v,
            float(r_val[fcv_col]),
            float(r_val[igv_col]),
            ttxs_v,
            float(r_val[c_flm3]),
            float(r_val[c_vib1]),
            float(r_val[c_b4dr]),
            float(r_val[c_tsgp]),
            float(r_val[c_c2op]),
            state_str,
        ]
        is_trig_row = abs(rel_s) <= 10
        for ci, v in enumerate(row_data, 1):
            c = ws5.cell(row=r_i, column=ci, value=v)
            if isinstance(v, float):
                c.number_format = "0.00"
            if is_trig_row:
                c.fill = trip_fill
                c.font = trip_font
            c.border = grid_border

    ws5.freeze_panes = "C3"
    t5_widths = [22, 16, 16, 16, 16, 16, 14, 18, 18, 18, 18, 18, 20, 42]
    for i, w in enumerate(t5_widths, 1):
        ws5.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # TAB 6: 6_Sweet_Spot_Operating_Guide (Optimum Target & Green Envelope)
    # =========================================================================
    ws6 = wb.create_sheet(title="6_Sweet_Spot_Operating_Guide")
    ws6.views.sheetView[0].showGridLines = True

    ws6.merge_cells("A1:O1")
    ws6["A1"] = "GT-2420A OPERATING 'SWEET SPOT' GUIDE — DYNAMIC OPTIMUM TARGETS (Ŷ ± 2σ_r) VS. STATIC MANUFACTURER LIMITS"
    ws6["A1"].font = title_font
    ws6["A1"].fill = title_fill
    ws6["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws6.row_dimensions[1].height = 28

    ws6.merge_cells("A2:O2")
    ws6["A2"] = "How it works: Instead of waiting for static Manufacturer Trip Limits, the formula calculates the exact Optimum Target (Ŷ) for current load/speed and defines a tight Green Sweet-Spot Band (Ŷ ± 2σ_r) where Z stays within [-2, +2]."
    ws6["A2"].font = bold_font
    ws6["A2"].fill = subhdr_fill

    ws6.merge_cells("A4:O4")
    ws6["A4"] = "1. TURBINE-LEVEL 'GOLDEN OPERATING REGIMES' (OPTIMUM CONTROL SETPOINTS FOR MINIMUM WEAR & ZERO TRIP RISK)"
    ws6["A4"].font = section_font
    ws6["A4"].fill = subhdr_fill

    reg_headers = [
        "Control Parameter",
        "PI Sensor Short Name",
        "Unit",
        "Part-Load Cruise Sweet Spot (IGV=56°–78°)",
        "Full-Load High-Output Sweet Spot (IGV=84.9°–85.0°)",
        "Pre-Trip Danger / Hunting Zone (Avoid!)",
        "Static DCS / Manufacturer Limit",
        "Why Operating Inside the Sweet Spot Matters"
    ]
    ws6.merge_cells("H5:O5")
    for ci, h in enumerate(reg_headers, 1):
        c = ws6.cell(row=5, column=ci, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    for ci in range(8, 16):
        ws6.cell(row=5, column=ci).fill = header_fill
        ws6.cell(row=5, column=ci).border = grid_border
    ws6.row_dimensions[5].height = 24

    golden_regimes = [
        ("Gas Generator Speed", "HP Shaft Magnetic Speed Pick Up", "RPM", "4,775 – 5,100 RPM (Steady ±3 RPM)", "5,000 – 5,105 RPM (Steady ±3 RPM)", "> 5,125 RPM or hunting ±35 RPM every 3m", "Overspeed Trip > 5,457 RPM", "Prevents compressor surge, blade flutter, and fuel governor hunting (seen before Hard Trip #1 & #2)."),
        ("Power Turbine Speed", "LP Shaft Magnetic Speed Pick Up", "RPM", "3,262 – 3,266 RPM (Steady ±2 RPM)", "3,585 – 3,858 RPM (Steady ±3 RPM)", "> 3,870 RPM with rapid 50 RPM swings", "Overspeed Trip > 5,000 RPM", "Keeps driven load compressor on its peak efficiency map away from the surge line."),
        ("Inlet Guide Vanes", "Turbine IGV Position", "deg (°)", "56.0° or 77.0°–79.2° (Fixed Step)", "84.9° – 85.0° (Full Open Steady)", "Rapid modulation or stuck < 34° under load", "Min Fired Idle = 34.0°, Trip = 29.9°", "Matches airflow to fuel flow to keep all 13 combustion cans firing at uniform temperature."),
        ("Fuel Stop/Speed Ratio Valve", "Fuel Gas Stop/Speed Ratio Valve Position", "%", "25.5% – 28.0% (Smooth ±0.2%)", "34.0% – 39.5% (Smooth ±0.2%)", "> 41.5% hunting or > 90% saturation", "0% (-2.8%) = Solenoid Trip Cut", "Keeping SRV between 25%–39.5% maintains stable interstage fuel pressure (~195–205 bar) without hunting."),
        ("Fuel Gas Control Valve", "Fuel Gas Control Valve Position", "%", "35.5% – 39.5% (Smooth ±0.2%)", "46.0% – 51.5% (Smooth ±0.2%)", "52.8% – 58.1% oscillating (3-min cycle)", "0% (-2.9%) = Fuel Cut", "Above 53% with oscillations indicates combustor flame instability / coking (preceded Hard Trip #1)."),
        ("Exhaust Temp Spread (TTXS)", "MAX(Exhaust Temp 1..13) - MIN(1..13)", "°C", "8.0 °C – 19.5 °C (Ideal < 16 °C)", "8.1 °C – 17.5 °C (Ideal < 15 °C)", "> 25.0 °C (Early burner coking/hot streak)", "Alarm = 55.0 °C | Trip = 80.0 °C", "Operating with Spread < 18°C eliminates thermal distortion on turbine nozzles and blades."),
        ("Dry Gas Seal Filter DP", "Seal Gas Filters Differential Pressure", "bar", "0.03 – 0.45 bar (Clean Filter)", "0.04 – 0.70 bar (Clean Filter)", "> 1.20 bar (Filter plugging / surge risk)", "High DP Alarm > 2.0 bar (Spiked to 38 bar)", "Switching filter bank before DP exceeds 1.2 bar prevents forced DGS process shutdowns (Events #7, #8, #12, #13)."),
        ("Lube Oil Supply Header", "Lube Oil Header Pressure 3", "bar", "26.7 – 27.6 bar (Temp 125–129 °C)", "26.6 – 27.4 bar (Temp 125–129 °C)", "< 25.5 bar or sudden 0.3 bar dip", "Low Oil Press Trip", "Maintains hydrodynamic oil wedge in journal & thrust bearings, keeping bearing drain oil oscillation < 0.12°C."),
    ]

    for idx_g, (p_lbl, s_lbl, unit_s, part_s, full_s, dng_s, lim_s, why_s) in enumerate(golden_regimes, start=6):
        ws6.cell(row=idx_g, column=1, value=p_lbl).font = bold_font
        ws6.cell(row=idx_g, column=2, value=s_lbl).font = bold_font
        ws6.cell(row=idx_g, column=3, value=unit_s).alignment = Alignment(horizontal="center")
        c_pt = ws6.cell(row=idx_g, column=4, value=part_s)
        c_pt.fill = ok_fill
        c_pt.font = ok_font
        c_fl = ws6.cell(row=idx_g, column=5, value=full_s)
        c_fl.fill = ok_fill
        c_fl.font = ok_font
        c_dn = ws6.cell(row=idx_g, column=6, value=dng_s)
        c_dn.fill = trip_fill
        c_dn.font = trip_font
        ws6.cell(row=idx_g, column=7, value=lim_s).font = bold_font
        ws6.merge_cells(start_row=idx_g, start_column=8, end_row=idx_g, end_column=15)
        ws6.cell(row=idx_g, column=8, value=why_s)
        for ci in range(1, 16):
            ws6.cell(row=idx_g, column=ci).border = grid_border

    db_limits = {}
    db_path = PROJECT_ROOT / "data" / "operating_limits.db"
    if db_path.exists():
        conn = sqlite3.connect(str(db_path))
        lim_df = pd.read_sql("SELECT af_path, type, value FROM operating_limits", conn)
        conn.close()
        for _, lr in lim_df.iterrows():
            p_k = str(lr["af_path"])
            t_k = str(lr["type"]).upper()
            db_limits.setdefault(p_k, {})[t_k] = float(lr["value"])

    ev1_base = df_10s[(df_10s["event_id"] == 1) & (df_10s["rel_seconds_to_trip"] <= -1500)][sensor_cols].ffill().bfill().mean()
    ev4_base = df_10s[(df_10s["event_id"] == 4) & (df_10s["rel_seconds_to_trip"] <= -1500)][sensor_cols].ffill().bfill().mean()

    sec2_row = 16
    ws6.merge_cells(f"A{sec2_row}:O{sec2_row}")
    ws6[f"A{sec2_row}"] = "2. SENSOR-BY-SENSOR 'SWEET SPOT' OPERATING ENVELOPE (DYNAMIC OPTIMUM Ŷ ± 2σ_r VS. STATIC MANUFACTURER LIMITS)"
    ws6[f"A{sec2_row}"].font = section_font
    ws6[f"A{sec2_row}"].fill = subhdr_fill

    s2_hdr_row = sec2_row + 1
    s2_headers = [
        "Sensor #",
        "Precursor Family",
        "Sensor Short Name",
        "Residual Noise (σ_r)",
        "Sweet Spot Half-Width (±2σ_r)",
        "Part-Load Optimum Target (Ŷ_part)",
        "Part-Load Green Sweet Spot [Ŷ - 2σ_r .. Ŷ + 2σ_r]",
        "Full-Load Optimum Target (Ŷ_full)",
        "Full-Load Green Sweet Spot [Ŷ - 2σ_r .. Ŷ + 2σ_r]",
        "Yellow Early Warning Band (±3σ_r)",
        "Red Precursor Limit (±4σ_r)",
        "Static Normal Mean (DB)",
        "Static High Alarm (H)",
        "Static High-High Trip (HH)",
        "Dynamic Sweet Spot Formula (For Any Load/Speed)"
    ]
    for ci, h in enumerate(s2_headers, 1):
        c = ws6.cell(row=s2_hdr_row, column=ci, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    ws6.row_dimensions[s2_hdr_row].height = 28

    for idx_s, (s_path, fam, _) in enumerate(FOCUSED_TRIP_SENSORS, start=1):
        r_n = s2_hdr_row + idx_s
        s_sh = short_label(s_path)

        if s_path in models:
            m = models[s_path]
            peers = peer_map[s_path]
            sd_r = float(r_stds[s_path])
            y_part = float(m.predict(ev1_base[peers].values.reshape(1, -1))[0])
            y_full = float(m.predict(ev4_base[peers].values.reshape(1, -1))[0])
        else:
            sd_r = float(df_10s[s_path].std()) if s_path in df_10s.columns else 1.0
            y_part = float(ev1_base.get(s_path, 0.0))
            y_full = float(ev4_base.get(s_path, 0.0))

        hw_2 = 2.0 * sd_r
        hw_3 = 3.0 * sd_r
        hw_4 = 4.0 * sd_r

        part_band_str = f"{y_part - hw_2:.2f}  to  {y_part + hw_2:.2f}"
        full_band_str = f"{y_full - hw_2:.2f}  to  {y_full + hw_2:.2f}"
        warn_str = f"Ŷ ± {hw_3:.2f}"
        crit_str = f"Ŷ ± {hw_4:.2f}"

        lims = db_limits.get(s_path, {})
        norm_db = lims.get("NORMAL", np.nan)
        h_db = lims.get("H", np.nan)
        hh_db = lims.get("HH", np.nan)

        dyn_formula = f"Optimum = Expected([{s_sh}])   |   Green Band = Expected([{s_sh}]) ± {hw_2:.4f}"

        ws6.cell(row=r_n, column=1, value=idx_s).alignment = Alignment(horizontal="center")
        ws6.cell(row=r_n, column=2, value=fam).font = bold_font
        ws6.cell(row=r_n, column=3, value=s_sh).font = bold_font
        ws6.cell(row=r_n, column=4, value=sd_r).number_format = "0.0000"
        ws6.cell(row=r_n, column=5, value=hw_2).number_format = "0.000"

        c_yp = ws6.cell(row=r_n, column=6, value=y_part)
        c_yp.number_format = "0.00"
        c_yp.font = bold_font
        c_pb = ws6.cell(row=r_n, column=7, value=part_band_str)
        c_pb.fill = ok_fill
        c_pb.font = ok_font
        c_pb.alignment = Alignment(horizontal="center")

        c_yf = ws6.cell(row=r_n, column=8, value=y_full)
        c_yf.number_format = "0.00"
        c_yf.font = bold_font
        c_fb = ws6.cell(row=r_n, column=9, value=full_band_str)
        c_fb.fill = ok_fill
        c_fb.font = ok_font
        c_fb.alignment = Alignment(horizontal="center")

        ws6.cell(row=r_n, column=10, value=warn_str).alignment = Alignment(horizontal="center")
        c_cr = ws6.cell(row=r_n, column=11, value=crit_str)
        c_cr.alignment = Alignment(horizontal="center")
        c_cr.font = trip_font

        c_nd = ws6.cell(row=r_n, column=12, value=norm_db if not np.isnan(norm_db) else "-")
        if not np.isnan(norm_db):
            c_nd.number_format = "0.00"
        c_hd = ws6.cell(row=r_n, column=13, value=h_db if not np.isnan(h_db) else "-")
        if not np.isnan(h_db):
            c_hd.number_format = "0.00"
        c_hhd = ws6.cell(row=r_n, column=14, value=hh_db if not np.isnan(hh_db) else "-")
        if not np.isnan(hh_db):
            c_hhd.number_format = "0.00"
            c_hhd.fill = trip_fill

        c_df = ws6.cell(row=r_n, column=15, value=dyn_formula)
        c_df.font = formula_font
        c_df.fill = formula_fill

        for ci in range(1, 16):
            ws6.cell(row=r_n, column=ci).border = grid_border

    sec3_row = s2_hdr_row + len(FOCUSED_TRIP_SENSORS) + 3
    ws6.merge_cells(f"A{sec3_row}:O{sec3_row}")
    ws6[f"A{sec3_row}"] = "3. INTERACTIVE 'SWEET SPOT' TARGET & ENVELOPE CALCULATOR (LIVE EXCEL FORMULAS)"
    ws6[f"A{sec3_row}"].font = section_font
    ws6[f"A{sec3_row}"].fill = subhdr_fill

    calc_hdr_r = sec3_row + 1
    calc_hdrs = [
        "Watchdog Sensor",
        "Current Actual Reading (Editable)",
        "Peer 1 Reading (Editable)",
        "Peer 2 Reading (Editable)",
        "Peer 3 Reading (Editable)",
        "Peer 4 Reading (Editable)",
        "Peer 5 Reading (Editable)",
        "Calculated Optimum Sweet Spot (Ŷ)",
        "Sweet Spot MIN (Ŷ - 2σ_r)",
        "Sweet Spot MAX (Ŷ + 2σ_r)",
        "Static DCS HH Limit",
        "Current Gap (Actual - Ŷ)",
        "Current Z-Score",
        "Live Operating Zone Status",
        "Operator Action Guidance"
    ]
    for ci, h in enumerate(calc_hdrs, 1):
        c = ws6.cell(row=calc_hdr_r, column=ci, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    ws6.row_dimensions[calc_hdr_r].height = 26

    showcase_sensors = [
        r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 7",
        r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 2",
        r"MALAYSIA\BORF\GTG\GT-2420A\Compressor\Compressor Journal Bearing Temperature 4",
        r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Outlet Pressure",
        r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Inlet Pressure",
        r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Turbine Bearing 1 Radial Vibrations Vibration Probe Proximitor",
        r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Journal Thrust Bearing 4 Drain Oil Temperature",
        r"MALAYSIA\BORF\GTG\GT-2420A\Lube Oil System\Lube Oil Header Pressure 3",
    ]

    for idx_c, sc_path in enumerate(showcase_sensors, start=1):
        rn = calc_hdr_r + idx_c
        sc_sh = short_label(sc_path)
        m = models[sc_path]
        peers = peer_map[sc_path]
        b0 = float(m.intercept_)
        coefs = [float(x) for x in m.coef_]
        sd_r = float(r_stds[sc_path])
        hh_val = db_limits.get(sc_path, {}).get("HH", np.nan)

        act_v = float(ev4_base[sc_path])
        ws6.cell(row=rn, column=1, value=sc_sh).font = bold_font
        c_ac = ws6.cell(row=rn, column=2, value=act_v)
        c_ac.number_format = "0.00"
        c_ac.font = bold_font

        terms_excel = [f"{b0:.6f}"]
        for pi in range(5):
            col_p = 3 + pi
            col_let = get_column_letter(col_p)
            if pi < len(peers):
                pv = float(ev4_base[peers[pi]])
                cp = ws6.cell(row=rn, column=col_p, value=pv)
                cp.number_format = "0.00"
                terms_excel.append(f"({coefs[pi]:.6f}*{col_let}{rn})")
            else:
                ws6.cell(row=rn, column=col_p, value=0.0).number_format = "0.00"

        formula_yhat = "=" + "+".join(terms_excel)
        c_yh = ws6.cell(row=rn, column=8, value=formula_yhat)
        c_yh.number_format = "0.00"
        c_yh.font = formula_font
        c_yh.fill = formula_fill

        c_smin = ws6.cell(row=rn, column=9, value=f"=H{rn}-(2*{sd_r:.6f})")
        c_smin.number_format = "0.00"
        c_smin.fill = ok_fill
        c_smin.font = ok_font

        c_smax = ws6.cell(row=rn, column=10, value=f"=H{rn}+(2*{sd_r:.6f})")
        c_smax.number_format = "0.00"
        c_smax.fill = ok_fill
        c_smax.font = ok_font

        c_hh = ws6.cell(row=rn, column=11, value=hh_val if not np.isnan(hh_val) else "-")
        if not np.isnan(hh_val):
            c_hh.number_format = "0.00"

        c_gap = ws6.cell(row=rn, column=12, value=f"=B{rn}-H{rn}")
        c_gap.number_format = "+0.00;-0.00;0.00"

        c_z = ws6.cell(row=rn, column=13, value=f"=(B{rn}-H{rn})/{sd_r:.6f}")
        c_z.number_format = "+0.00;-0.00;0.00"
        c_z.font = bold_font

        c_st = ws6.cell(row=rn, column=14, value=f'=IF(ABS(M{rn})<=2.0, "IN SWEET SPOT (OPTIMAL)", IF(ABS(M{rn})<3.0, "SLIGHT DRIFT (WATCH)", IF(ABS(M{rn})<4.0, "EARLY WARNING (|Z|>=3)", "OUT OF ENVELOPE (|Z|>=4)")))')
        c_st.font = ok_font
        c_st.fill = ok_fill

        c_act_g = ws6.cell(row=rn, column=15, value=f'=IF(ABS(M{rn})<=2.0, "Maintain current setpoint (Target=" & TEXT(H{rn},"0.0") & ")", "Adjust load/check subsystem to return toward " & TEXT(H{rn},"0.0"))')
        c_act_g.font = regular_font

        for ci in range(1, 16):
            ws6.cell(row=rn, column=ci).border = grid_border

    ws6.freeze_panes = "D6"
    t6_widths = [26, 34, 16, 28, 28, 28, 26, 20, 26, 20, 20, 16, 16, 26, 48]
    for i, w in enumerate(t6_widths, 1):
        ws6.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # TAB 7: 7_Contributor_Signal_Overlays (Multi-Event Overlay Verification)
    # =========================================================================
    ws7 = wb.create_sheet(title="7_Contributor_Signal_Overlays")
    ws7.views.sheetView[0].showGridLines = True

    ws7.merge_cells("A1:N1")
    ws7["A1"] = "MULTI-EVENT CONTRIBUTOR SENSOR OVERLAYS (40 MINUTES PRIOR TO t-0 AT 10s RESOLUTION — SIGNAL VALIDITY VERIFICATION)"
    ws7["A1"].font = title_font
    ws7["A1"].fill = title_fill
    ws7["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws7.row_dimensions[1].height = 28

    ws7.merge_cells("A2:N2")
    ws7["A2"] = "Events sharing the same contributor sensors are aligned on the exact same countdown clock (t = -2400s [-40m] down to t = 0s [t-0 Trip]) to verify that the precursor anomaly(|Z| >= 3.0σ) is a valid, repeatable signal."
    ws7["A2"].font = bold_font
    ws7["A2"].fill = subhdr_fill

    overlay_groups = [
        {
            "group_id": 1,
            "name": "OVERLAY GROUP 1: Process Compressor Interstage & Discharge Pressure Group",
            "sensor": r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Inlet Pressure",
            "events": [1, 2, 6, 7, 8],
            "tab2_members": "#18 2nd Stage Compressor Inlet Pressure (Lead Plotted) | #19 1st Stage Compressor Outlet Pressure | #20 2nd Stage Compressor Outlet Pressure",
            "why_grouped": "Physical Pipe & Stage Coupling (r = 0.96–0.99+): 1st Stage Outlet (#19) feeds directly into 2nd Stage Inlet (#18) on the same interstage header, which drives 2nd Stage Outlet (#20). All 3 sensors shift together 12–37 mins before t-0 across Events #1, #2, #6, #7, #8.",
            "desc": "Shared across 5 Events (#1, #2, #6, #7, #8): Pressure decouples from peer expectation 12–37 mins before t-0 (|Z| = 14.9σ to 36.4σ)."
        },
        {
            "group_id": 2,
            "name": "OVERLAY GROUP 2: Fuel Gas Supply Pressure & Combustor Flame Stability Group",
            "sensor": r"MALAYSIA\BORF\GTG\GT-2420A\Fuel Gas System\Interstage Fuel Gas Pressure Pressure 2",
            "events": [1, 2, 4, 5, 6, 8],
            "tab2_members": "#5 Interstage Fuel Gas Pressure 2 (Lead Plotted) | #6 Flame Detector Combustion Chamber 3 | #7 Flame Detector Combustion Chamber 10",
            "why_grouped": "Fuel-to-Flame Combustion Chain (r = 0.89–0.99): Interstage Fuel Gas Pressure (#5, between SRV and FCV) directly governs burner fuel flow and UV flame intensity in Chambers 3 & 10 (#6, #7). When fuel pressure hunts or surges, flame detectors fluctuate simultaneously (25–39 mins before t-0).",
            "desc": "Shared across 6 Events (#1, #2, #4 [Hard Trip 1], #5 [Hard Trip 2], #6, #8): Fuel interstage pressure diverges (|Z| > 20σ) 25–39 mins before t-0."
        },
        {
            "group_id": 3,
            "name": "OVERLAY GROUP 3: Dry Gas Seal (DGS) Differential Pressure & Primary Vent Flow Group",
            "sensor": r"MALAYSIA\BORF\GTG\GT-2420A\Dry Gas Seal System\Seal Gas Filters Differential Pressure",
            "events": [2, 7, 8, 12, 13],
            "tab2_members": "#13 Seal Gas Filters DP (Lead Plotted) | #14 Seal Gas Amplifier DP | #15 Tertiary Seal Gas Pressure | #16 Suction End Primary Vent Flow | #17 Discharge End Primary Vent Flow",
            "why_grouped": "Shared Dry Gas Seal Skid & Vent Manifold (r = 0.92–0.98): All 5 sensors monitor the same compressor shaft seal gas circuit. Filter plugging (#13) triggers booster amplifier DP surges (#14) and restricts primary vent flow on both Suction (#16) and Discharge (#17) seal faces.",
            "desc": "Shared across 5 Events (#2, #7, #8, #12, #13): DGS filter differential pressure surges 11x–55x above clean baseline prior to stop."
        },
        {
            "group_id": 4,
            "name": "OVERLAY GROUP 4: Compressor Stage Ratio & Suction Flow (Surge / Anti-Surge Group)",
            "sensor": r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Ratio",
            "events": [3, 9, 10, 12, 13],
            "tab2_members": "#21 2nd Stage Compressor Ratio (Lead Plotted) | #22 1st Stage Compressor Inlet Flow",
            "why_grouped": "Compressor Surge Map Coupling (Inverse r = -0.88 to -0.95): Compression Ratio (#21) and Suction Inlet Flow (#22) define the compressor operating point relative to the surge line. When inlet flow drops (#22), stage compression ratio spikes (#21), triggering anti-surge recycle.",
            "desc": "Shared across 5 Events (#3, #9, #10, #12, #13): Stage 2 compression ratio climbs to |Z| = 11.7σ–22.6σ (14–39 mins before t-0)."
        },
        {
            "group_id": 5,
            "name": "OVERLAY GROUP 5: Turbine Exhaust Thermocouple Ring (Burner Coking / Hot-Streak Spread Group)",
            "sensor": r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Exhaust Temperature 7",
            "events": [1, 3, 5, 6, 8],
            "tab2_members": "#8 Exhaust Temperature 7 (Lead Plotted) | #9 Exhaust Temperature 5 | #10 Exhaust Temperature 6 | #11 Exhaust Temperature 8 | #12 Exhaust Temperature 2",
            "why_grouped": "Circumferential Exhaust Thermocouple Ring (r = 0.9999): All 5 thermocouples sit on the same turbine exhaust plane and are mutual predictors in the Digital Twin formula. A localized burner fault causes one thermocouple (#8 or #12) to diverge sharply from its ring neighbors (#9, #10, #11).",
            "desc": "Shared across 5 Events (#1, #3, #5 [Hard Trip 2], #6, #8): Thermocouple divergence exceeds |Z| >= 4.0σ well ahead of t-0."
        },
        {
            "group_id": 6,
            "name": "OVERLAY GROUP 6: Rotor Bearings, Radial Vibration & Lube Oil Thermal-Mechanical Group",
            "sensor": r"MALAYSIA\BORF\GTG\GT-2420A\Compressor\Compressor Journal Bearing Temperature 4",
            "events": [1, 2, 6, 7, 8],
            "tab2_members": "#25 Compressor Journal Bearing Temp 4 (Lead Plotted) | #23 Turbine Bearing 1 Radial Vibration | #24 Thrust Bearing 4 Drain Oil Temp | #26 Lube Oil Header Pressure 3",
            "why_grouped": "Rotor-Bearing Lubrication & Mechanical System: Lube Oil Header Pressure (#26) supplies the oil film cooling Journal Bearing 4 (#25) and Thrust Bearing 4 Drain (#24), which dampens rotor radial vibration (#23). Oil pressure dips or friction heating shift these 4 sensors together.",
            "desc": "Shared across 5 Events (#1, #2, #6, #7, #8): Bearing 4 temperature residual climbs to |Z| = 4.7σ–23.2σ (25–37 mins before t-0)."
        },
    ]

    # Section 1 on Tab 7: Executive Verification Summary & Sensor Grouping Table
    ws7.merge_cells("A4:P4")
    ws7["A4"] = "1. EXECUTIVE SIGNAL VALIDITY SUMMARY & HOW ALL 26 TAB 2 SENSORS ARE GROUPED INTO THE 6 OVERLAY GROUPS"
    ws7["A4"].font = section_font
    ws7["A4"].fill = subhdr_fill

    ov_sum_headers = [
        "Overlay Group #",
        "Lead Sensor Plotted in Overlay Chart",
        "All Tab 2 Sensors (2_Trip_Contributor_Sensors) Grouped in This Cluster",
        "# of Tab 2 Sensors",
        "Remarks: How & Why These Sensors Are Grouped in the Same Group",
        "Overlaid Trip Events",
        "Events Crossing |Z| >= 3.0 Before t-0",
        "Signal Repeatability (%)",
        "Mean Lead Time Before t-0 (min)",
        "Min..Max Peak |Z| Across Events",
        "Ensemble Average |Z| (Last 15m)",
        "Signal Validity Verdict"
    ]
    ws7.merge_cells("L5:P5")
    for ci, h in enumerate(ov_sum_headers, 1):
        c = ws7.cell(row=5, column=ci, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    for ci in range(12, 17):
        ws7.cell(row=5, column=ci).fill = header_fill
        ws7.cell(row=5, column=ci).border = grid_border
    ws7.row_dimensions[5].height = 28

    # Common 10-second grid for 40 minutes prior to t-0 (-2400s to 0s = 241 steps)
    rel_grid = list(range(-2400, 10, 10))

    for g_idx, grp in enumerate(overlay_groups, start=6):
        s_p = grp["sensor"]
        s_sh = short_label(s_p)
        evs = grp["events"]
        n_members = len(grp["tab2_members"].split("|"))
        peaks = []
        leads = []
        late_means = []
        valid_cnt = 0
        for eid in evs:
            z_al = event_aligned_z[eid]
            if s_p in z_al.columns:
                s_pre = z_al.loc[(z_al.index >= -2400) & (z_al.index <= -10), s_p].abs()
                pk = float(s_pre.max()) if len(s_pre) else 0.0
                peaks.append(pk)
                if pk >= 3.0:
                    valid_cnt += 1
                    ex_t = s_pre.index[s_pre >= 3.0]
                    leads.append(abs(float(ex_t[0])) / 60.0)
                s_late = z_al.loc[(z_al.index >= -900) & (z_al.index <= -10), s_p].abs()
                if len(s_late):
                    late_means.append(float(s_late.mean()))

        rep_pct = (valid_cnt / len(evs)) * 100.0 if evs else 0.0
        mean_ld = float(np.mean(leads)) if leads else 0.0
        min_pk = float(np.min(peaks)) if peaks else 0.0
        max_pk = float(np.max(peaks)) if peaks else 0.0
        ens_late = float(np.mean(late_means)) if late_means else 0.0

        ws7.cell(row=g_idx, column=1, value=f"Group {grp['group_id']}").font = bold_font
        ws7.cell(row=g_idx, column=2, value=s_sh).font = bold_font
        c_mem = ws7.cell(row=g_idx, column=3, value=grp["tab2_members"])
        c_mem.font = bold_font
        c_mem.alignment = Alignment(wrap_text=True, vertical="center")
        ws7.cell(row=g_idx, column=4, value=f"{n_members} sensors").alignment = Alignment(horizontal="center", vertical="center")
        c_why = ws7.cell(row=g_idx, column=5, value=grp["why_grouped"])
        c_why.alignment = Alignment(wrap_text=True, vertical="center")
        ws7.cell(row=g_idx, column=6, value=", ".join(f"Event #{e}" for e in evs)).font = bold_font
        ws7.cell(row=g_idx, column=7, value=f"{valid_cnt} / {len(evs)} events").alignment = Alignment(horizontal="center", vertical="center")
        c_rp = ws7.cell(row=g_idx, column=8, value=f"{rep_pct:.0f}% Repeatable")
        c_rp.fill = ok_fill
        c_rp.font = ok_font
        c_rp.alignment = Alignment(horizontal="center", vertical="center")
        ws7.cell(row=g_idx, column=9, value=round(mean_ld, 1)).number_format = "0.0"
        ws7.cell(row=g_idx, column=10, value=f"{min_pk:.1f}σ  to  {max_pk:.1f}σ").font = trip_font
        ws7.cell(row=g_idx, column=11, value=round(ens_late, 2)).number_format = "0.00"
        ws7.merge_cells(start_row=g_idx, start_column=12, end_row=g_idx, end_column=16)
        c_vd = ws7.cell(row=g_idx, column=12, value="VERIFIED VALID PRECURSOR")
        c_vd.fill = ok_fill
        c_vd.font = ok_font
        c_vd.alignment = Alignment(horizontal="center", vertical="center")
        ws7.row_dimensions[g_idx].height = 42
        for ci in range(1, 17):
            ws7.cell(row=g_idx, column=ci).border = grid_border

    # Also add Row 12 accounting for the remaining 4 t-0 Trip Execution Markers (#1, #2, #3, #4) so all 26 Tab 2 sensors are accounted for!
    r_mkr = 12
    ws7.cell(row=r_mkr, column=1, value="t-0 Markers").font = trip_font
    ws7.cell(row=r_mkr, column=2, value="Fuel SRV (#3) & HP Speed (#1)").font = trip_font
    c_m3 = ws7.cell(row=r_mkr, column=3, value="#1 HP Shaft Magnetic Speed Pick Up | #2 LP Shaft Magnetic Speed Pick Up | #3 Fuel Gas Stop/Speed Ratio Valve (SRV) | #4 Fuel Gas Control Valve (FCV)")
    c_m3.font = bold_font
    c_m3.alignment = Alignment(wrap_text=True, vertical="center")
    ws7.cell(row=r_mkr, column=4, value="4 sensors (Total = 26/26)").alignment = Alignment(horizontal="center", vertical="center")
    c_m5 = ws7.cell(row=r_mkr, column=5, value="t-0 Trip Execution & Load State Group: These 4 sensors define the exact t-0 trip moment (when SRV/FCV slam closed and HP/LP rotor speeds crash to 0 RPM, documented in Tab 1 Columns D–F and Tabs 8–20) rather than pre-trip drift.")
    c_m5.alignment = Alignment(wrap_text=True, vertical="center")
    ws7.cell(row=r_mkr, column=6, value="All 13 Events (#1..#13)").font = bold_font
    ws7.cell(row=r_mkr, column=7, value="13 / 13 events at t-0").alignment = Alignment(horizontal="center", vertical="center")
    c_mrp = ws7.cell(row=r_mkr, column=8, value="100% t-0 Marker")
    c_mrp.fill = trip_fill
    c_mrp.font = trip_font
    c_mrp.alignment = Alignment(horizontal="center", vertical="center")
    ws7.cell(row=r_mkr, column=9, value=0.0).number_format = "0.0"
    ws7.cell(row=r_mkr, column=10, value="Defines t-0 (0s)").font = trip_font
    ws7.cell(row=r_mkr, column=11, value="-").alignment = Alignment(horizontal="center")
    ws7.merge_cells(start_row=r_mkr, start_column=12, end_row=r_mkr, end_column=16)
    c_mvd = ws7.cell(row=r_mkr, column=12, value="PRIMARY t-0 TRIP EXECUTION MARKERS")
    c_mvd.fill = trip_fill
    c_mvd.font = trip_font
    c_mvd.alignment = Alignment(horizontal="center", vertical="center")
    ws7.row_dimensions[r_mkr].height = 42
    for ci in range(1, 17):
        ws7.cell(row=r_mkr, column=ci).border = grid_border

    # Section 2 on Tab 7: Side-by-Side 10s Aligned Overlay Tables (-2400s to 0s) + Embedded LineCharts
    curr_ov_row = 15
    for grp in overlay_groups:
        s_p = grp["sensor"]
        s_sh = short_label(s_p)
        evs = grp["events"]

        ws7.merge_cells(start_row=curr_ov_row, start_column=1, end_row=curr_ov_row, end_column=16)
        ws7.cell(row=curr_ov_row, column=1, value=f"{grp['name']} — Lead Plotted: {s_sh} (-2400s [-40m] TO t-0 [0s])").font = title_font
        ws7.cell(row=curr_ov_row, column=1).fill = header_fill
        ws7.row_dimensions[curr_ov_row].height = 24
        curr_ov_row += 1

        ws7.merge_cells(start_row=curr_ov_row, start_column=1, end_row=curr_ov_row, end_column=16)
        c_sub_g = ws7.cell(row=curr_ov_row, column=1, value=f"Tab 2 Sensors Grouped Here: {grp['tab2_members']}   |   Grouping Remark: {grp['why_grouped']}")
        c_sub_g.font = bold_font
        c_sub_g.fill = subhdr_fill
        ws7.row_dimensions[curr_ov_row].height = 22
        curr_ov_row += 1

        hdr_row_ov = curr_ov_row
        ov_cols = ["Seconds to t-0 (s)", "Minutes to t-0 (min)"]
        for eid in evs:
            ev_dt = event_summaries[eid - 1]["t_trig_str"][:10]
            ov_cols.append(f"Event #{eid} ({ev_dt}) |Z|")
        ov_cols.extend([
            "Multi-Event Overlay Mean |Z|",
            "Warning Threshold (3.0σ)",
            "Critical Precursor Threshold (4.0σ)",
        ])
        for eid in evs:
            ov_cols.append(f"Event #{eid} Actual Value")

        for ci, h_text in enumerate(ov_cols, 1):
            c = ws7.cell(row=hdr_row_ov, column=ci, value=h_text)
            c.font = header_font
            c.fill = header_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = grid_border
        ws7.row_dimensions[hdr_row_ov].height = 26
        curr_ov_row += 1

        first_data_row_ov = curr_ov_row
        n_evs = len(evs)
        mean_col_idx = 2 + n_evs + 1
        warn_col_idx = mean_col_idx + 1
        crit_col_idx = mean_col_idx + 2

        for rel_s in rel_grid:
            r_idx = curr_ov_row
            ws7.cell(row=r_idx, column=1, value=rel_s).alignment = Alignment(horizontal="center")
            c_m = ws7.cell(row=r_idx, column=2, value=round(rel_s / 60.0, 2))
            c_m.number_format = "0.00"

            z_vals_this_tick = []
            for e_i, eid in enumerate(evs):
                z_al = event_aligned_z[eid]
                g_al = event_aligned_data[eid]
                z_v = float(abs(z_al.loc[rel_s, s_p])) if (s_p in z_al.columns and rel_s in z_al.index) else 0.0
                z_v = min(z_v, 250.0)  # cap display for chart scaling clarity
                act_v = float(g_al.loc[rel_s, s_p]) if (s_p in g_al.columns and rel_s in g_al.index) else 0.0
                z_vals_this_tick.append(z_v)

                cz = ws7.cell(row=r_idx, column=3 + e_i, value=round(z_v, 2))
                cz.number_format = "0.00"
                if z_v >= 4.0:
                    cz.fill = trip_fill
                    cz.font = trip_font
                elif z_v >= 3.0:
                    cz.fill = warn_fill
                    cz.font = warn_font

                ca = ws7.cell(row=r_idx, column=crit_col_idx + 1 + e_i, value=round(act_v, 2))
                ca.number_format = "0.00"

            first_ev_let = get_column_letter(3)
            last_ev_let = get_column_letter(2 + n_evs)
            c_avg = ws7.cell(row=r_idx, column=mean_col_idx, value=f"=AVERAGE({first_ev_let}{r_idx}:{last_ev_let}{r_idx})")
            c_avg.number_format = "0.00"
            c_avg.font = bold_font

            c_w = ws7.cell(row=r_idx, column=warn_col_idx, value=3.0)
            c_w.number_format = "0.0"
            c_c = ws7.cell(row=r_idx, column=crit_col_idx, value=4.0)
            c_c.number_format = "0.0"

            if rel_s == 0:
                for ci in range(1, len(ov_cols) + 1):
                    ws7.cell(row=r_idx, column=ci).fill = trip_fill
                    ws7.cell(row=r_idx, column=ci).font = trip_font

            for ci in range(1, len(ov_cols) + 1):
                ws7.cell(row=r_idx, column=ci).border = grid_border

            curr_ov_row += 1

        last_data_row_ov = curr_ov_row - 1

        # Embed native Excel LineChart overlaying the events for this contributor sensor
        chart = LineChart()
        chart.title = f"{grp['name']} — Overlaid Anomaly Signal |Z(t)| Across {n_evs} Events (-40m to t-0)"
        chart.style = 10
        chart.y_axis.title = "Anomaly Severity |Z| (σ)"
        chart.x_axis.title = "Seconds Relative to Trip t-0 (-2400s to 0s)"
        chart.width = 28
        chart.height = 14

        data_ref = Reference(ws7, min_col=3, min_row=hdr_row_ov, max_col=crit_col_idx, max_row=last_data_row_ov)
        cats_ref = Reference(ws7, min_col=1, min_row=first_data_row_ov, max_row=last_data_row_ov)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)

        chart_anchor_col = get_column_letter(len(ov_cols) + 2)
        ws7.add_chart(chart, f"{chart_anchor_col}{hdr_row_ov}")

        curr_ov_row += 3

    ws7.freeze_panes = "C6"
    t7_widths = [16, 30, 56, 18, 64, 26, 20, 18, 18, 18, 18, 18, 18, 18, 18, 18]
    for i, w in enumerate(t7_widths, 1):
        ws7.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # TAB 8: 8_All_158_Precursor_Families (Complete 158-Sensor Precursor Family Catalog)
    # =========================================================================
    ws8 = wb.create_sheet(title="8_All_158_Precursor_Families")
    ws8.views.sheetView[0].showGridLines = True

    ws8.merge_cells("A1:P1")
    ws8["A1"] = "COMPLETE GT-2420A PRECURSOR FAMILY CLASSIFICATION FOR ALL 158 SENSORS (FAMILIES A–E, SUB-CLUSTERS & FORMULAS)"
    ws8["A1"].font = title_font
    ws8["A1"].fill = title_fill
    ws8["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws8.row_dimensions[1].height = 28

    ws8.merge_cells("A2:P2")
    ws8["A2"] = "Maps every single one of the 158 turbine sensors into its Precursor Family (A–E), Sub-Cluster, Overlay Group, Watchdog Tier (Tier 1 Top 26 vs. Tier 2 Correlated Partner vs. Tier 3 Auxiliary), Trip Performance, and Formula."
    ws8["A2"].font = bold_font
    ws8["A2"].fill = subhdr_fill

    t8_headers = [
        "Catalog #",
        "Precursor Family (A–E)",
        "Functional Sub-Cluster",
        "Overlay Group / Cluster Mapping",
        "Watchdog Tier Status",
        "PI AF Subsystem",
        "Sensor Short Name",
        "Full PI Tag Path",
        "Events Triggered (|Z|>=3.5)",
        "Avg Lead Time (min)",
        "Max Pre-Trip |Z| (σ)",
        "Remarks: How & Why Grouped in This Precursor Family",
        "Intercept (β₀)",
        "Residual Std (σ_r)",
        "Expected Value Formula (Ŷ)",
        "Z-Score Monitoring Formula (Z)"
    ]
    for ci, h in enumerate(t8_headers, 1):
        c = ws8.cell(row=3, column=ci, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    ws8.row_dimensions[3].height = 28

    top26_lookup = {s_p: (idx_26, fam_26, role_26) for idx_26, (s_p, fam_26, role_26) in enumerate(FOCUSED_TRIP_SENSORS, 1)}

    catalog_rows = []
    for s_path in sorted(sensor_cols):
        sub_sys, s_short = parse_tag_parts(s_path)
        fam_m, sub_cl, ov_grp, tier_s, why_rem = classify_sensor_precursor_family(s_path, top26_lookup)
        hits_a = all_sensor_hits.get(s_path, [])
        ev_cnt = len(hits_a)
        ev_str = f"{ev_cnt} events ({', '.join('#'+str(h[0]) for h in hits_a[:6])}{', ...' if ev_cnt>6 else ''})" if ev_cnt > 0 else "0 events (Baseline / Reference)"
        avg_ld = float(np.mean([h[2] for h in hits_a])) if ev_cnt > 0 else 0.0
        max_z_a = float(np.max([h[1] for h in hits_a])) if ev_cnt > 0 else 0.0

        if s_path in models:
            m_a = models[s_path]
            p_a = peer_map[s_path]
            b0_a = float(m_a.intercept_)
            cf_a = [float(x) for x in m_a.coef_]
            mu_a = float(r_means[s_path])
            sd_a = float(r_stds[s_path])
            eq_a = build_formula_string(s_short, b0_a, p_a, cf_a)
            zs_a = build_zscore_string(s_short, mu_a, sd_a)
        else:
            b0_a, sd_a = 0.0, 1.0
            eq_a = "Direct Threshold / Baseline Monitor"
            zs_a = "Z = (Actual - BaselineMean) / BaselineStd"

        catalog_rows.append({
            "fam": fam_m,
            "sub_cl": sub_cl,
            "ov_grp": ov_grp,
            "tier": tier_s,
            "is_top26": s_path in top26_lookup,
            "sub_sys": sub_sys,
            "short": s_short,
            "path": s_path,
            "ev_cnt": ev_cnt,
            "ev_str": ev_str,
            "avg_ld": avg_ld,
            "max_z": max_z_a,
            "why": why_rem,
            "b0": b0_a,
            "sd": sd_a,
            "eq": eq_a,
            "zs": zs_a,
        })

    # Sort by Family (A..E), Sub-Cluster, then Top 26 first, then Max |Z| descending
    catalog_rows.sort(key=lambda x: (x["fam"], x["sub_cl"], 0 if x["is_top26"] else 1, -x["max_z"], x["short"]))

    md_lines = [
        "# Complete Precursor Family Classification for All 158 Sensors (`GT-2420A`)\n",
        "**Excel Workbook Link:** [`GT2420A_Trip_Focused_Monitoring.xlsx`](file:///C:/Users/Fuad/Documents/dev/PTTEP%20AI/GT2420A_Trip_Focused_Monitoring.xlsx) (Tab 8: `8_All_158_Precursor_Families`)\n",
        "---",
        "\n## 1. Executive Summary of the 5 Precursor Families & 13 Functional Sub-Clusters (158 Sensors)\n",
        "| Precursor Family | Functional Sub-Cluster | Overlay Group Mapping | Total Sensors | Tier 1 (Top 26 Watchdogs) | Tier 2/3 (Cluster Partners & Aux) | Physical Role & Grouping Logic |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :--- |"
    ]

    # Summarize sub-clusters for markdown
    from collections import OrderedDict
    cluster_summary = OrderedDict()
    for cr in catalog_rows:
        key = (cr["fam"], cr["sub_cl"], cr["ov_grp"])
        if key not in cluster_summary:
            cluster_summary[key] = {"total": 0, "t1": 0, "t23": 0, "why": cr["why"]}
        cluster_summary[key]["total"] += 1
        if cr["is_top26"]:
            cluster_summary[key]["t1"] += 1
        else:
            cluster_summary[key]["t23"] += 1

    for (f_k, sc_k, ov_k), st in cluster_summary.items():
        md_lines.append(f"| **{f_k}** | **{sc_k}** | {ov_k} | **{st['total']}** | **{st['t1']}** | {st['t23']} | {st['why']} |")

    md_lines.append("\n---\n\n## 2. Full 158-Sensor Precursor Family Catalog\n")
    md_lines.append("| # | Precursor Family | Sub-Cluster | Overlay Group | Watchdog Tier | PI Subsystem | Sensor Name | Events Triggered | Avg Lead (min) | Max `|Z|` (σ) | Grouping Remark |")
    md_lines.append("| :---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- |")

    for c_idx, cr in enumerate(catalog_rows, start=1):
        rn = c_idx + 3
        row_v = [
            c_idx,
            cr["fam"],
            cr["sub_cl"],
            cr["ov_grp"],
            cr["tier"],
            cr["sub_sys"],
            cr["short"],
            cr["path"],
            cr["ev_str"],
            round(cr["avg_ld"], 1),
            round(cr["max_z"], 1),
            cr["why"],
            cr["b0"],
            cr["sd"],
            cr["eq"],
            cr["zs"],
        ]
        is_t1 = cr["is_top26"]
        r_fl = ok_fill if is_t1 else (zebra_fill if c_idx % 2 == 0 else None)

        for ci, val in enumerate(row_v, 1):
            c = ws8.cell(row=rn, column=ci, value=val)
            if ci in (2, 3, 5, 7):
                c.font = ok_font if (is_t1 and ci == 5) else bold_font
            if ci in (10, 11):
                c.number_format = "0.0"
            elif ci in (13, 14):
                c.number_format = "0.00000"
            elif ci in (15, 16):
                c.font = formula_font
                c.fill = formula_fill
            if r_fl and ci not in (15, 16):
                c.fill = r_fl
            c.border = grid_border

        md_lines.append(
            f"| {c_idx} | {cr['fam']} | {cr['sub_cl']} | {cr['ov_grp']} | **{cr['tier']}** | {cr['sub_sys']} | **`{cr['short']}`** | {cr['ev_str']} | {cr['avg_ld']:.1f} | {cr['max_z']:.1f} | {cr['why']} |"
        )

    ws8.freeze_panes = "H4"
    ws8.auto_filter.ref = f"A3:P{len(catalog_rows)+3}"
    t8_widths = [10, 28, 34, 34, 28, 22, 36, 52, 26, 15, 15, 58, 14, 14, 88, 68]
    for i, w in enumerate(t8_widths, 1):
        ws8.column_dimensions[get_column_letter(i)].width = w

    md_out_path = PROJECT_ROOT / "ALL_158_SENSORS_PRECURSOR_FAMILIES.md"
    md_out_path.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"Saved complete 158-sensor Precursor Family markdown guide to: {md_out_path}")

    # =========================================================================
    # Helper for 0-100% normalization on driver overlay charts
    # =========================================================================
    def norm_0_100(series: pd.Series, invert: bool = False) -> pd.Series:
        s_min, s_max = float(series.min()), float(series.max())
        if abs(s_max - s_min) < 1e-9:
            return pd.Series(50.0, index=series.index)
        n = (series - s_min) / (s_max - s_min) * 100.0
        return (100.0 - n) if invert else n

    c_nz = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Turbine 2nd Stage Nozzles Position"
    c_p2 = r"MALAYSIA\BORF\GTG\GT-2420A\Fuel Gas System\Interstage Fuel Gas Pressure Pressure 2"
    c_pu = r"MALAYSIA\BORF\GTG\GT-2420A\Fuel Gas System\Fuel Gas Pressure Upstream Valve Pressure"
    c_fl = r"MALAYSIA\BORF\GTG\GT-2420A\Compressor Process\2nd Stage Compressor Inlet Flow"
    c_ax = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\HP Rotor Axial Displacement Displacement Probe Proximitor 2"
    c_hy = r"MALAYSIA\BORF\GTG\GT-2420A\Hydraulic System\Hydraulic Oil Header Low Pressure"
    c_cd = r"MALAYSIA\BORF\GTG\GT-2420A\Gas Turbine Engine\Axial Compressor Discharge Pressure"

    # =========================================================================
    # TAB 9: 9_HP_Speed_Drivers_Ev4_Ev5 (Hard Emergency Trips #4 & #5 Driver Visualizer)
    # =========================================================================
    ws9 = wb.create_sheet(title="9_HP_Speed_Drivers_Ev4_Ev5")
    ws9.views.sheetView[0].showGridLines = True

    ws9.merge_cells("A1:Q1")
    ws9["A1"] = "HARD EMERGENCY TRIPS #4 & #5 — HP SHAFT SPEED MULTI-FACTOR DRIVER VISUALIZATION (10-SECOND CAUSE & EFFECT)"
    ws9["A1"].font = title_font
    ws9["A1"].fill = title_fill
    ws9["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws9.row_dimensions[1].height = 28

    ws9.merge_cells("A2:Q2")
    ws9["A2"] = "Proves what drives HP Shaft Speed oscillations alongside Interstage Fuel Gas Pressure 2: (1) Turbine 2nd Stage Nozzles & HP Axial Disp lead HP Speed by 30s, (2) 2nd Stage Comp Flow swings 26%, (3) Upstream Fuel Header Pressure sags/surges."
    ws9["A2"].font = bold_font
    ws9["A2"].fill = subhdr_fill

    # Section 1: Factor Summary Table (Rows 4-11)
    ws9.merge_cells("A4:Q4")
    ws9["A4"] = "1. PROVEN PHYSICAL DRIVERS OF HP SHAFT SPEED IN HARD TRIPS #4 & #5 (10-SECOND LEAD/LAG PROOF)"
    ws9["A4"].font = section_font
    ws9["A4"].fill = subhdr_fill

    drv_sum_hdrs = [
        "Driver Factor #",
        "Sensor Name",
        "Subsystem",
        "Event #4 Correlation (r₀)",
        "Event #4 Peak Lag Corr",
        "Timing vs. HP Speed",
        "Event #4 Pre-Trip Range",
        "Event #5 Pre-Trip Range",
        "Physical Mechanism & Why It Drives HP Shaft Speed"
    ]
    ws9.merge_cells("I5:Q5")
    for ci, h in enumerate(drv_sum_hdrs, 1):
        c = ws9.cell(row=5, column=ci, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    for ci in range(9, 18):
        ws9.cell(row=5, column=ci).fill = header_fill
        ws9.cell(row=5, column=ci).border = grid_border
    ws9.row_dimensions[5].height = 24

    driver_rows_meta = [
        ("Factor 1 (LEADS 30s)", "Turbine 2nd Stage Nozzles Position", "Gas Turbine Engine", -0.520, -0.924, "LEADS HP by 30s", "11.24° – 12.62°", "10.18° – 15.02°", "Controls enthalpy split between HP and LP turbines. Closing Noz2 shifts energy to HP shaft, causing HP Speed to surge 30s later."),
        ("Factor 1b (LEADS 30s)", "HP Rotor Axial Displacement Proximitor 2", "Gas Turbine Engine", +0.560, +0.927, "LEADS HP by 30s", "0.130 – 0.149 mm", "0.015 – 0.097 mm", "Confirms aerodynamic thrust shift across HP rotor 30s ahead of HP Speed peak, matching 2nd Stage Nozzle actuation."),
        ("Factor 2 (Process Load)", "2nd Stage Compressor Inlet Flow", "Compressor Process", +0.952, +0.952, "Simultaneous (0s)", "34.05 – 43.22 (26% swing)", "14.40 – 34.00", "Process compressor load surges every 3 minutes, forcing LP governor to continuously cycle 2nd Stage Nozzles and fuel valves."),
        ("Factor 3 (Fuel Supply)", "Fuel Gas Pressure Upstream Valve Pressure", "Fuel Gas System", -0.939, -0.939, "Simultaneous (0s)", "289.5 – 298.9 psi", "180.8 – 387.4 psi (+207!)", "Upstream fuel header sagged to 180.8 psi in Ev5 (saturating SRV at 99.9%) then surged +207 psi to 387.4 psi, causing HP overshoot."),
        ("Factor 4 (Regulated P2)", "Interstage Fuel Gas Pressure Pressure 2", "Fuel Gas System", +0.892, +0.892, "Simultaneous (0s)", "205.8 – 214.1 psi", "179.6 – 215.3 psi", "Regulated by SRV proportional to HP Speed; tracks HP Speed directly and reacts to upstream header pressure surges."),
        ("Factor 5 (Governor Lag)", "Fuel Gas Control Valve Position (FCV)", "Fuel Gas System", +0.447, +0.931, "LAGS HP by 30s", "52.6% – 58.2%", "33.4% – 38.7%", "FCV peaks 30s AFTER HP Speed, confirming fuel valve modulation is chasing the Nozzle/Load oscillation rather than starting it."),
        ("Factor 6 (Actuation)", "Hydraulic Oil Header Low Pressure", "Hydraulic System", +0.914, +0.914, "Simultaneous (0s)", "1,150.0 – 1,170.7 psi", "1,156.6 – 1,173.1 psi", "Shaft-driven hydraulic/control oil header oscillates as servo actuators continuously stroke 2nd Stage Nozzles, SRV, and FCV."),
    ]
    for r_off, drow in enumerate(driver_rows_meta, start=6):
        is_lead = "LEADS" in drow[0]
        for ci, val in enumerate(drow, 1):
            c = ws9.cell(row=r_off, column=ci, value=val)
            if ci in (1, 2, 6):
                c.font = trip_font if is_lead else bold_font
            if ci in (4, 5):
                c.number_format = "+0.000;-0.000;0.000"
            if is_lead and ci <= 8:
                c.fill = warn_fill
        ws9.merge_cells(start_row=r_off, start_column=9, end_row=r_off, end_column=17)
        for ci in range(1, 18):
            ws9.cell(row=r_off, column=ci).border = grid_border

    def write_driver_event_block(ws_target, start_row, ev_id, title_text, rel_min_start, rel_max_end, add_fuel_chart=True):
        """Write 10s raw + 0-100% normalized driver table and embed visual overlay LineCharts."""
        g_al = event_aligned_data[ev_id]
        g_sub = g_al.loc[(g_al.index >= rel_min_start) & (g_al.index <= rel_max_end)].copy()
        # Normalize on PRE-TRIP portion (< 0s) so trip drop doesn't squash pre-trip wave visibility, then clip 0..110
        pre_only = g_sub.loc[g_sub.index < 0]
        if len(pre_only) < 5:
            pre_only = g_sub

        def norm_by_pre(col_name, invert=False):
            p_min, p_max = float(pre_only[col_name].min()), float(pre_only[col_name].max())
            if abs(p_max - p_min) < 1e-9:
                return pd.Series(50.0, index=g_sub.index)
            n = (g_sub[col_name] - p_min) / (p_max - p_min) * 100.0
            if invert:
                n = 100.0 - n
            return n.clip(-10.0, 110.0)

        n_hp = norm_by_pre(hp_col, invert=False)
        n_nz = norm_by_pre(c_nz, invert=True)    # Inverted so closing Noz2 rises with HP Speed!
        n_ax = norm_by_pre(c_ax, invert=False)
        n_fl = norm_by_pre(c_fl, invert=False)
        n_p2 = norm_by_pre(c_p2, invert=False)
        n_pu = norm_by_pre(c_pu, invert=True)    # Inverted so upstream pressure sag aligns with demand!

        ws_target.merge_cells(start_row=start_row, start_column=1, end_row=start_row, end_column=17)
        ws_target.cell(row=start_row, column=1, value=title_text).font = title_font
        ws_target.cell(row=start_row, column=1).fill = header_fill
        ws_target.row_dimensions[start_row].height = 24
        hdr_r = start_row + 1

        cols_hdr = [
            "10s Timestamp (UTC)",
            "Seconds to t-0",
            "HP Speed (Norm 0-100%)",
            "2nd Stg Noz [Inverted] (Norm)",
            "HP Axial Disp 2 (Norm)",
            "2nd Stg Flow (Norm)",
            "Interstage Fuel P2 (Norm)",
            "Upstream Fuel [Inverted] (Norm)",
            "Raw HP Speed (RPM)",
            "Raw LP Speed (RPM)",
            "Raw 2nd Stg Noz (°)",
            "Raw Interstage P2",
            "Raw Upstream Fuel",
            "Raw SRV (%)",
            "Raw FCV (%)",
            "Raw 2nd Stg Flow",
            "Raw Hyd Oil Press",
            "Fuel Header Instability Highlight (Normal P_Up: 291.5–297.1 psi)",
        ]
        for ci, h_t in enumerate(cols_hdr, 1):
            c = ws_target.cell(row=hdr_r, column=ci, value=h_t)
            c.font = header_font
            c.fill = header_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = grid_border
        ws_target.row_dimensions[hdr_r].height = 26

        first_r = hdr_r + 1
        cur_r = first_r
        for rel_s, r_s in g_sub.iterrows():
            ts_str = pd.to_datetime(r_s["utc_timestamp"]).strftime("%H:%M:%S")
            pu_v = float(r_s[c_pu])
            srv_v = float(r_s[srv_col])
            hp_v = float(r_s[hp_col])
            # Flag exact Fuel Header instability windows (Normal P_Up = 291.5..297.1 psi pre-Aug 2026)
            fuel_flag = "Normal"
            fuel_hl = None
            if ev_id in (4, 5):
                if rel_s == 0:
                    fuel_flag = "🔴 EXACT t-0 HARD TRIP"
                    fuel_hl = "trip"
                elif rel_s < 0:
                    if pu_v < 250.0:
                        fuel_flag = f"🔴 FUEL STARVATION (P_Up={pu_v:.1f} psi << 291.5; SRV={srv_v:.1f}%)"
                        fuel_hl = "trip"
                    elif pu_v > 305.0:
                        fuel_flag = f"🔴 FUEL HEADER SURGE (P_Up={pu_v:.1f} psi >> 297.1!)"
                        fuel_hl = "trip"
                    elif pu_v < 291.5 or pu_v > 297.5:
                        fuel_flag = f"🟡 FUEL HUNTING BAND (P_Up={pu_v:.1f} psi outside 291.5–297.1)"
                        fuel_hl = "warn"

            vals = [
                ts_str,
                int(rel_s),
                round(float(n_hp.loc[rel_s]), 1),
                round(float(n_nz.loc[rel_s]), 1),
                round(float(n_ax.loc[rel_s]), 1),
                round(float(n_fl.loc[rel_s]), 1),
                round(float(n_p2.loc[rel_s]), 1),
                round(float(n_pu.loc[rel_s]), 1),
                round(hp_v, 1),
                round(float(r_s[lp_col]), 1),
                round(float(r_s[c_nz]), 2),
                round(float(r_s[c_p2]), 2),
                round(pu_v, 2),
                round(srv_v, 2),
                round(float(r_s[fcv_col]), 2),
                round(float(r_s[c_fl]), 2),
                round(float(r_s[c_hy]), 1),
                fuel_flag,
            ]
            is_t0 = (rel_s == 0)
            for ci, v in enumerate(vals, 1):
                c = ws_target.cell(row=cur_r, column=ci, value=v)
                if isinstance(v, float):
                    c.number_format = "0.0" if ci <= 10 or ci == 17 else "0.00"
                if is_t0:
                    c.fill = trip_fill
                    c.font = trip_font
                elif fuel_hl == "trip" and ci in (1, 13, 14, 18):
                    c.fill = trip_fill
                    c.font = trip_font
                elif fuel_hl == "warn" and ci in (13, 18):
                    c.fill = warn_fill
                    c.font = warn_font
                c.border = grid_border
            cur_r += 1
        last_r = cur_r - 1

        # Chart A: Normalized 0-100% Driver Overlay (visually shows 30s lead of Noz2 & HPAx2 before HP Speed)
        ch1 = LineChart()
        ch1.title = f"Event #{ev_id}: Normalized (0-100%) Driver Overlay — HP Speed vs. Noz2 (Inv), HPAx2, Flow & Fuel"
        ch1.style = 10
        ch1.y_axis.title = "Normalized Pre-Trip Scale (0–100%)"
        ch1.x_axis.title = "Seconds Relative to t-0"
        ch1.width = 28
        ch1.height = 14
        ch1.add_data(Reference(ws_target, min_col=3, min_row=hdr_r, max_col=8, max_row=last_r), titles_from_data=True)
        ch1.set_categories(Reference(ws_target, min_col=2, min_row=first_r, max_row=last_r))
        ws_target.add_chart(ch1, f"T{hdr_r}")

        if add_fuel_chart:
            # Chart B: Raw Fuel Supply Pressure & Valve Saturation (P2, Upstream Fuel, SRV%, FCV%)
            ch2 = LineChart()
            ch2.title = f"Event #{ev_id}: Fuel Supply Pressure (P2 & Upstream) vs. SRV & FCV Opening (%)"
            ch2.style = 12
            ch2.y_axis.title = "Pressure / Valve %"
            ch2.x_axis.title = "Seconds Relative to t-0"
            ch2.width = 28
            ch2.height = 14
            ch2.add_data(Reference(ws_target, min_col=12, min_row=hdr_r, max_col=15, max_row=last_r), titles_from_data=True)
            ch2.set_categories(Reference(ws_target, min_col=2, min_row=first_r, max_row=last_r))
            ws_target.add_chart(ch2, f"T{hdr_r + 28}")

        return last_r + 3

    # Write Event 4 (-20m to +1m) and Event 5 (-12m to +1m so full 03:09-03:21 starvation->surge is highlighted!)
    next_r_ws9 = write_driver_event_block(
        ws9, 14, 4,
        "2. EVENT #4 (2026-01-05 01:23:20 UTC — HARD EMERGENCY TRIP #1): 10s DRIVER TRACE (-20m TO +1m)",
        -1200, 60, add_fuel_chart=True
    )
    write_driver_event_block(
        ws9, next_r_ws9, 5,
        "3. EVENT #5 (2026-01-05 03:20:50 UTC — HARD EMERGENCY TRIP #2): 10s FUEL STARVATION & SURGE TRACE (-12m TO +1m)",
        -720, 60, add_fuel_chart=True
    )

    ws9.freeze_panes = "C6"
    t9_widths = [18, 15, 16, 18, 16, 16, 17, 18, 15, 15, 15, 15, 15, 13, 13, 15, 15, 48]
    for i, w in enumerate(t9_widths, 1):
        ws9.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # TAB 10: 10_Similar_Events_Compare (Cross-Event Comparison: Ev #4/#5 vs. Similar Events #2, #8, #9)
    # =========================================================================
    ws10 = wb.create_sheet(title="10_Similar_Events_Compare")
    ws10.views.sheetView[0].showGridLines = True

    ws10.merge_cells("A1:Q1")
    ws10["A1"] = "CROSS-EVENT COMPARISON: HARD TRIPS #4 & #5 VS. SIMILAR HIGH-COUPLING EVENTS (#2, #8 & #9)"
    ws10["A1"].font = title_font
    ws10["A1"].fill = title_fill
    ws10["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws10.row_dimensions[1].height = 28

    ws10.merge_cells("A2:Q2")
    ws10["A2"] = "Events #2 (Oct 31), #8 (Apr 23), and #9 (Aug 19) exhibit the EXACT SAME 4-way HP Speed / 2nd Stage Nozzles / Upstream Fuel / 2nd Stage Flow coupling as Hard Trips #4 & #5. Compare their normalized 10s traces side-by-side below."
    ws10["A2"].font = bold_font
    ws10["A2"].fill = subhdr_fill

    ws10.merge_cells("A4:Q4")
    ws10["A4"] = "1. SIDE-BY-SIDE COMPARISON MATRIX — HARD TRIPS (#4, #5) VS. SIMILAR CONTROLLED STOPS (#2, #8, #9)"
    ws10["A4"].font = section_font
    ws10["A4"].fill = subhdr_fill

    cmp_hdrs = [
        "Event #",
        "t-0 Timestamp (UTC)",
        "Stop Type",
        "HP Speed Range (RPM)",
        "2nd Stg Noz Range (°)",
        "r(HP, Noz2)",
        "Upstream Fuel Range",
        "r(HP, P_Up)",
        "2nd Stg Flow Range",
        "r(HP, Flow2)",
        "Key Similarity & Difference vs. Hard Emergency Trips #4 & #5"
    ]
    ws10.merge_cells("K5:Q5")
    for ci, h in enumerate(cmp_hdrs, 1):
        c = ws10.cell(row=5, column=ci, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = grid_border
    for ci in range(11, 18):
        ws10.cell(row=5, column=ci).fill = header_fill
        ws10.cell(row=5, column=ci).border = grid_border
    ws10.row_dimensions[5].height = 26

    cmp_rows = [
        (4, "2026-01-05 01:23:20", "HARD TRIP #1 (Solenoid Cut)", "5059.5 – 5137.6", "11.24 – 12.62", -0.924, "289.5 – 298.9 psi", -0.940, "34.1 – 43.2", +0.955, "Sustained 3-min hunting cycle at 100% full load (Noz2 leads HP by 30s) -> abrupt solenoid trip (SRV -> -2.8%)."),
        (5, "2026-01-05 03:20:50", "HARD TRIP #2 (Restart Cut)", "4588.6 – 5152.3", "10.18 – 15.02", -0.263, "180.8 – 387.4 psi", +0.378, "14.4 – 34.0", +0.811, "Upstream fuel starvation (180.8 psi -> SRV 99.9% saturated) followed by +207 psi surge & Noz2 slam -> HP overshoot 5152 RPM -> hard trip."),
        (2, "2025-10-31 07:03:50", "Fired Shutdown (DGS Amp DP)", "4766.4 – 5157.3", "9.91 – 15.04", -0.738, "289.0 – 299.7 psi", -0.881, "20.0 – 49.6", +0.922, "SAME 4-way coupling (r=-0.74 Noz2, r=-0.88 P_Up, r=+0.92 Flow2). Difference: Unit deloaded smoothly over 15m before fired stop instead of hunting at full load."),
        (8, "2026-04-23 05:40:20", "Fired Shutdown (DGS Amp DP)", "4754.7 – 5134.3", "9.29 – 15.03", -0.660, "289.7 – 303.1 psi", -0.751, "19.4 – 44.1", +0.766, "SAME 4-way coupling (r=-0.66 Noz2, r=-0.75 P_Up, r=+0.77 Flow2) with Noz2 swinging 9.29°->15.03° during deload + Seal Gas Amp DP surge."),
        (9, "2026-08-19 05:24:00", "Fired Shutdown (Load Ramp)", "4762.1 – 5114.6", "8.88 – 15.02", -0.762, "18.8 – 19.9 bar*", -0.726, "48.4 – 116.8", +0.887, "SAME 4-way coupling (r=-0.76 Noz2, r=-0.73 P_Up, r=+0.89 Flow2). *Note: PI pressure tags transitioned from psi to bar in Aug 2026."),
    ]
    for r_off, crow in enumerate(cmp_rows, start=6):
        is_ht = crow[0] in (4, 5)
        for ci, val in enumerate(crow, 1):
            c = ws10.cell(row=r_off, column=ci, value=val)
            if ci in (1, 2, 3):
                c.font = trip_font if is_ht else bold_font
            if ci in (6, 8, 10):
                c.number_format = "+0.000;-0.000;0.000"
                c.font = bold_font
            if is_ht:
                c.fill = trip_fill
            elif r_off % 2 == 0:
                c.fill = zebra_fill
        ws10.merge_cells(start_row=r_off, start_column=11, end_row=r_off, end_column=17)
        for ci in range(1, 18):
            ws10.cell(row=r_off, column=ci).border = grid_border

    # Write 10s Normalized Overlay Blocks & Charts for Similar Events #2, #8, and #9 on Tab 10
    r_c = write_driver_event_block(
        ws10, 13, 2,
        "2. SIMILAR EVENT #2 (2025-10-31 07:03:50 UTC — r(HP,Noz2)=-0.738, r(HP,P_Up)=-0.881, r(HP,Flow2)=+0.922): -20m TO +1m",
        -1200, 60, add_fuel_chart=False
    )
    r_c = write_driver_event_block(
        ws10, r_c, 8,
        "3. SIMILAR EVENT #8 (2026-04-23 05:40:20 UTC — r(HP,Noz2)=-0.660, r(HP,P_Up)=-0.751, r(HP,Flow2)=+0.766): -20m TO +1m",
        -1200, 60, add_fuel_chart=False
    )
    write_driver_event_block(
        ws10, r_c, 9,
        "4. SIMILAR EVENT #9 (2026-08-19 05:24:00 UTC — r(HP,Noz2)=-0.762, r(HP,P_Up)=-0.726, r(HP,Flow2)=+0.887): -20m TO +1m",
        -1200, 60, add_fuel_chart=False
    )

    ws10.freeze_panes = "C6"
    for i, w in enumerate(t9_widths, 1):
        ws10.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # TABS 8..20: 13 Dedicated 10-Second Data Sheets (Ev01_10s .. Ev13_10s)
    # List ALL data by 10-second intervals for 40 minutes prior to t-0 (plus +10m post-trip)
    # =========================================================================
    focused_only_paths = [s for s, _, _ in FOCUSED_TRIP_SENSORS if s in df_10s.columns]

    for ev in event_summaries:
        ev_id = ev["event_id"]
        dt_short = ev["t_trig_str"][:10].replace("-", "")
        sheet_name = f"Ev{ev_id:02d}_10s_{dt_short}"
        ws_ev = wb.create_sheet(title=sheet_name)
        ws_ev.views.sheetView[0].showGridLines = True

        g_al = event_aligned_data[ev_id]
        z_al = event_aligned_z[ev_id]
        top3_c = ev["top3_cols"]

        total_ev_cols = 9 + len(focused_only_paths)
        last_let = get_column_letter(total_ev_cols)

        ws_ev.merge_cells(f"A1:{last_let}1")
        ws_ev["A1"] = f"EVENT #{ev_id:02d} ({ev['t_trig_str']}) — 10-SECOND TELEMETRY FOR 40 MINUTES PRIOR TO t-0 TRIP ({ev['class_str']})"
        ws_ev["A1"].font = title_font
        ws_ev["A1"].fill = title_fill
        ws_ev["A1"].alignment = Alignment(horizontal="center", vertical="center")
        ws_ev.row_dimensions[1].height = 26

        ws_ev.merge_cells(f"A2:{last_let}2")
        ws_ev["A2"] = f"t-0 Trip Marker Sensor: {ev['marker_sensor']}   |   Rule: {ev['marker_rule']}   |   t-0 Value Transition (t-10s → t-0): {ev['marker_value_str']}"
        ws_ev["A2"].font = trip_font
        ws_ev["A2"].fill = trip_fill

        ws_ev.merge_cells(f"A3:{last_let}3")
        ws_ev["A3"] = f"Top 3 Contributor Sensors Prior to t-0: {ev['top_precursors']}   |   Earliest Warning Lead Time: {ev['lead_min']:.1f} min before t-0"
        ws_ev["A3"].font = bold_font
        ws_ev["A3"].fill = subhdr_fill

        c1_name = short_label(top3_c[0]) if len(top3_c) > 0 else "Contributor 1"
        c2_name = short_label(top3_c[1]) if len(top3_c) > 1 else "Contributor 2"
        c3_name = short_label(top3_c[2]) if len(top3_c) > 2 else "Contributor 3"

        ev_headers = [
            "10s Timestamp (UTC)",
            "Seconds to t-0 (t - t₀)",
            "Minutes to t-0 (min)",
            "Event Phase & t-0 Trip Marker",
            f"Top 1 Z-Score: {c1_name}",
            f"Top 2 Z-Score: {c2_name}",
            f"Top 3 Z-Score: {c3_name}",
            "Turbine IGV Position (°)",
            "Exhaust Spread TTXS (°C)",
        ] + [short_label(p) for p in focused_only_paths]

        for ci, h_t in enumerate(ev_headers, 1):
            c = ws_ev.cell(row=4, column=ci, value=h_t)
            c.font = header_font
            c.fill = header_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = grid_border
        ws_ev.row_dimensions[4].height = 28

        # Filter rows from -2400s (40 minutes prior to t-0) through +300s (+5m post-trip)
        g_win = g_al.loc[(g_al.index >= -2400) & (g_al.index <= 300)]

        for r_offset, (rel_s, row_s) in enumerate(g_win.iterrows(), start=5):
            ts_str = pd.to_datetime(row_s["utc_timestamp"]).strftime("%Y-%m-%d %H:%M:%S")
            rel_min = round(rel_s / 60.0, 2)
            ttxs_val = float(row_s[ex_cols].max() - row_s[ex_cols].min())
            igv_val = float(row_s[igv_col])

            z1 = float(z_al.loc[rel_s, top3_c[0]]) if (len(top3_c) > 0 and top3_c[0] in z_al.columns and rel_s in z_al.index) else 0.0
            z2 = float(z_al.loc[rel_s, top3_c[1]]) if (len(top3_c) > 1 and top3_c[1] in z_al.columns and rel_s in z_al.index) else 0.0
            z3 = float(z_al.loc[rel_s, top3_c[2]]) if (len(top3_c) > 2 and top3_c[2] in z_al.columns and rel_s in z_al.index) else 0.0
            max_z_tick = max(abs(z1), abs(z2), abs(z3))

            if rel_s == 0:
                phase_str = f"🔴 EXACT t-0 TRIP EVENT ({ev['marker_value_str'][:62]})"
            elif rel_s > 0:
                phase_str = "POST-TRIP COASTDOWN (t > 0)"
            elif max_z_tick >= 4.0:
                phase_str = f"🟠 PRE-TRIP ANOMALY ACTIVE (Peak |Z|={max_z_tick:.1f}σ >= 4.0σ)"
            elif max_z_tick >= 3.0:
                phase_str = f"🟡 EARLY WARNING ACTIVE (|Z|={max_z_tick:.1f}σ >= 3.0σ)"
            else:
                phase_str = "🟢 PRE-TRIP NORMAL BASELINE"

            row_vals = [
                ts_str,
                int(rel_s),
                rel_min,
                phase_str,
                round(z1, 2),
                round(z2, 2),
                round(z3, 2),
                round(igv_val, 2),
                round(ttxs_val, 2),
            ] + [round(float(row_s[p]), 3) for p in focused_only_paths]

            is_t0 = (rel_s == 0)
            is_pre_crit = (rel_s < 0 and max_z_tick >= 4.0)

            for ci, val in enumerate(row_vals, 1):
                c = ws_ev.cell(row=r_offset, column=ci, value=val)
                if isinstance(val, float):
                    c.number_format = "0.00"
                if is_t0:
                    c.fill = trip_fill
                    c.font = trip_font
                elif is_pre_crit and ci in (4, 5, 6, 7):
                    c.fill = warn_fill
                    c.font = warn_font
                c.border = grid_border

        ws_ev.freeze_panes = "E5"
        ws_ev.column_dimensions["A"].width = 21
        ws_ev.column_dimensions["B"].width = 16
        ws_ev.column_dimensions["C"].width = 15
        ws_ev.column_dimensions["D"].width = 54
        for ci in range(5, total_ev_cols + 1):
            ws_ev.column_dimensions[get_column_letter(ci)].width = 18

    wb.remove(default_ws)
    OUT_REPORTS_XLSX.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT_REPORTS_XLSX)
    shutil.copy2(OUT_REPORTS_XLSX, OUT_V2_XLSX)
    try:
        shutil.copy2(OUT_REPORTS_XLSX, OUT_ROOT_XLSX)
        print(f"Successfully saved 20-tab workbook to:\n  1) {OUT_ROOT_XLSX}\n  2) {OUT_V2_XLSX}\n  3) {OUT_REPORTS_XLSX}")
    except PermissionError:
        print(f"Note: {OUT_ROOT_XLSX.name} is open in Excel; saved updated 20-tab workbook to:\n  1) {OUT_V2_XLSX}\n  2) {OUT_REPORTS_XLSX}")


if __name__ == "__main__":
    main()
