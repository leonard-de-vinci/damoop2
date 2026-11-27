"""WP1: Cluster Sizing analytical scaling, knee-point detection, and joint (Model, N) optimization."""
from __future__ import annotations
import sqlite3
from pathlib import Path
from typing import Any
import numpy as np
import pandas as pd
from lib.equations import eq14_prepare_scored_frame

DEFAULT_CONSTANTS = {"cssdF": 4.3512, "csrvE": 0.87671, "ccomF": 0.019, "ccomE": 0.011}
DEFAULT_CANDIDATE_SERVERS = [1, 2, 4, 8, 10, 16, 25, 32, 50, 64, 100, 128, 250, 500, 1000, 2500, 5000, 10000]

def load_provider_tiers(db_path: Path | str = "providers_db/providers.db") -> list[dict[str, Any]]:
    tiers = [{"label": "DaMoOp Baseline (Azure B1s Paris)", "provider": "Azure", "city": "Paris", "instance": "B1s", "vcpu": 1, "ram_gb": 1.0, "cssdF": DEFAULT_CONSTANTS["cssdF"], "csrvE": DEFAULT_CONSTANTS["csrvE"], "ccomF": DEFAULT_CONSTANTS["ccomF"], "ccomE": DEFAULT_CONSTANTS["ccomE"], "speedup_factor": 1.0}]
    p = Path(db_path)
    if not p.exists():
        return tiers
    try:
        from providers_db.damoop_constants import get_constants
        conn = sqlite3.connect(str(p))
        rows = conn.execute("SELECT DISTINCT providers.name, regions.city, instance_types.name, instance_types.vcpu, instance_types.ram_gb FROM prices JOIN regions ON prices.region_id = regions.region_id JOIN instance_types ON prices.instance_id = instance_types.instance_id JOIN providers ON regions.provider_id = providers.provider_id ORDER BY providers.name, regions.city, instance_types.vcpu").fetchall()
        for prov, city, inst, vcpu, ram in rows:
            consts = get_constants(conn, prov, city, inst)
            if consts is None:
                continue
            label = f"{prov} {inst} ({city}) - {vcpu} vCPU / {ram:g} GB"
            if any(t["label"] == label for t in tiers):
                continue
            tiers.append({"label": label, "provider": prov, "city": city, "instance": inst, "vcpu": int(vcpu), "ram_gb": float(ram), "cssdF": float(consts["cssdF"]), "csrvE": float(consts["csrvE"]), "ccomF": float(consts["ccomF"]), "ccomE": float(consts["ccomE"]), "speedup_factor": max(1.0, float(vcpu))})
        conn.close()
    except Exception:
        pass
    return tiers

def fit_server_scaling_model(sub_df: pd.DataFrame) -> dict[str, float]:
    s_df = sub_df.sort_values("servers")
    N = s_df["servers"].to_numpy(dtype=float)
    T = s_df["total_time_cost"].to_numpy(dtype=float)
    E = s_df["total_environmental_cost"].to_numpy(dtype=float)
    F = s_df["total_financial_cost"].to_numpy(dtype=float)
    if len(N) >= 2:
        env_slope, env_base = np.polyfit(N, E, 1)
        fin_slope, fin_base = np.polyfit(N, F, 1)
        X = np.column_stack([np.ones_like(N), 1.0 / np.maximum(N, 1.0), N])
        coef, *_ = np.linalg.lstsq(X, T, rcond=None)
        t_serial, t_parallel, t_coord = float(coef[0]), float(coef[1]), float(coef[2])
    else:
        n0 = float(N[0])
        env_slope = DEFAULT_CONSTANTS["csrvE"]
        env_base = max(0.0, float(E[0]) - env_slope * n0)
        fin_slope = DEFAULT_CONSTANTS["cssdF"]
        fin_base = max(0.0, float(F[0]) - fin_slope * n0)
        t_serial, t_parallel, t_coord = float(T[0]), 0.0, 0.0
    return {"t_serial": max(0.0, t_serial), "t_parallel": max(0.0, t_parallel), "t_coord": max(0.0, t_coord), "env_base": max(0.0, float(env_base)), "env_slope": max(0.0, float(env_slope)), "fin_base": max(0.0, float(fin_base)), "fin_slope": max(0.0, float(fin_slope))}

