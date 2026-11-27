import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd
from lib.cluster_sizing import (
    fit_server_scaling_model,
    predict_costs_for_servers,
    find_optimal_cluster_size, DEFAULT_CANDIDATE_SERVERS,
    recommend_model_and_cluster,
)

df = pd.read_csv('Output/costs_TPC_C.csv')

print('=' * 72)
print('  WP1 CLUSTER SIZING SUMMARY REPORT')
print('=' * 72)
print(f'Analyzed {len(df):,} runs across {df["xml_file"].nunique()} DB schemas and {df["data_volume"].nunique()} data sizes.\n')

print('1. BEST SERVER COUNT BY DATA SIZE (Standard Schema: TPC_C.xml)')
print('-' * 72)
print(f'{"Data Size (Warehouses)":<24} | {"Fastest (Knee)":<16} | {"Best Overall (N*)":<18} | {"Accuracy"}')
print('-' * 72)
base = df[df['xml_file'] == 'TPC_C.xml']
for vol, grp in sorted(base.groupby('data_volume')):
    model = fit_server_scaling_model(grp)
    pred_orig = predict_costs_for_servers(model, sorted(grp['servers'].unique()))
    mape_t = np.mean(np.abs((grp.sort_values('servers')['total_time_cost'].values - pred_orig['total_time_cost'].values) / grp.sort_values('servers')['total_time_cost'].values)) * 100
    pred_grid = predict_costs_for_servers(model, DEFAULT_CANDIDATE_SERVERS)
    opt = find_optimal_cluster_size(pred_grid)
    print(f'{int(vol):>15,} wh       | {opt["knee_servers"]:>7} servers  | {opt["optimal_servers"]:>8} servers   | {100 - mape_t:>6.2f}%')

print('\n2. TOP 5 RECOMMENDED SETUPS (Medium Database = 100,000 Warehouses)')
print('-' * 72)
recs = recommend_model_and_cluster(df[df['data_volume'] == 100000], top_k=5)
print(f'{"Rank":<5} | {"Servers":<8} | {"Speed (s)":<10} | {"CO2 (kg)":<10} | {"Database Schema"}')
print('-' * 72)
for idx, row in recs.iterrows():
    print(f'#{idx + 1:<4} | {int(row["servers"]):>7} | {row["total_time_cost"]:>10.1f} | {row["total_environmental_cost"]:>10.1f} | {row["xml_file"]}')
print('=' * 72)
