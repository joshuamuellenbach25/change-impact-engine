# Measured results

Measured on 2026-12-22, run 7b503d15. Written by `scripts/publish_results.py` from a verified bundle, so do not edit it by hand.

39,060 of 39,060 planned trials, 0 wrong answers, 1,746 workloads also checked by the independent solver.
Each workload was timed three times for each strategy. The repeat with the middle time stands for it. 0 blocks failed and the study was resumed 0 times.
One processor core of a shared server, synthetic graphs. A ratio below 1 is faster. Brackets hold 95 percent intervals over whole graphs.

![ablations](charts/ablations.svg)

![crossover](charts/crossover.svg)

![meaning](charts/meaning.svg)

![planners](charts/planners.svg)

## Planned impact shares, all sizes

| Strategy | Workloads | Median, ms | p95, ms | Ended in a full rebuild | Time against A | Time against B | Time against the better one | Median regret, ms | Wrong answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A  Full recomputation | 910 | 112.7079 | 3150.2894 | 100.0% | 1.000 (1.000 to 1.000) | 8.165 (7.133 to 9.227) | 8.196 (7.179 to 9.431) | 68.3343 | 0 |
| B  Always incremental | 910 | 15.7061 | 1718.3665 | 0.0% | 0.122 (0.108 to 0.139) | 1.000 (1.000 to 1.000) | 1.004 (1.003 to 1.005) | 0.0 | 0 |
| C  Fixed threshold | 910 | 16.3975 | 1710.8393 | 3.1% | 0.128 (0.111 to 0.148) | 1.042 (1.021 to 1.066) | 1.046 (1.025 to 1.070) | 0.0236 | 0 |
| D  Bounded exploration | 910 | 16.208 | 1835.3432 | 9.7% | 0.133 (0.116 to 0.151) | 1.087 (1.054 to 1.127) | 1.091 (1.060 to 1.136) | 0.0273 | 0 |
| E  Adaptive switching | 910 | 16.4242 | 2018.6836 | 15.2% | 0.139 (0.122 to 0.156) | 1.131 (1.086 to 1.179) | 1.135 (1.091 to 1.181) | 0.0348 | 0 |
| F  Learned cost prediction | 910 | 16.2409 | 1686.8716 | 5.4% | 0.134 (0.117 to 0.153) | 1.090 (1.079 to 1.101) | 1.094 (1.083 to 1.108) | 0.1482 | 0 |

## Streams of mixed edits

| Strategy | Workloads | Median, ms | p95, ms | Ended in a full rebuild | Time against A | Time against B | Time against the better one | Median regret, ms | Wrong answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A  Full recomputation | 1260 | 77.6166 | 2043.8733 | 100.0% | 1.000 (1.000 to 1.000) | 163.575 (113.920 to 232.192) | 163.575 (111.608 to 239.035) | 75.5004 | 0 |
| B  Always incremental | 1260 | 0.2889 | 59.0232 | 0.0% | 0.006 (0.004 to 0.009) | 1.000 (1.000 to 1.000) | 1.000 (1.000 to 1.000) | 0.0 | 0 |
| C  Fixed threshold | 1260 | 0.3053 | 58.3859 | 0.7% | 0.006 (0.004 to 0.009) | 1.054 (1.042 to 1.068) | 1.054 (1.042 to 1.068) | 0.0127 | 0 |
| D  Bounded exploration | 1260 | 0.2997 | 59.2308 | 0.0% | 0.006 (0.004 to 0.009) | 1.034 (1.031 to 1.038) | 1.034 (1.031 to 1.038) | 0.0113 | 0 |
| E  Adaptive switching | 1260 | 0.305 | 58.7638 | 0.0% | 0.006 (0.004 to 0.009) | 1.039 (1.035 to 1.043) | 1.039 (1.035 to 1.043) | 0.0136 | 0 |
| F  Learned cost prediction | 1260 | 0.4255 | 59.0654 | 0.0% | 0.009 (0.006 to 0.012) | 1.402 (1.384 to 1.422) | 1.402 (1.383 to 1.423) | 0.1362 | 0 |

## Planned impact shares, 1,000 records

| Strategy | Workloads | Median, ms | p95, ms | Ended in a full rebuild | Time against A | Time against B | Time against the better one | Median regret, ms | Wrong answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A  Full recomputation | 280 | 9.0741 | 19.3189 | 100.0% | 1.000 (1.000 to 1.000) | 3.284 (3.134 to 3.466) | 3.321 (3.180 to 3.482) | 4.0413 | 0 |
| B  Always incremental | 280 | 3.41 | 19.9337 | 0.0% | 0.304 (0.290 to 0.320) | 1.000 (1.000 to 1.000) | 1.011 (1.009 to 1.014) | 0.0 | 0 |
| C  Fixed threshold | 280 | 4.0192 | 20.3864 | 10.0% | 0.340 (0.318 to 0.364) | 1.116 (1.053 to 1.196) | 1.129 (1.063 to 1.204) | 0.0295 | 0 |
| D  Bounded exploration | 280 | 3.395 | 20.3074 | 0.4% | 0.309 (0.295 to 0.325) | 1.016 (1.009 to 1.025) | 1.027 (1.021 to 1.036) | 0.0165 | 0 |
| E  Adaptive switching | 280 | 3.4071 | 20.4199 | 0.0% | 0.310 (0.294 to 0.325) | 1.017 (1.013 to 1.021) | 1.028 (1.024 to 1.033) | 0.0221 | 0 |
| F  Learned cost prediction | 280 | 3.5803 | 20.3207 | 9.6% | 0.345 (0.326 to 0.364) | 1.133 (1.120 to 1.148) | 1.146 (1.132 to 1.162) | 0.1359 | 0 |

