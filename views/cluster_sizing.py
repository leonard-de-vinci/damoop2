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
    "P2: Baseline (RAM & 3x Disk) × 2": "P1: Supervisor Formula (vol_DB in RAM & 3x Storage) * 2",
    "P3: Sharded (3 Nodes / Shard)": "P3: Sharded Replica-Set Topology (Shards * RF=3)",
    "P4: Hot-Index (Indexes + 25% Data)": "P4: Hot-Index Working Set (Indexes + 25% Hot Docs in RAM)",
}


def render() -> None:
    st.markdown("### Cluster Sizing Calculator")
    st.caption("Calculate how many cloud servers your database needs before running DaMoOp's cost simulator.")

    specs = parse_workload_from_inputs()
    instances = load_wp2_instances(PROJECT_ROOT / "providers_db" / "providers.db")
    instance_map = {inst["label"]: inst for inst in instances}

    # --- STEP 1: ONLY 3 SIMPLE CHOICES ---
    c1, c2, c3 = st.columns([1.0, 1.4, 1.2])
    with c1:
        scale_labels = {f"{s.warehouse_count:,} warehouses ({s.raw_data_gb:,.1f} GB)": s for s in specs}
        selected_scale = scale_labels[st.selectbox("1. Database Size", list(scale_labels.keys()))]
    with c2:
        selected_inst = instance_map[st.selectbox("2. Cloud Server (WP2)", list(instance_map.keys()))]
    with c3:
        policy_choice = st.selectbox("3. Sizing Rule", list(SIMPLE_POLICY_LABELS.keys()))
        internal_policy = SIMPLE_POLICY_LABELS[policy_choice]

    # --- OPTIONAL ADVANCED SETTINGS (COLLAPSED BY DEFAULT) ---
    with st.expander("Advanced MongoDB Settings (60% RAM / 60% SSD Caps)", expanded=False):
        a1, a2, a3, a4 = st.columns(4)
        node_ssd_gb = a1.number_input("SSD per Server (GB)", min_value=50.0, max_value=16000.0, value=500.0, step=50.0)
        ram_cap = a2.slider("Max RAM Used", 0.40, 0.80, 0.60, 0.05)
        storage_cap = a3.slider("Max SSD Used", 0.40, 0.80, 0.60, 0.05)
        compression_ratio = a4.slider("Disk Compression", 0.20, 1.00, 0.50, 0.05)

    params = MongoSizingParams(
        node_ssd_gb=float(node_ssd_gb),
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
    usable_ssd = node_ssd_gb * storage_cap
    st.markdown(
        f"<div style='background:#DCFCE7;border-left:5px solid #16A34A;color:#14532D;padding:14px 18px;border-radius:8px;font-size:15px;margin:12px 0'>"
        f"You need <b>{rec_servers} servers</b> of <b>{selected_inst['provider']} {selected_inst['instance']}</b>.<br>"
        f"<span style='font-size:13px'>Why: Your workload needs <b>{vols['working_set_ram_gb']:,.1f} GB RAM</b> and <b>{vols['effective_storage_gb']:,.1f} GB SSD</b>, "
        f"while each server safely provides <b>{usable_ram:,.1f} GB RAM</b> and <b>{usable_ssd:,.0f} GB SSD</b> (at {int(ram_cap*100)}% limit). "
        f"Limiting factor: <b>{chosen_row['bottleneck']}</b>.</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    k1, k2, k3 = st.columns(3)
    k1.metric("Servers Needed", f"{rec_servers} servers")
    k2.metric("RAM Needed vs. Server Limit", f"{vols['working_set_ram_gb']:,.1f} GB / {usable_ram:,.1f} GB")
    k3.metric("Estimated Monthly Cost", f"${chosen_row['est_monthly_usd']:,.2f} / mo")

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