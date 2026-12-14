"""WP1: Simple Pre-Simulation Cluster Dimensioning UI."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from lib.cluster_sizing import (
    MongoSizingParams,
    apply_servers_to_config,
    compute_mongo_volumes,
    evaluate_sizing_policies,
    load_wp2_instances,
    parse_workload_from_inputs,
)
from lib.constants import PROJECT_ROOT

SIMPLE_POLICY_LABELS = {
    "P1: Warm-Start (All Data + Indexes)": "P2: MongoDB Atlas Warm-Start (Working Set + Indexes in 60% RAM)",
    "P2: Baseline (RAM & 3x Disk) x 2": "P1: Supervisor Formula (vol_DB in RAM & 3x Storage) * 2",
    "P3: Sharded (3 Nodes / Shard)": "P3: Sharded Replica-Set Topology (Shards * RF=3)",
    "P4: Hot-Index (Indexes + 25% Data)": "P4: Hot-Index Working Set (Indexes + 25% Hot Docs in RAM)",
}


def render() -> None:
    st.markdown("### Cluster Sizing Calculator")
    st.caption("Compute required cloud servers and monthly cost before simulation.")

    specs = parse_workload_from_inputs()
    instances = load_wp2_instances(PROJECT_ROOT / "providers_db" / "providers.db")

    # --- STEP 1: CLEAN 2x2 GRID (NO OVERLAPPING DROPDOWNS) ---
    r1_c1, r1_c2 = st.columns(2)
    with r1_c1:
        scale_labels = {f"{s.warehouse_count:,} warehouses ({s.raw_data_gb:,.1f} GB)": s for s in specs}
        selected_scale = scale_labels[st.selectbox("1. Database Size", list(scale_labels.keys()))]
    with r1_c2:
        policy_choice = st.selectbox("2. Sizing Rule", list(SIMPLE_POLICY_LABELS.keys()))
        internal_policy = SIMPLE_POLICY_LABELS[policy_choice]

    r2_c1, r2_c2 = st.columns([0.9, 2.1])
    providers = sorted({inst["provider"] for inst in instances})
    with r2_c1:
        selected_provider = st.selectbox("3. Cloud Provider ", providers)
    provider_instances = [inst for inst in instances if inst["provider"] == selected_provider]
    instance_map = {inst["label"]: inst for inst in provider_instances}
    with r2_c2:
        selected_inst = instance_map[st.selectbox("4. Server & Region ", list(instance_map.keys()))]

    wp2_ssd = selected_inst.get("storage_gb")
    wp2_stype = selected_inst.get("storage_type") or "network disk"
    has_wp2_local_ssd = wp2_ssd is not None and float(wp2_ssd) > 0

    # --- PLAIN-ENGLISH SAFETY & STORAGE SETTINGS ---
    with st.expander("Advanced Settings (Safety Limits & Storage)", expanded=False):
        a1, a2, a3, a4 = st.columns(4)
        ssd_display = f"{float(wp2_ssd):g} GB ({wp2_stype})" if has_wp2_local_ssd else f"Elastic ({wp2_stype})"
        a1.markdown(
            f"<div style='font-size:14px;margin-bottom:4px'>Server Storage </div>"
            f"<div style='background:#F1F5F9;border:1px solid #CBD5E1;color:#0F172A;padding:8px 12px;border-radius:8px;font-weight:600;font-size:13px'>"
            f"{ssd_display}</div>",
            unsafe_allow_html=True,
        )
        ram_pct = a2.slider(
            "Safe RAM Limit (%)",
            min_value=40,
            max_value=80,
            value=60,
            step=5,
            help="Max % of server RAM MongoDB can use (60% leaves 40% free for Linux OS and connections).",
        )
        ssd_pct = a3.slider(
            "Safe Disk Limit (%)",
            min_value=40,
            max_value=80,
            value=60,
            step=5,
            help="Max % of local SSD space to fill (60% leaves 40% free for MongoDB compaction and replication logs).",
        )
        comp_pct = a4.slider(
            "Disk Size After Compression (%)",
            min_value=20,
            max_value=100,
            value=50,
            step=5,
            help="50% means MongoDB Snappy compression shrinks raw data to half its size on disk (100% = uncompressed).",
        )

    ram_cap = ram_pct / 100.0
    storage_cap = ssd_pct / 100.0
    compression_ratio = comp_pct / 100.0

    params = MongoSizingParams(
        ram_utilization_cap=ram_cap,
        storage_utilization_cap=storage_cap,
        compression_ratio=compression_ratio,
    )

    vols = compute_mongo_volumes(selected_scale, params)
    policy_df = evaluate_sizing_policies(selected_scale, selected_inst, params)
    chosen_row = policy_df[policy_df["policy"] == internal_policy].iloc[0]
    rec_servers = int(chosen_row["servers"])

    # --- STEP 2: CLEAR ANSWER BOX ---
    usable_ram = selected_inst["ram_gb"] * ram_cap
    if has_wp2_local_ssd:
        usable_ssd = float(wp2_ssd) * storage_cap
        disk_phrase = f"and <b>{usable_ssd:,.0f} GB local disk</b> ({wp2_stype} at {ssd_pct}%)"
    else:
        disk_phrase = f"with <b>elastic network disk</b> ({wp2_stype}, sized by RAM)"

    st.markdown(
        f"<div style='background:#DCFCE7;border-left:5px solid #16A34A;color:#14532D;padding:14px 18px;border-radius:8px;font-size:15px;margin:12px 0'>"
        f"You need <b>{rec_servers} servers</b> of <b>{selected_inst['provider']} {selected_inst['instance']}</b> ({selected_inst['city']}).<br>"
        f"<span style='font-size:13px'>Why: Your database needs <b>{vols['working_set_ram_gb']:,.1f} GB RAM</b> and <b>{vols['effective_storage_gb']:,.1f} GB disk</b>, "
        f"while each server safely provides <b>{usable_ram:,.1f} GB RAM</b> (at {ram_pct}%) {disk_phrase}. "
        f"Limiting factor: <b>{chosen_row['bottleneck']}</b>.</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    k1, k2, k3 = st.columns(3)
    k1.metric("Servers Needed", f"{rec_servers} servers")
    k2.metric("RAM Needed vs. Server Limit", f"{vols['working_set_ram_gb']:,.1f} GB / {usable_ram:,.1f} GB")
    k3.metric("Estimated Monthly Cost", f"€{chosen_row['est_monthly_usd']:,.2f} / mo")

    # --- STEP 3: SERVER COUNTS FOR ALL DATA SIZES -> CONFIG.TXT ---
    st.markdown("### Server Counts Across All Data Sizes")
    scale_rows = []
    computed_servers: set[int] = set()
    for sp in specs:
        sp_row = evaluate_sizing_policies(sp, selected_inst, params)
        matched = sp_row[sp_row["policy"] == internal_policy].iloc[0]
        srv = int(matched["servers"])
        computed_servers.add(srv)
        v_sp = compute_mongo_volumes(sp, params)
        scale_rows.append(
            {
                "Database Size": f"{sp.warehouse_count:,} warehouses",
                "RAM Needed (GB)": round(v_sp["working_set_ram_gb"], 1),
                "Disk Needed (GB)": round(v_sp["effective_storage_gb"], 1),
                "Servers Needed": srv,
                "Limiting Factor": matched["bottleneck"],
            }
        )

    st.dataframe(pd.DataFrame(scale_rows), use_container_width=True, hide_index=True)

    sorted_servers = sorted(computed_servers)
    st.caption(f"Ready for `config.txt`: `nbrServers  {'  '.join(str(s) for s in sorted_servers)}`")

    b1, b2 = st.columns([1.2, 1.0])
    with b1:
        if st.button("Save These Server Counts to config.txt", type="primary", use_container_width=True):
            written = apply_servers_to_config(sorted_servers)
            st.success(f"Saved {written} to Input/config.txt and conf/config.txt!")
    with b2:
        trace_payload = json.dumps(
            {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "wp2_instance": selected_inst,
                "sizing_rule": policy_choice,
                "computed_nbrServers": sorted_servers,
                "scale_breakdown": scale_rows,
            },
            indent=2,
        )
        st.download_button(
            "Download Summary (JSON)",
            data=trace_payload,
            file_name="wp1_cluster_sizing.json",
            mime="application/json",
            use_container_width=True,
        )