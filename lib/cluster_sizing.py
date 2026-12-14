"""WP1: Pre-Simulation Cluster Dimensioning based on MongoDB Atlas Sizing & WP2 Catalog."""
from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from lib.constants import CONF_DIR, FILE_CONFIG, FILE_INDEX, FILE_KEYS


@dataclass(frozen=True)
class WorkloadSpec:
    warehouse_count: int
    collection_docs: dict[str, int]
    collection_doc_bytes: dict[str, int]
    collection_index_bytes: dict[str, int]
    raw_data_gb: float
    raw_index_gb: float


@dataclass(frozen=True)
class MongoSizingParams:
    bson_overhead_ratio: float = 0.20          # +20% BSON field/type metadata overhead
    compression_ratio: float = 0.50            # WiredTiger Snappy ~50% on-disk size
    growth_factor: float = 1.25                # +25% projected data growth headroom
    working_set_fraction: float = 1.00         # 1.00 = full warm start (all active docs + indexes in RAM)
    ram_utilization_cap: float = 0.60          # Max 60% of VM RAM used for WiredTiger cache
    storage_utilization_cap: float = 0.60      # Max 60% of VM SSD used after compression
    replication_factor: int = 3                # MongoDB default 3-member replica set
    ha_multiplier: int = 2                     # Supervisor baseline x2 HA/failover multiplier