## Planned impact shares, 10,000 records

| Strategy | Workloads | Median, ms | p95, ms | Ended in a full rebuild | Time against A | Time against B | Time against the better one | Median regret, ms | Wrong answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A  Full recomputation | 315 | 104.5751 | 278.931 | 100.0% | 1.000 (1.000 to 1.000) | 8.856 (8.323 to 9.565) | 8.864 (8.360 to 9.501) | 66.3567 | 0 |
| B  Always incremental | 315 | 18.7473 | 210.954 | 0.0% | 0.113 (0.105 to 0.121) | 1.000 (1.000 to 1.000) | 1.001 (1.000 to 1.002) | 0.0 | 0 |
| C  Fixed threshold | 315 | 18.1166 | 216.5614 | 0.0% | 0.114 (0.107 to 0.122) | 1.013 (1.007 to 1.020) | 1.014 (1.008 to 1.021) | 0.0175 | 0 |
| D  Bounded exploration | 315 | 21.2029 | 221.7222 | 17.1% | 0.125 (0.113 to 0.139) | 1.109 (1.060 to 1.163) | 1.110 (1.061 to 1.163) | 0.0227 | 0 |
| E  Adaptive switching | 315 | 21.6144 | 224.9214 | 19.7% | 0.126 (0.114 to 0.140) | 1.120 (1.070 to 1.179) | 1.121 (1.067 to 1.181) | 0.0445 | 0 |
| F  Learned cost prediction | 315 | 18.4291 | 233.2371 | 7.0% | 0.126 (0.117 to 0.134) | 1.111 (1.096 to 1.131) | 1.112 (1.097 to 1.131) | 0.1548 | 0 |

## Planned impact shares, 100,000 records

| Strategy | Workloads | Median, ms | p95, ms | Ended in a full rebuild | Time against A | Time against B | Time against the better one | Median regret, ms | Wrong answers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A  Full recomputation | 315 | 1713.1411 | 3642.0228 | 100.0% | 1.000 (1.000 to 1.000) | 16.915 (15.997 to 18.030) | 16.915 (16.048 to 17.962) | 1230.4723 | 0 |
| B  Always incremental | 315 | 199.0312 | 2346.2728 | 0.0% | 0.059 (0.055 to 0.063) | 1.000 (1.000 to 1.000) | 1.000 (1.000 to 1.000) | 0.0 | 0 |
| C  Fixed threshold | 315 | 206.4874 | 2301.5576 | 0.0% | 0.060 (0.056 to 0.063) | 1.008 (1.001 to 1.013) | 1.008 (1.001 to 1.014) | 0.0247 | 0 |
| D  Bounded exploration | 315 | 230.8381 | 2316.4438 | 10.5% | 0.067 (0.060 to 0.075) | 1.133 (1.050 to 1.241) | 1.133 (1.050 to 1.234) | 0.1182 | 0 |
| E  Adaptive switching | 315 | 341.7918 | 2582.0998 | 24.1% | 0.074 (0.064 to 0.086) | 1.254 (1.148 to 1.385) | 1.254 (1.141 to 1.391) | 0.2283 | 0 |
| F  Learned cost prediction | 315 | 203.9947 | 2385.034 | 0.0% | 0.061 (0.057 to 0.065) | 1.033 (1.027 to 1.038) | 1.033 (1.027 to 1.038) | 0.167 | 0 |

## Planner decisions on planned impact shares

| Strategy | Choice within 5% of the best | Unseen shapes: time against the better one | Half or more affected: time against B | Dropped work and rebuilt | Of those, faster than B |
| --- | ---: | ---: | ---: | ---: | ---: |
| C  Fixed threshold | 93.7% of 910 | 1.094 (1.030 to 1.172) | 1.008 (1.002 to 1.014) | 0 | 0 |
| D  Bounded exploration | 88.3% of 910 | 1.016 (1.010 to 1.025) | 1.050 (1.031 to 1.072) | 88 | 5 |
| E  Adaptive switching | no single choice | 1.008 (1.003 to 1.012) | 1.097 (1.067 to 1.131) | 138 | 6 |
| F  Learned cost prediction | 92.8% of 910 | 1.101 (1.077 to 1.130) | 1.028 (1.017 to 1.042) | 0 | 0 |

## Where full recomputation overtakes incremental work

