"""WP1: Interactive Cluster Sizing & Joint (Cloud, Model, N) Optimization."""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import streamlit as st

from lib.cluster_sizing import (
    DEFAULT_CANDIDATE_SERVERS,
    load_provider_tiers,
    recommend_model_and_cluster,
)
from lib.constants import PROJECT_ROOT
from lib.data_loading import get_active_dms_dir, load_live_data


GOAL_PRESETS: dict[str, tuple[float, float, float]] = {
    "Balanced (Best Overall Trade-off)": (0.40, 0.30, 0.30),
    "Fastest Speed (Minimum Latency)": (0.80, 0.10, 0.10),
    "High Speed (Within 1% of Fastest)": (0.70, 0.15, 0.15),
    "Lowest Financial Cost (Budget First)": (0.10, 0.80, 0.10),
    "Lowest Carbon Footprint (Green First)": (0.10, 0.10, 0.80),
}

SERVER_RANGE_OPTIONS: dict[str, int] = {
    "Any (1 – 10,000 servers)": 10_000,
    "Small Cluster (1 – 16 servers)": 16,
    "Medium Cluster (1 – 64 servers)": 64,
    "Large Cluster (1 – 256 servers)": 256,
    "Enterprise Cluster (1 – 1,000 servers)": 1_000,
}


def _load_dataset() -> tuple[pd.DataFrame, str, Path | None]:
    bust = st.session_state.get("data_bust", "init")
    dms_dir = get_active_dms_dir()
    df_live, _ = load_live_data(bust, str(dms_dir))
    if not df_live.empty:
        return df_live, "Active Pipeline Run", dms_dir
    for fallback in [
        PROJECT_ROOT / "Output" / "costs_TPC_C.csv",
        PROJECT_ROOT / "costs_TPC_C.csv",
        Path("costs_TPC_C.csv"),
        PROJECT_ROOT / "data" / "costs_TPC_C.csv",
    ]:
        if fallback.exists():
            return pd.read_csv(fallback), f"Benchmark ({fallback.name})", fallback
    return pd.DataFrame(), "", None


def _fmt_eur(v: float) -> str:
    if v >= 1e9:
        return f"{v/1e9:,.2f}B EUR"
    if v >= 1e6:
        return f"{v/1e6:,.2f}M EUR"
    if v >= 1e3:
        return f"{v/1e3:,.2f}K EUR"
    return f"{v:,.2f} EUR"


def _build_traceability_payload(
    df_vol: pd.DataFrame,
    source_name: str,
    source_path: Path | None,
    selected_vol: int,
    selected_tier: str,
    goal: str,
    candidate_servers: list[int],
    top_df: pd.DataFrame,
) -> str:
    data_hash = hashlib.sha256(
        pd.util.hash_pandas_object(df_vol, index=True).values.tobytes()
    ).hexdigest()[:16]

    jar_files = sorted(p.name for p in PROJECT_ROOT.glob("*.jar"))
    try:
        java_ver = subprocess.check_output(
            ["java", "-version"], stderr=subprocess.STDOUT, text=True, timeout=2
        ).splitlines()[0]
    except Exception:
        java_ver = "unavailable"

    payload = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "traceability": {
            "source_name": source_name,
            "source_path": str(source_path) if source_path else None,
            "workload_data_hash_sha256_16": data_hash,
            "jars_present": jar_files,
            "java_runtime": java_ver,
        },
        "configuration": {
            "workload_data_volume_wh": int(selected_vol),
            "cloud_provider_selection": selected_tier,
            "optimization_goal": goal,
            "candidate_server_counts": candidate_servers,
        },
        "top_recommendations": top_df[
            ["cloud_tier", "xml_file", "servers", "total_time_cost", "total_financial_cost", "total_environmental_cost"]
        ].to_dict(orient="records"),
    }
    return json.dumps(payload, indent=2)


