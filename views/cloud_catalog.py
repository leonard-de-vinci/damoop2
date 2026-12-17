"""Cloud Catalog page — VM prices per provider, refreshed from the providers' public APIs,
and the cost of a cluster with horizontal (many small VMs) or vertical (few large VMs) scaling.

[Cloud axis, PI² T1] Data and logic live in `cloud_costs/` (pure Python):
  catalogue_vm.csv   — the VM list (2 sizes per provider), source of truth
  refresh.py         — updates prices from the Azure / AWS / Scaleway / OVHcloud APIs
  cluster_cost.py    — horizontal vs vertical cost for a given need
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from cloud_costs import cluster_cost, refresh, vm_catalog
from lib.constants import LAYOUT_BASE, LEGEND_BASE, PLOTLY_COLORS

STATUS_ICONS = {
    "updated": "🟢 updated",
    "unchanged": "⚪ unchanged",
    "manual": "🟡 manual entry",
    "skipped": "⚪ skipped",
    "failed": "🔴 failed",
    "missing": "🔴 not found",
}
MODE_LABELS = {"api": "API (auto-refresh)", "page": "manual (pricing page)"}


def _heading(text: str) -> None:
    st.markdown(f'<div class="section-heading">{text}</div>', unsafe_allow_html=True)


def _catalog_table(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df["price_eur_month"] = (df["price_eur_h"] * vm_catalog.HOURS_PER_MONTH).round(2)
    df["mode"] = df["mode"].map(MODE_LABELS).fillna(df["mode"])
    return df[["provider_name", "region", "size", "name", "vcpu", "ram_gb", "local_disk_gb",
               "block_ssd_eur_gb_month", "price_h", "currency", "price_eur_h", "price_eur_month",
               "as_of", "mode", "note"]].rename(columns={
        "provider_name": "Provider", "region": "Region", "size": "Size", "name": "VM",
        "vcpu": "vCPU", "ram_gb": "RAM (GB)", "local_disk_gb": "Included disk (GB)",
        "block_ssd_eur_gb_month": "SSD €/GB/month", "price_h": "Published price /h",
        "currency": "Currency", "price_eur_h": "€/h", "price_eur_month": "€/month (730 h)",
        "as_of": "Price date", "mode": "Source type", "note": "Note"})


def _report_table(report: dict) -> pd.DataFrame:
    df = pd.DataFrame(report["changes"])
    df["status"] = df["status"].map(STATUS_ICONS)
    return df[["provider", "size", "name", "old_price_eur_h", "new_price_eur_h", "delta_pct",
               "status", "detail"]].rename(columns={
        "provider": "Provider", "size": "Size", "name": "VM", "old_price_eur_h": "Before (€/h)",
        "new_price_eur_h": "After (€/h)", "delta_pct": "Change (%)", "status": "Status",
        "detail": "Detail"})


def _render_catalog() -> None:
    rows = vm_catalog.load()
    last = refresh.load_last_report()

    _heading("VM Catalog")
    c1, c2, c3 = st.columns(3)
    c1.metric("VMs", f"{len(rows)} ({len({r['provider'] for r in rows})} providers)")
    c2.metric("Latest price date", max(r["as_of"] for r in rows))
    usd = [r for r in rows if r["currency"] == "USD"]
    c3.metric("1 USD =", f"{usd[0]['eur_per_usd']:.4f} €" if usd else "—",
              help="ECB reference rate, used to convert AWS and Google Cloud prices")
    st.dataframe(_catalog_table(rows), width="stretch", hide_index=True)
    st.caption("Prices excl. VAT, on demand, Linux, French regions. `small` = 2 vCPU / 4 GB "
               "(horizontal scaling), `large` = 4 vCPU / 16 GB (vertical scaling). "
               "Google Cloud is entered by hand: its pricing API requires an API key.")
    with open(vm_catalog.CSV_PATH, "rb") as fh:
        st.download_button("Download catalogue_vm.csv", fh.read(), file_name="catalogue_vm.csv",
                           mime="text/csv")

    _heading("Refresh prices from the provider APIs")
    st.write("Calls the public pricing APIs (no account, no key): Azure Retail Prices, "
             "AWS Price List, Scaleway catalog, OVHcloud catalog, plus the ECB exchange rate. "
             "If an API fails, the previous price is kept and the failure is shown.")
    with_aws = st.checkbox("Include AWS (streams a ~160 MB price file)", value=True)
    if st.button("Refresh prices", type="primary"):
        with st.spinner("Calling the provider APIs…"):
            try:
                report = refresh.run(skip=() if with_aws else ("aws",))
            except Exception as exc:  # noqa: BLE001
                st.error(f"Refresh aborted, nothing was written: {exc}")
            else:
                st.session_state["cloud_refresh_report"] = report
                st.rerun()
    report = st.session_state.get("cloud_refresh_report") or last
    if report:
        s = report["summary"]
        msg = (f"Last refresh: {report['date']} — {s['updated']} updated, {s['unchanged']} unchanged, "
               f"{s['manual']} manual, {s['skipped']} skipped, {s['failed'] + s['missing']} failed. "
               f"Exchange rate: 1 USD = {report['fx']['eur_per_usd']} € (ECB {report['fx']['date']}).")
        (st.warning if s["failed"] + s["missing"] else st.success)(msg)
        with st.expander("Refresh report", expanded="cloud_refresh_report" in st.session_state):
            st.dataframe(_report_table(report), width="stretch", hide_index=True)
    else:
        st.info("Prices have not been refreshed yet from this page.")


def _render_cluster_cost() -> None:
    rows = vm_catalog.load()
    _heading("Cluster cost: horizontal or vertical scaling")
    st.info("**Provisional values.** Default need = reference example (5 GB to cache, 15 GB "
            "on disk, 3 servers). Working assumption, to be confirmed: replicas count on disk, the cache "
            "holds the hot data + indexes only once. To be replaced by the memory filter "
            "(Mohamed Ali) and the MongoDB / Cassandra parameters (Geani).")

    c1, c2, c3 = st.columns(3)
    cache_go = c1.number_input("Hot data + indexes to cache (GB)", 0.0, 10_000.0, 5.0, 0.5)
    disque_go = c2.number_input("Data × replicas on disk (GB)", 0.0, 100_000.0, 15.0, 1.0)
    noeuds_min = c3.number_input("Minimum nodes (replicas)", 1, 100, 3, 1)
    c4, c5, c6 = st.columns(3)
    rule_label = c4.selectbox("Memory usable by the database",
                              ["MongoDB (WiredTiger: 50% × (RAM − 1 GB))", "Fixed share of RAM"])
    regle = "mongodb" if rule_label.startswith("MongoDB") else "fraction"
    fraction = c5.slider("Share of RAM", 0.1, 1.0, 0.5, 0.05, disabled=regle == "mongodb")
    remplissage = c6.slider("Target fill rate", 0.5, 1.0, 0.7, 0.05,
                            help="Share of the usable cache we allow ourselves to fill")

    besoin = cluster_cost.Besoin(cache_go=cache_go, disque_go=disque_go, noeuds_min=int(noeuds_min))
    opts = cluster_cost.comparer(rows, besoin, regle=regle, fraction=fraction, remplissage=remplissage)
    df = pd.DataFrame(opts)
    best = cluster_cost.meilleure_par_provider(opts)
    df["cheapest"] = [("✔" if best[p] == s else "") for p, s in zip(df["provider"], df["strategie"])]

    providers = list(dict.fromkeys(df["provider_name"]))
    fig = go.Figure()
    for i, (strategie, label) in enumerate([("horizontal", "Horizontal (many small VMs)"),
                                            ("vertical", "Vertical (few large VMs)")]):
        part = df[df["strategie"] == strategie].set_index("provider_name").reindex(providers)
        fig.add_bar(name=label, x=providers, y=part["cout_total_eur_mois"],
                    marker_color=PLOTLY_COLORS[i + 1],
                    text=[f"{n} × {vm}<br>{c:.0f} €" for n, vm, c in
                          zip(part["noeuds"], part["vm"], part["cout_total_eur_mois"])],
                    textposition="outside")
    fig.update_layout(**LAYOUT_BASE, barmode="group", height=420, legend=LEGEND_BASE,
                      yaxis_title="€ per month (730 h)", title="Monthly cluster cost per provider")
    st.plotly_chart(fig, width="stretch")

    table = df[["provider_name", "strategie", "vm", "noeuds", "limite_par", "cache_total_go",
                "marge_cache_go", "vcpu_total", "ram_totale_go", "ssd_en_plus_go",
                "cout_vm_eur_mois", "cout_disque_eur_mois", "cout_total_eur_mois", "cheapest",
                "prix_date"]].rename(columns={
        "provider_name": "Provider", "strategie": "Scaling", "vm": "VM", "noeuds": "Nodes",
        "limite_par": "Limited by", "cache_total_go": "Usable cache (GB)",
        "marge_cache_go": "Cache margin (GB)", "vcpu_total": "Total vCPU",
        "ram_totale_go": "Total RAM (GB)", "ssd_en_plus_go": "Extra SSD (GB)",
        "cout_vm_eur_mois": "VMs €/month", "cout_disque_eur_mois": "Disk €/month",
        "cout_total_eur_mois": "Total €/month", "cheapest": "Cheapest", "prix_date": "Price date"})
    st.dataframe(table, width="stretch", hide_index=True)
    st.download_button("Download the comparison (CSV)", df.to_csv(index=False).encode("utf-8"),
                       file_name="couts_horizontal_vertical.csv", mime="text/csv")
    st.caption("Nodes = max(minimum nodes, ⌈cache / usable cache per node⌉). The included disk is "
               "used first, the rest is billed at the provider's network SSD price. Network "
               "traffic and CO₂ are not included here.")


def render() -> None:
    _render_catalog()
    _render_cluster_cost()
