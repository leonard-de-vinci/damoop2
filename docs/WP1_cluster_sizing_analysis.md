# WP1: Cluster Sizing - Simulator Analysis & Optimization Engine

## 1. System Architecture & WP1 Integration

![WP1 System Architecture](wp1_architecture.png)

## 2. How the Current Simulator Uses Server Count (`nbrServers`)
* **Input Configuration (`Input/config.txt` & `conf/config.txt`):** `CostCalculation.jar` reads `nbrServers` as a static list of 7 cluster sizes: `[10, 50, 100, 500, 1000, 5000, 10000]`.
* **Hardcoded Hardware Profile:** Server costs in `CostCalculation.jar` are fixed to a single homogeneous machine (**Azure B1s France**):
  * `cssdF = 4.3512` EUR/day per server (financial cost)
  * `csrvE = 0.87671` kg CO2e/day per server (environmental cost)
  * `ccomF = 0.019` EUR/GB and `ccomE = 0.011` kg CO2e/GB (network transfer costs)

## 3. Quantitative Impact of Server Count (`Output/costs_TPC_C.csv`)

![WP1 Cost and Latency Scaling Curves](wp1_scaling_curves.png)

1. **Response Time U-Curve (`total_time_cost`):**
   * **Small volume (`1,000` warehouses):** Latency drops from 10 to **50 servers** (`1.719 s` to `1.672 s`), then climbs sharply to `24.718 s` at 10,000 servers as scatter-gather coordination overhead outweighs parallel execution speedup.
   * **Large volume (`100,000,000` warehouses):** Latency drops by **23.3%** from 10 servers (`252.78M s`) to **5,000 servers** (`193.83M s`) before ticking back up at 10,000 servers (`194.21M s`).
2. **Linear Environmental & Financial Scaling:** Financial cost (`total_financial_cost`) and environmental cost (`total_environmental_cost`, `+0.87671 kg CO2e` per server) grow strictly linearly with server count $N$.

### Analytical Fit Verification Across All 6 Data Volumes

| Data Volume (Warehouses) | Latency Knee $N$ | Optimal $N^*$ ($C_{\text{score}}$) | Time MAPE | Env MAPE | Fin MAPE |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **1,000** | 50 | 10 | 0.01% | 0.0000% | 0.0000% |
| **10,000** | 50 | 10 | 0.00% | 0.0000% | 0.0000% |
| **100,000** | 100 | 50 | 0.00% | 0.0000% | 0.0000% |
| **1,000,000** | 500 | 100 | 0.00% | 0.0000% | 0.0000% |
| **10,000,000** | 1,000 | 500 | 0.00% | 0.0000% | 0.0000% |
| **100,000,000** | 5,000 | 500 | 0.00% | 0.0000% | 0.0000% |

## 4. Milestone 1 Deliverables
* `lib/cluster_sizing.py`: Analytical server scaling model ($T(N) = t_{\text{serial}} + t_{\text{parallel}}/N + t_{\text{coord}}N$), WP2 `providers.db` hardware tier loader, latency knee-point detector, and constrained joint `(Data Model, Cluster Size N*)` optimizer.
* `scripts/wp1_cluster_analysis.py`: CLI benchmark verifying analytical fit accuracy and outputting top `(Model, N*)` recommendations.
* `views/scenario_analysis.py`: Empty-run guard preventing `KeyError` crashes when `Live` has 0 cost files.