| Records | Graph shape | Share of records affected |
| ---: | --- | --- |
| 1,000 | chain | none observed |
| 1,000 | cyclic | none observed |
| 1,000 | dense | between 75.00% and 100.00% |
| 1,000 | diamond | between 75.00% and 100.00% |
| 1,000 | hub | between 75.00% and 100.00% |
| 1,000 | nested | between 75.00% and 100.00% |
| 1,000 | sparse | between 75.00% and 100.00% |
| 10,000 | chain | none observed |
| 10,000 | cyclic | none observed |
| 10,000 | dense | none observed |
| 10,000 | diamond | none observed |
| 10,000 | hub | none observed |
| 10,000 | nested | none observed |
| 10,000 | sparse | none observed |
| 100,000 | chain | none observed |
| 100,000 | cyclic | none observed |
| 100,000 | dense | none observed |
| 100,000 | diamond | none observed |
| 100,000 | hub | none observed |
| 100,000 | nested | none observed |
| 100,000 | sparse | none observed |

## Twelve edits in a row, with and without loading the graph

| Strategy | 1,000 records, ms | 1,000 records with setup, ms | 10,000 records, ms | 10,000 records with setup, ms | 100,000 records, ms | 100,000 records with setup, ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A  Full recomputation | 70.325 | 123.715 | 939.1657 | 1480.8065 | 16230.5524 | 22700.022 |
| B  Always incremental | 6.168 | 59.558 | 14.6822 | 556.323 | 36.3651 | 6505.8347 |
| C  Fixed threshold | 6.8501 | 60.2401 | 14.8082 | 556.449 | 38.2371 | 6507.7067 |
| D  Bounded exploration | 6.315 | 59.705 | 14.8948 | 556.5356 | 35.8364 | 6505.306 |
| E  Adaptive switching | 6.3936 | 59.7836 | 15.1124 | 556.7532 | 36.3275 | 6505.7971 |
| F  Learned cost prediction | 7.5967 | 60.9867 | 16.3758 | 558.0166 | 39.4884 | 6508.958 |

## One thing changed at a time

| Changed | Time ratio, planned shares | Time ratio, small edits | Records evaluated, ratio | Meant to keep answers | Wrong trials |
| --- | ---: | ---: | ---: | --- | ---: |
| A frozen heap | 0.949 (0.926 to 0.969) | not run | 1.0 | yes | 0 of 252 |
| B frozen heap | 0.988 (0.979 to 0.997) | not run | 1.0 | yes | 0 of 252 |
| B no authority checks | not run | 0.878 (0.817 to 0.936) | 0.867 | no | 101 of 252 |
| B no cached reuse | 1.026 (1.004 to 1.058) | 2.142 (1.849 to 2.457) | 1.721 | yes | 0 of 567 |
| B no field filter | 0.989 (0.980 to 0.996) | 1.575 (1.384 to 1.854) | 1.306 | yes | 0 of 567 |
| B no mapping resolution | not run | 0.992 (0.966 to 1.010) | 1.0 | no | 142 of 252 |
| B no old edges | not run | 0.973 (0.944 to 1.003) | 1.0 | no | 44 of 252 |
| B no reverse index | 14.841 (13.389 to 16.870) | 6.273 (4.783 to 8.375) | 1.0 | yes | 0 of 567 |
| B no revision awareness | not run | 0.932 (0.855 to 1.013) | 0.95 | no | 167 of 252 |
| D no probe reuse | 1.170 (1.144 to 1.198) | not run | 1.081 | yes | 0 of 252 |
| E no switching | 0.886 (0.815 to 0.955) | not run | 0.812 | yes | 0 of 252 |

## Meaning, on the labeled cases

| Method | Correct records | Missed | Needless outdated | Needless review | F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| all connected | 85 of 305 | 17 | 0 | 141 | 0.6291 |
| engine | 305 of 305 | 0 | 0 | 0 | 1.0 |
| keyword match | 76 of 305 | 137 | 92 | 0 | 0.1134 |
| no authority checks | 298 of 305 | 7 | 0 | 0 | 0.9763 |
| no mapping resolution | 303 of 305 | 1 | 1 | 0 | 0.9967 |
| no old edges | 301 of 305 | 0 | 4 | 0 | 0.9902 |
| no revision awareness | 198 of 305 | 102 | 0 | 3 | 0.4828 |
| revision-blind walk | 174 of 305 | 38 | 93 | 0 | 0.7559 |

## The same study run twice

| Strategy | Workloads | Same answer in both | Time ratio, 5th percentile | Median | 95th percentile |
| --- | ---: | ---: | ---: | ---: | ---: |
| A  Full recomputation | 2170 | 2170 | 0.858 | 0.995 | 1.12 |
| B  Always incremental | 2170 | 2170 | 0.901 | 1.002 | 1.085 |
| C  Fixed threshold | 2170 | 2170 | 0.909 | 1.001 | 1.091 |
| D  Bounded exploration | 2170 | 2170 | 0.909 | 1.003 | 1.09 |
| E  Adaptive switching | 2170 | 2170 | 0.905 | 1.0 | 1.083 |
| F  Learned cost prediction | 2170 | 2170 | 0.908 | 1.002 | 1.093 |