def predict_costs_for_servers(params: dict[str, float], server_counts: list[int] | np.ndarray, tier: dict[str, Any] | None = None) -> pd.DataFrame:
    tier = tier or {}
    fin_ratio = float(tier.get("cssdF", DEFAULT_CONSTANTS["cssdF"])) / DEFAULT_CONSTANTS["cssdF"]
    env_ratio = float(tier.get("csrvE", DEFAULT_CONSTANTS["csrvE"])) / DEFAULT_CONSTANTS["csrvE"]
    ccom_f_ratio = float(tier.get("ccomF", DEFAULT_CONSTANTS["ccomF"])) / DEFAULT_CONSTANTS["ccomF"]
    ccom_e_ratio = float(tier.get("ccomE", DEFAULT_CONSTANTS["ccomE"])) / DEFAULT_CONSTANTS["ccomE"]
    speedup = max(1.0, float(tier.get("speedup_factor", 1.0)))
    N = np.asarray(server_counts, dtype=float)
    return pd.DataFrame({"servers": N.astype(int), "total_time_cost": params["t_serial"] + (params["t_parallel"] / speedup) / np.maximum(N, 1.0) + params["t_coord"] * N, "total_environmental_cost": params["env_base"] * ccom_e_ratio + (params["env_slope"] * env_ratio) * N, "total_financial_cost": params["fin_base"] * ccom_f_ratio + (params["fin_slope"] * fin_ratio) * N})

def find_optimal_cluster_size(curve_df: pd.DataFrame, weights: tuple[float, float, float] = (0.4, 0.3, 0.3), max_time: float | None = None, max_env: float | None = None, max_fin: float | None = None) -> dict[str, Any]:
    df = curve_df.sort_values("servers").reset_index(drop=True).copy()
    if df.empty:
        return {}
    knee_n = int(df.loc[df["total_time_cost"].idxmin()]["servers"])
    feasible = df.copy()
    if max_time is not None and max_time > 0:
        feasible = feasible[feasible["total_time_cost"] <= max_time]
    if max_env is not None and max_env > 0:
        feasible = feasible[feasible["total_environmental_cost"] <= max_env]
    if max_fin is not None and max_fin > 0:
        feasible = feasible[feasible["total_financial_cost"] <= max_fin]
    constraints_met = not feasible.empty
    target = feasible if constraints_met else df
    scored = eq14_prepare_scored_frame(target, weights=weights, score_col="C_score")
    best = scored.loc[scored["C_score"].idxmin()]
    return {"optimal_servers": int(best["servers"]), "knee_servers": knee_n, "constraints_met": constraints_met, "time_cost": float(best["total_time_cost"]), "env_cost": float(best["total_environmental_cost"]), "fin_cost": float(best["total_financial_cost"]), "c_score": float(best["C_score"]), "scored_curve": eq14_prepare_scored_frame(df, weights=weights, score_col="C_score")}

def recommend_model_and_cluster(df_volume: pd.DataFrame, candidate_servers: list[int] | None = None, tier: dict[str, Any] | None = None, weights: tuple[float, float, float] = (0.4, 0.3, 0.3), max_time: float | None = None, max_env: float | None = None, max_fin: float | None = None, top_k: int = 10) -> pd.DataFrame:
    if df_volume.empty:
        return pd.DataFrame()
    grid = sorted(set(candidate_servers or DEFAULT_CANDIDATE_SERVERS))
    all_rows = []
    for model_id, grp in df_volume.groupby("xml_file"):
        pred = predict_costs_for_servers(fit_server_scaling_model(grp), grid, tier=tier)
        pred["xml_file"] = model_id
        all_rows.append(pred)
    combined = pd.concat(all_rows, ignore_index=True)
    if max_time is not None and max_time > 0:
        combined = combined[combined["total_time_cost"] <= max_time]
    if max_env is not None and max_env > 0:
        combined = combined[combined["total_environmental_cost"] <= max_env]
    if max_fin is not None and max_fin > 0:
        combined = combined[combined["total_financial_cost"] <= max_fin]
    if combined.empty:
        return pd.DataFrame()
    scored = eq14_prepare_scored_frame(combined, weights=weights, score_col="C_score")
    return scored.sort_values("C_score").head(top_k).reset_index(drop=True)