def render() -> None:
    df, source_name, source_path = _load_dataset()
    if df.empty:
        st.warning("No cost simulation data found. Run the Pipeline or place costs_TPC_C.csv in the project root.")
        return

    volumes = sorted(df["data_volume"].dropna().unique().astype(int).tolist())
    tiers = load_provider_tiers(PROJECT_ROOT / "providers_db" / "providers.db")
    tier_map = {t["label"]: t for t in tiers}

    # --- STEP 1: CLEAR USER REQUIREMENTS (INCLUDING SERVER RANGE) ---
    st.markdown("### ")
    c1, c2, c3, c4 = st.columns([1.05, 1.35, 1.35, 1.15])
    with c1:
        selected_vol = st.selectbox(
            "Workload Data Size",
            volumes,
            index=min(2, len(volumes) - 1),
            format_func=lambda v: f"{v:,} wh (~{v // 10:,} GB)" if v < 10_000 else f"{v:,} wh (~{v / 10_000:,.1f} TB)",
        )
    with c2:
        auto_label = "Auto-Select Best Instance (All WP2 Providers)"
        selected_tier_label = st.selectbox(
            "Cloud Provider & Instance (WP2)",
            [auto_label] + list(tier_map.keys()),
            index=0,
        )
    with c3:
        goal = st.selectbox("What matters most to you?", list(GOAL_PRESETS.keys()))
    with c4:
        server_range_label = st.selectbox("Server Count Range", list(SERVER_RANGE_OPTIONS.keys()), index=0)

    max_srv = SERVER_RANGE_OPTIONS[server_range_label]
    candidate_servers = [s for s in DEFAULT_CANDIDATE_SERVERS if s <= max_srv] or [DEFAULT_CANDIDATE_SERVERS[0]]

    weights = GOAL_PRESETS[goal]
    df_vol = df[df["data_volume"] == selected_vol].copy()
    target_tiers = tiers if selected_tier_label == auto_label else [tier_map[selected_tier_label]]

    all_candidates: list[pd.DataFrame] = []
    for t in target_tiers:
        sub = recommend_model_and_cluster(
            df_vol,
            tier=t,
            candidate_servers=candidate_servers,
            weights=weights,
            max_time=None,
            max_fin=None,
            max_env=None,
            top_k=len(df_vol),
        )
        if not sub.empty:
            sub = sub.copy()
            sub["cloud_tier"] = t["label"]
            all_candidates.append(sub)

    if not all_candidates:
        st.info("No matching setups available for this configuration.")
        return

    ranked_df = pd.concat(all_candidates, ignore_index=True)

    # Fair global normalization across all evaluated schemas, servers, and cloud tiers
    t_min, t_max = ranked_df["total_time_cost"].min(), ranked_df["total_time_cost"].max()
    f_min, f_max = ranked_df["total_financial_cost"].min(), ranked_df["total_financial_cost"].max()
    e_min, e_max = ranked_df["total_environmental_cost"].min(), ranked_df["total_environmental_cost"].max()

    norm_t = (ranked_df["total_time_cost"] - t_min) / (t_max - t_min + 1e-12)
    norm_f = (ranked_df["total_financial_cost"] - f_min) / (f_max - f_min + 1e-12)
    norm_e = (ranked_df["total_environmental_cost"] - e_min) / (e_max - e_min + 1e-12)
    w_t, w_f, w_e = weights
    ranked_df["global_score"] = w_t * norm_t + w_f * norm_f + w_e * norm_e
    ranked_df = ranked_df.sort_values("global_score", ascending=True).reset_index(drop=True)

    # Apply relative goal filter
    if "1% of Fastest" in goal:
        ranked_df = ranked_df[ranked_df["total_time_cost"] <= t_min * 1.01]
    elif "Fastest Speed" in goal:
        ranked_df = ranked_df[ranked_df["total_time_cost"] <= t_min * 1.05]
    elif "Lowest Financial" in goal:
        ranked_df = ranked_df[ranked_df["total_financial_cost"] <= f_min * 1.05]
    elif "Lowest Carbon" in goal:
        ranked_df = ranked_df[ranked_df["total_environmental_cost"] <= e_min * 1.05]

    best = ranked_df.iloc[0]
    best_schema = best["xml_file"]
    best_servers = int(best["servers"])
    best_cloud = best["cloud_tier"]

    # --- STEP 2: UNIFIED RECOMMENDATION ---
    st.markdown("###  Recommended Infrastructure & Schema")
    st.markdown(
        f"<div style='background:#DCFCE7;border-left:5px solid #16A34A;color:#14532D;padding:14px 18px;border-radius:8px;font-size:15px;margin-bottom:14px'>"
        f"Deploy <b>{best_servers} servers</b> on <b>{best_cloud}</b> using schema <b>{best_schema}</b>."
        f"</div>",
        unsafe_allow_html=True,
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Recommended Servers", f"{best_servers} servers")
    k2.metric("Expected Latency", f"{best['total_time_cost']:,.2f} s")
    k3.metric("Estimated Cost", _fmt_eur(best["total_financial_cost"]))
    k4.metric("Carbon Footprint", f"{best['total_environmental_cost']:,.2f} kg CO2")

    # --- STEP 3: TOP 5 ALTERNATIVES ---
    st.markdown("### Best Combinations")
    top_df = ranked_df.head(5).copy()
    display_df = top_df[
        ["cloud_tier", "xml_file", "servers", "total_time_cost", "total_financial_cost", "total_environmental_cost"]
    ].copy()
    display_df.insert(0, "Rank", [f"#{i+1}" for i in range(len(display_df))])
    display_df.columns = ["Rank", "Cloud Instance (WP2)", "Database Schema", "Servers", "Latency (s)", "Cost (EUR)", "CO2 (kg)"]
    st.dataframe(
        display_df.style.format(
            {
                "Latency (s)": "{:,.2f}",
                "Cost (EUR)": "{:,.2f}",
                "CO2 (kg)": "{:,.2f}",
            }
        ),
        use_container_width=True,
        hide_index=True,
    )

    # --- TRACEABILITY FOOTER & EXPORT ---
    trace_json = _build_traceability_payload(
        df_vol=df_vol,
        source_name=source_name,
        source_path=source_path,
        selected_vol=selected_vol,
        selected_tier=selected_tier_label,
        goal=goal,
        candidate_servers=candidate_servers,
        top_df=top_df,
    )
    f_col1, f_col2 = st.columns([3, 1])
    with f_col1:
        st.caption(
            f"Data source: {source_name} ({len(df):,} runs, {df['xml_file'].nunique()} schemas, "
            f"{len(tiers)} WP2 tiers, candidate range: {candidate_servers[0]}–{candidate_servers[-1]} servers)"
        )
    with f_col2:
        st.download_button(
            label="Export Run Traceability (JSON)",
            data=trace_json,
            file_name=f"wp1_recommendation_{selected_vol}wh.json",
            mime="application/json",
            use_container_width=True,
        )