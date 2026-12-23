# Benchmark results (synthetic data, single machine)

## 1. Dijkstra (binary heap) vs Floyd-Warshall
All-pairs distances; both methods must agree on every pair.

| Graph | Edges | V x Dijkstra | Floyd-Warshall | FW slower by | Mismatches |
|---|---|---|---|---|---|
| Clinic network (15 nodes) | 48 | 0.1 ms | 0.3 ms | 2.7x | 0 |
| Random graph (60 nodes) | 177 | 1.8 ms | 15.8 ms | 8.9x | 0 |
| Random graph (120 nodes) | 357 | 7.6 ms | 122.0 ms | 15.9x | 0 |
| Random graph (200 nodes) | 596 | 21.7 ms | 583.5 ms | 26.9x | 0 |

## 2. Van loading: 0/1 knapsack vs greedy baselines (seeded city)
Clinical value = units x drug criticality. One trip per source clinic unless noted.

| Trips | Cold-box | Knapsack (units / value) | Knapsack + deferral guard | EDF first-fit | Value density | EDF vs knapsack | Density vs knapsack |
|---|---|---|---|---|---|---|---|
| 1 | 20 | 61 / 499 | 57 / 431 | 55 / 420 | 58 / 480 | 84% | 96% |
| 1 | 30 | 95 / 759 | 86 / 662 | 85 / 644 | 93 / 748 | 85% | 99% |
| 1 | 40 | 121 / 963 | 115 / 910 | 108 / 796 | 120 / 954 | 83% | 99% |
| 1 | 60 | 175 / 1334 | 168 / 1273 | 145 / 1046 | 158 / 1199 | 78% | 90% |
| 1 | 80 | 207 / 1538 | 207 / 1538 | 207 / 1538 | 207 / 1538 | 100% | 100% |
| 2 | 20 | 113 / 910 | 110 / 850 | 99 / 718 | 102 / 811 | 79% | 89% |
| 2 | 30 | 173 / 1320 | 172 / 1312 | 147 / 1068 | 158 / 1199 | 81% | 91% |
| 2 | 40 | 202 / 1503 | 202 / 1503 | 196 / 1450 | 190 / 1419 | 96% | 94% |
| 2 | 60 | 221 / 1608 | 221 / 1608 | 221 / 1608 | 221 / 1608 | 100% | 100% |
| 2 | 80 | 226 / 1633 | 226 / 1633 | 226 / 1633 | 226 / 1633 | 100% | 100% |

### 200 random worlds (single trip, cold-box 25)

| Baseline | Mean value vs knapsack | Worst case | Worlds where knapsack is strictly better |
|---|---|---|---|
| edf | 94.4% | 31% | 61 of 200 |
| density | 94.2% | 53% | 105 of 200 |

## 3. Custom chained hash table
| Keys | put (avg) | get (avg) | Load factor | Longest chain | Resizes |
|---|---|---|---|---|---|
| 1,000 | 3.26 us | 1.24 us | 0.488 | 6 | 8 |
| 10,000 | 4.75 us | 1.36 us | 0.61 | 4 | 11 |
| 100,000 | 8.95 us | 2.42 us | 0.381 | 4 | 15 |

## 4. Waste over 14 simulated days (same stock, same consumption)
| Run | Cold-box | Units wasted | Units rescued | Waste reduction |
|---|---|---|---|---|
| No rescue | - | 377 | 0 | - |
| Rescue (knapsack) | 60 | 81 | 296 | 79% |
| Rescue (knapsack_edf) | 60 | 81 | 296 | 79% |
| Rescue (edf) | 60 | 81 | 296 | 79% |
| Rescue (density) | 60 | 81 | 296 | 79% |
| Rescue (knapsack) | 30 | 91 | 286 | 76% |
| Rescue (knapsack_edf) | 30 | 91 | 286 | 76% |
| Rescue (edf) | 30 | 81 | 296 | 79% |
| Rescue (density) | 30 | 91 | 286 | 76% |
| Rescue (knapsack) | 20 | 99 | 278 | 74% |
| Rescue (knapsack_edf) | 20 | 92 | 285 | 76% |
| Rescue (edf) | 20 | 81 | 296 | 79% |
| Rescue (density) | 20 | 99 | 278 | 74% |