def load_wp2_instances(db_path: Path | str = "providers_db/providers.db") -> list[dict[str, Any]]:
    """Read-only query of WP2 cloud provider VM catalog (never modifies providers.db)."""
    p = Path(db_path)
    if not p.exists():
        return [
            {
                "label": "Fallback Baseline (1 vCPU / 4 GB RAM)",
                "provider": "Baseline",
                "city": "Paris",
                "region_code": "local",
                "instance": "baseline.small",
                "vcpu": 1,
                "ram_gb": 4.0,
                "usd_per_hour": 0.05,
            }
        ]

    conn = sqlite3.connect(f"file:{p.resolve()}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT providers.name, regions.city, regions.code, instance_types.name,
                   instance_types.vcpu, instance_types.ram_gb, instance_types.storage_gb,
                   instance_types.storage_type, latest_prices.price_per_hour, latest_prices.currency
            FROM latest_prices
            JOIN regions ON latest_prices.region_id = regions.region_id
            JOIN instance_types ON latest_prices.instance_id = instance_types.instance_id
            JOIN providers ON regions.provider_id = providers.provider_id
            ORDER BY providers.name, regions.city, instance_types.ram_gb, instance_types.vcpu
            """
        ).fetchall()
    finally:
        conn.close()

    instances: list[dict[str, Any]] = []
    for prov, city, code, inst, vcpu, ram_gb, storage_gb, storage_type, price, currency in rows:
        p_val = float(price)
        eur_hr = (p_val * 0.92) if str(currency).upper() == "USD" else p_val
        stype = str(storage_type or "")
        wp2_ssd_gb = float(storage_gb) if (storage_gb is not None and float(storage_gb) > 0) else None
        instances.append(
            {
                "label": f"{inst} ({city}) - {int(vcpu)} vCPU, {float(ram_gb):g} GB RAM (€{eur_hr:.4f}/h)",
                "provider": str(prov),
                "city": str(city),
                "region_code": str(code),
                "instance": str(inst),
                "vcpu": int(vcpu),
                "ram_gb": float(ram_gb),
                "storage_gb": wp2_ssd_gb,
                "storage_type": stype,
                "usd_per_hour": round(eur_hr, 6),
            }
        )
    return instances


def parse_workload_from_inputs(
    config_path: Path | str = FILE_CONFIG,
    keys_path: Path | str = FILE_KEYS,
    index_path: Path | str = FILE_INDEX,
) -> list[WorkloadSpec]:
    """Extract document counts, document byte sizes, and index footprints from DaMoOp Input files."""
    cfg_p = Path(config_path)
    keys_p = Path(keys_path)
    idx_p = Path(index_path)

    # 1. Parse attribute byte sizes & table ownership from keys.txt
    attr_bytes: dict[str, int] = {}
    table_doc_bytes: dict[str, int] = {}
    if keys_p.exists():
        for line in keys_p.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = [x.strip() for x in line.split(",")]
            if len(parts) < 3:
                continue
            attr_name = parts[0]
            try:
                b_size = int(parts[1])
            except ValueError:
                continue
            table_part = parts[2].split("/")[-1].strip()
            attr_bytes[attr_name] = b_size
            table_doc_bytes[table_part] = table_doc_bytes.get(table_part, 0) + b_size

    # 2. Parse indexed attributes per collection from index.txt
    table_index_bytes: dict[str, int] = {t: 0 for t in table_doc_bytes}
    if idx_p.exists():
        for line in idx_p.read_text(encoding="utf-8", errors="ignore").splitlines():
            tokens = [t.strip() for t in line.split(",")]
            if len(tokens) < 6:
                continue
            tbl = tokens[0]
            i = 1
            idx_sum = 0
            while i + 4 < len(tokens):
                attr = tokens[i]
                asc_yes = tokens[i + 1].lower() == "yes"
                desc_yes = tokens[i + 3].lower() == "yes"
                b = attr_bytes.get(attr, 8)
                # B-tree index entry: key bytes + 8-byte RecordId pointer per active index
                if asc_yes:
                    idx_sum += b + 8
                if desc_yes:
                    idx_sum += b + 8
                i += 5
            table_index_bytes[tbl] = idx_sum

    # 3. Parse warehouse scales and collection multipliers from config.txt
    wh_min, wh_max = 1000, 100_000_000
    multipliers: dict[str, int] = {"Warehouse": 1, "Customer": 30_000, "Order": 60_000}
    if cfg_p.exists():
        in_data = False
        parsed_mults: dict[str, int] = {}
        for line in cfg_p.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s == "Data":
                in_data = True
                continue
            if in_data and s:
                parts = s.split()
                tbl = parts[0]
                if tbl == "Warehouse" and len(parts) >= 3:
                    wh_min, wh_max = int(parts[1]), int(parts[2])
                    parsed_mults["Warehouse"] = 1
                elif len(parts) >= 2:
                    val = int(parts[1])
                    parsed_mults[tbl] = max(1, val // max(1, wh_min)) if val >= wh_min else val
        if parsed_mults:
            multipliers = parsed_mults

    # Generate logarithmic scale points between wh_min and wh_max
    scales: list[int] = []
    cur = max(1, wh_min)
    while cur <= wh_max:
        scales.append(cur)
        cur *= 10
    if not scales or scales[-1] != wh_max:
        scales.append(wh_max)

    specs: list[WorkloadSpec] = []
    gb_div = 1024.0 ** 3
    for wh in scales:
        docs: dict[str, int] = {}
        raw_bytes = 0
        idx_bytes = 0
        for tbl, mult in multipliers.items():
            n_docs = wh * mult
            docs[tbl] = n_docs
            raw_bytes += n_docs * table_doc_bytes.get(tbl, 64)
            idx_bytes += n_docs * table_index_bytes.get(tbl, 16)
        specs.append(
            WorkloadSpec(
                warehouse_count=wh,
                collection_docs=docs,
                collection_doc_bytes=dict(table_doc_bytes),
                collection_index_bytes=dict(table_index_bytes),
                raw_data_gb=raw_bytes / gb_div,
                raw_index_gb=idx_bytes / gb_div,
            )
        )
    return specs


def compute_mongo_volumes(spec: WorkloadSpec, params: MongoSizingParams) -> dict[str, float]:
    """Compute effective storage volume and warm-start RAM working set from raw workload specs."""
    bson_data_gb = spec.raw_data_gb * (1.0 + params.bson_overhead_ratio)
    compressed_data_gb = bson_data_gb * params.compression_ratio
    # Indexes on disk use prefix compression (~70% of raw B-tree footprint)
    disk_index_gb = spec.raw_index_gb * 0.70
    effective_storage_gb = (compressed_data_gb + disk_index_gb) * params.growth_factor

    # Warm-start working set: frequently accessed uncompressed BSON documents + full active indexes
    working_set_ram_gb = (bson_data_gb * params.working_set_fraction) + spec.raw_index_gb

    return {
        "raw_data_gb": spec.raw_data_gb,
        "raw_index_gb": spec.raw_index_gb,
        "bson_data_gb": bson_data_gb,
        "compressed_data_gb": compressed_data_gb,
        "effective_storage_gb": effective_storage_gb,
        "working_set_ram_gb": working_set_ram_gb,
    }


def evaluate_sizing_policies(
    spec: WorkloadSpec,
    instance: dict[str, Any],
    params: MongoSizingParams,
) -> pd.DataFrame:
    """Compute pre-simulation #servers across formal MongoDB Atlas & supervisor policies."""
    vols = compute_mongo_volumes(spec, params)
    vm_ram_gb = float(instance["ram_gb"])
    wp2_ssd = instance.get("storage_gb")
    has_fixed_ssd = wp2_ssd is not None and float(wp2_ssd) > 0
    hourly_usd = float(instance.get("usd_per_hour", 0.0))

    usable_ram_gb = max(0.1, vm_ram_gb * params.ram_utilization_cap)
    usable_ssd_gb = max(1.0, float(wp2_ssd) * params.storage_utilization_cap) if has_fixed_ssd else None

    vol_db = vols["effective_storage_gb"]
    ws_ram = vols["working_set_ram_gb"]

    # Policy 1: Supervisor's Exact Baseline Equation
    p1_storage_shards = math.ceil((vol_db * params.replication_factor) / usable_ssd_gb) if usable_ssd_gb else 0
    p1_ram_shards = math.ceil(vol_db / usable_ram_gb)
    p1_servers = max(1, max(p1_storage_shards, p1_ram_shards) * params.ha_multiplier)
    p1_bottleneck = "Local SSD (WP2)" if (usable_ssd_gb and p1_storage_shards >= p1_ram_shards) else "Memory (RAM)"

    # Policy 2: MongoDB Atlas Warm-Start Working-Set Policy (60% RAM + 60% Compressed Storage)
    p2_storage_shards = math.ceil((vol_db * params.replication_factor) / usable_ssd_gb) if usable_ssd_gb else 0
    p2_ram_shards = math.ceil(ws_ram / usable_ram_gb)
    p2_servers = max(1, max(p2_storage_shards, p2_ram_shards) * params.ha_multiplier)
    p2_bottleneck = "Local SSD (WP2)" if (usable_ssd_gb and p2_storage_shards >= p2_ram_shards) else "Warm-Start RAM"

    # Policy 3: MongoDB Sharded Replica-Set Topology (Shards x RF=3, no extra x2)
    p3_s_shards = math.ceil(vol_db / usable_ssd_gb) if usable_ssd_gb else 0
    p3_r_shards = math.ceil(ws_ram / usable_ram_gb)
    p3_shards = max(1, max(p3_s_shards, p3_r_shards))
    p3_servers = p3_shards * params.replication_factor
    p3_bottleneck = "Local SSD (WP2)" if (usable_ssd_gb and p3_s_shards >= p3_r_shards) else "Warm-Start RAM"

    # Policy 4: Hot-Index / Partial Working Set (Indexes + 25% Hot Docs in RAM)
    hot_ws_ram = (vols["bson_data_gb"] * 0.25) + vols["raw_index_gb"]
    p4_storage_shards = math.ceil((vol_db * params.replication_factor) / usable_ssd_gb) if usable_ssd_gb else 0
    p4_ram_shards = math.ceil(hot_ws_ram / usable_ram_gb)
    p4_servers = max(1, max(p4_storage_shards, p4_ram_shards) * params.ha_multiplier)
    p4_bottleneck = "Local SSD (WP2)" if (usable_ssd_gb and p4_storage_shards >= p4_ram_shards) else "Hot-Set RAM"

    rows = [
        {
            "policy": "P1: Supervisor Formula (vol_DB in RAM & 3x Storage) * 2",
            "servers": int(p1_servers),
            "storage_shards": int(p1_storage_shards),
            "ram_shards": int(p1_ram_shards),
            "bottleneck": p1_bottleneck,
            "est_hourly_usd": round(p1_servers * hourly_usd, 4),
            "est_monthly_usd": round(p1_servers * hourly_usd * 730.0, 2),
        },
        {
            "policy": "P2: MongoDB Atlas Warm-Start (Working Set + Indexes in 60% RAM)",
            "servers": int(p2_servers),
            "storage_shards": int(p2_storage_shards),
            "ram_shards": int(p2_ram_shards),
            "bottleneck": p2_bottleneck,
            "est_hourly_usd": round(p2_servers * hourly_usd, 4),
            "est_monthly_usd": round(p2_servers * hourly_usd * 730.0, 2),
        },
        {
            "policy": "P3: Sharded Replica-Set Topology (Shards * RF=3)",
            "servers": int(p3_servers),
            "storage_shards": int(p3_s_shards),
            "ram_shards": int(math.ceil(ws_ram / usable_ram_gb)),
            "bottleneck": p3_bottleneck,
            "est_hourly_usd": round(p3_servers * hourly_usd, 4),
            "est_monthly_usd": round(p3_servers * hourly_usd * 730.0, 2),
        },
        {
            "policy": "P4: Hot-Index Working Set (Indexes + 25% Hot Docs in RAM)",
            "servers": int(p4_servers),
            "storage_shards": int(p4_storage_shards),
            "ram_shards": int(p4_ram_shards),
            "bottleneck": p4_bottleneck,
            "est_hourly_usd": round(p4_servers * hourly_usd, 4),
            "est_monthly_usd": round(p4_servers * hourly_usd * 730.0, 2),
        },
    ]
    return pd.DataFrame(rows)


def apply_servers_to_config(
    server_counts: list[int],
    config_path: Path | str = FILE_CONFIG,
    sync_conf: bool = True,
) -> list[int]:
    """Write pre-simulation #servers into Input/config.txt (and conf/config.txt for CostCalculation.jar)."""
    clean_servers = sorted({max(1, int(s)) for s in server_counts})
    cfg_p = Path(config_path)
    lines = cfg_p.read_text(encoding="utf-8", errors="ignore").splitlines() if cfg_p.exists() else []

    out_lines: list[str] = []
    replaced = False
    for line in lines:
        if line.startswith("nbrServers"):
            out_lines.append("nbrServers\t" + "\t".join(str(s) for s in clean_servers))
            replaced = True
        else:
            out_lines.append(line)
    if not replaced:
        out_lines = ["Servers", "nbrServers\t" + "\t".join(str(s) for s in clean_servers)] + out_lines

    rendered = "\n".join(out_lines) + "\n"
    cfg_p.write_text(rendered, encoding="utf-8")
    if sync_conf:
        CONF_DIR.mkdir(exist_ok=True)
        (CONF_DIR / "config.txt").write_text(rendered, encoding="utf-8")
    return clean_servers