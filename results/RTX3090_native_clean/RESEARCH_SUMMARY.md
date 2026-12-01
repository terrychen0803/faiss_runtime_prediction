最終驗收：PASS_WITH_WARNINGS。工程收集完整性：PASS；研究資料有效性：PASS_WITH_WARNINGS。

依實際 Manifest 與原始資料重新計算：32 configurations、96 GT、32 dry runs、128 cells、11 serialized index assets。驗收錯誤 0，錯誤 completed 0，失敗 attempts 0。原始收集範圍 storage = 28998685464 bytes（新增分析與 exports 不計）。

Distribution 代號依保留的生成程式：C 為 256-center clustered Gaussian，G 為 standard Gaussian，S 為 SIFT。configuration_summary.csv 保留原始代號與 Manifest 參數。

本次只讀取原始資料；僅新增本目錄報告與獨立 Research Review Archive。未執行 workload、建立索引、profiling、訓練或 GitHub 操作。

逐一驗證 Manifest SHA256、資產檔 SHA256、128 cells 的 audit raw hashes、identity、所需非空檔案、query pool/輸出矩陣形狀、actual query count、輸出 ID 範圍/唯一性、距離排序/有限值、batch count、boundary 與 QPS 算術。空的 go/finish、lock 或無輸出的 worker.log 是控制/記錄檔，不算缺失資料。詳見 cell_verification.json 與 asset_verification.json。

原始封存檔：`<PROJECT_ROOT>/exports/faiss_native_clean_20261201T005039Z.tar`；29002629120 bytes。所有 1884 個 regular payload 均完整讀取並核對現存原始內容；SHA256 = `57864a014e262c3828fc4bddd7ffd92277bc41672482a8962992f5cea2927a07`，與原 sidecar 一致。

實際 PMU backend：`perf_stat_interval`，perf version 7.0.14。版本採用收集時保存的 `logs/preflight_environment.txt`。Nsight NVIDIA Nsight Systems version 2026.5.1.161-265138896106v0 只屬 preflight probe；最終 32 個 dry run 均非 Nsight。完整逐配置 argv 保存在 profiling_commands.json。

F01 實際指令（其他配置只有輸出/FIFO 路徑不同）：

```sh
sudo -n perf stat -a --delay=-1 --control=fifo:<PROJECT_ROOT>/runs/F01/dry_01/attempt_1796083455479609847/perf.control,<PROJECT_ROOT>/runs/F01/dry_01/attempt_1796083455479609847/perf.ack -I 100 -x ';' --no-big-num --no-scale -o <PROJECT_ROOT>/runs/F01/dry_01/attempt_1796083455479609847/perf.csv -e cycles,instructions,cache-references,cache-misses,branches,branch-misses,uncore_imc/data_reads/,uncore_imc/data_writes/ --interval-count 230
```

Search boundary 採 cooperative boundary：worker 正式 batch search loop 前後的 monotonic timestamp；不含 loading、warmup、recall、檔案序列化與 profiler shutdown。100 ms interval；FIFO enable ACK 在 search_start 前，disable 在 search_end 後。時鐘 epoch 不確定性約 81–86 ms，加 2 ms edge margin；只保留可證實完全落在 prefix 內的 interval。這會排除部分短視窗邊緣樣本。

六個 core event 是 system-wide，包含全部 16 logical CPUs 與背景服務；IMC 是 socket-wide；不能解讀為目標 process counter。OS CPU/RSS/fault 為 process-level，frequency 與 memory PSI 為 host/system-wide。

| Counter | Unit | Scope | 有效配置 | 缺失配置 | Running ratio |
|---|---|---|---:|---:|---|
| branch-misses | count | system-wide | 32 | 0 | 1.000–1.000 |
| branches | count | system-wide | 32 | 0 | 1.000–1.000 |
| cache-misses | count | system-wide | 32 | 0 | 1.000–1.000 |
| cache-references | count | system-wide | 32 | 0 | 1.000–1.000 |
| cycles | count | system-wide | 32 | 0 | 1.000–1.000 |
| instructions | count | system-wide | 32 | 0 | 1.000–1.000 |
| uncore_imc/data_reads/ | MiB | socket-wide | 32 | 0 | 1.000–1.000 |
| uncore_imc/data_writes/ | MiB | socket-wide | 32 | 0 | 1.000–1.000 |

Missingness 以 Search phase 的 fully-contained valid samples 計；raw 起始/停用區段的 `<not counted>` 另列於 pmu_counter_quality.csv，不把它們混入 search missingness。實際有效樣本的 running ratio 均為 1.0，未見 multiplexing；使用 `--no-scale`，未自行補算 multiplexed counter。event_runtime_ns 在 system-wide core event 是 CPU 聚合值，不能直接當作 wall-clock observation duration。

取得有效 socket-wide DRAM read/write counter。記錄的 sysfs read event=0x01、write event=0x02，scale=6.103515625e-5 MiB/count。perf.csv 已套用單位 scale：

`bandwidth_MiB/s = Σ(valid printed MiB) / Σ(nominal CSV interval seconds)`

`bandwidth_bytes/s = bandwidth_MiB/s × 1048576`

不再乘 64；未以 cache miss × cache-line size 假裝實測 DRAM。Counter 語意僅採保留的 PMU_CAPABILITIES/sysfs metadata 與 raw unit，不推定 process 級流量。L1/L2/L3 miss、memory-stall events 只有 capability probe，未在 production 收集；Backend Bound 亦未收集，相關 feature 全部 null。

各 Search Prefix 的完整視窗與有效 PMU coverage 如下。70% 是初步時間 coverage 標準；並列實際短 prefix 有效數與「完整視窗且有效」數，兩者不可互換。每配置實際時間與各 counter 樣本數保存在 192-row observation_window_coverage.csv。

| Window s | 完整 Window | 實際 Prefix ≥70% | 完整且 ≥70% | Natural completion 總數 | 提前自然結束 | Joint core 有效時間點總數 | 有效 Counter rows |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.5 | 31 | 2 | 2 | 30 | 1 | 98 | 784 |
| 1 | 31 | 31 | 31 | 30 | 1 | 251 | 2008 |
| 2 | 27 | 31 | 27 | 30 | 5 | 535 | 4280 |
| 5 | 21 | 31 | 21 | 30 | 11 | 1249 | 9992 |
| 10 | 9 | 31 | 9 | 30 | 23 | 1921 | 15368 |
| 20 | 2 | 31 | 2 | 30 | 30 | 2309 | 18472 |

Coverage = 各 counter 合格 nominal interval 時長總和 / actual prefix duration；core coverage 取六項最小值。判定使用 running-ratio 加權 coverage；本資料 ratio=1，兩者相同。CSV 另提供相對 requested window 的 coverage。Rate 僅以有效 interval 時長為分母，不將缺失時間補零，也不 extrapolate 到未觀測區間。

- 0.5s 不足完整視窗：F21；實際 prefix coverage <70%：F01, F02, F03, F04, F05, F06, F08, F09, F11, F12, F13, F14, F15, F16, F17, F18, F19, F20, F21, F22, F23, F24, F25, F26, F27, F28, F29, F30, F31, F32。
- 1s 不足完整視窗：F21；實際 prefix coverage <70%：F21。
- 2s 不足完整視窗：F13, F15, F21, F27, F30；實際 prefix coverage <70%：F21。
- 5s 不足完整視窗：F02, F13, F15, F16, F20, F21, F22, F26, F27, F30, F31；實際 prefix coverage <70%：F21。
- 10s 不足完整視窗：F01, F02, F03, F05, F06, F08, F09, F11, F12, F13, F15, F16, F17, F18, F20, F21, F22, F26, F27, F28, F29, F30, F31；實際 prefix coverage <70%：F21。
- 20s 不足完整視窗：F01, F02, F03, F04, F05, F06, F07, F08, F09, F10, F11, F12, F13, F14, F15, F16, F17, F18, F19, F20, F21, F22, F24, F26, F27, F28, F29, F30, F31, F32；實際 prefix coverage <70%：F21。

GT runtime median 範圍 0.463750–26.977017s。CV 使用 3 repeats 的 sample SD/mean；>10% 名單：無。超標只標 warning_accepted，不直接重收。Runtime、QPS、load runtime 與 recall 採 GT median；peak_rss_bytes 採三次 GT process lifetime peak 的最大值，含 loading/buffers/recall，不是 search-only RSS。Recall 僅 256 個固定 queries，不能當作全 query population 的 recall；已由保存的 first-256 output 對 exact reference 獨立核對。

Hardware feature table 優先 2s；不足 2s：F13, F15, F21, F27, F30，保留 actual duration。<70%：F21。IPC=Σinstructions/Σcycles；MPKI=1000×Σmisses/Σinstructions，分子分母只採共同有效時間點。Cache MPKI 是 generic cache-misses，不自行改名 LLC MPKI；branch_mpki 是 branch-misses per 1000 instructions。OS 指標由同 prefix 的完整 telemetry intervals 計算。process CPU% 使用 CPU time deltas / wall time，100%=一個 logical CPU；host frequency 是各 logical CPU MHz 算術平均後按時間加權；RSS 為 interval endpoint 時間加權平均；fault rate 用 delta/seconds；memory PSI 使用 total stall microseconds delta 計算 percent，並保留 avg10。avg10 是當時已可見的歷史平滑值，不能解讀為純 prefix stall rate。

hardware_feature_summary.csv 不含 GT、query count、index internal parameters、query progress、recall 或 future trace。config_id 僅供 join；window duration、completeness、coverage、mask 與 scope 屬 audit metadata，不應作為 hardware-only predictors。每列保留 counter_scope、OS scope、missingness mask/reason、有效 interval 時長及樣本數。所有 CSV 缺值使用 literal null；HNSW/IVF 不適用參數為 null，原因寫在 configuration_summary.csv。

以下僅作描述性對照。Runtime/QPS/Recall/RSS 來自 unprofiled GT；IPC、Cache MPKI、DRAM 來自獨立 dry run 的前 2s 或實際短 prefix，不是同一執行的因果關係。RSS 單位 GiB，DRAM 單位 MiB/s。

Search Threads：

| Config | Runtime s | QPS | Recall@k | Peak RSS GiB | IPC | Cache MPKI | DRAM R MiB/s | DRAM W MiB/s | HW actual s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| F10 | 13.360 | 3742.6 | 0.91484 | 2.016 | 0.423 | 88.417 | 25021.564 | 260.630 | 2.000 |
| F11 | 8.644 | 5784.1 | 0.91484 | 2.016 | 0.322 | 104.608 | 36080.386 | 538.473 | 2.000 |
| F01 | 5.891 | 8487.1 | 0.91484 | 2.016 | 0.232 | 124.661 | 40080.759 | 1049.953 | 2.000 |
| F12 | 5.535 | 9032.6 | 0.91484 | 2.016 | 0.151 | 107.944 | 40051.290 | 2052.564 | 2.000 |

1→8 threads 的 GT runtime 13.360→5.535s，描述性 speedup 2.41×；不能由此單獨判定瓶頸。

efSearch：

| Config | Runtime s | QPS | Recall@k | Peak RSS GiB | IPC | Cache MPKI | DRAM R MiB/s | DRAM W MiB/s | HW actual s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| F02 | 3.943 | 12679.1 | 0.80156 | 2.016 | 0.227 | 126.942 | 39739.233 | 1402.535 | 2.000 |
| F01 | 5.891 | 8487.1 | 0.91484 | 2.016 | 0.232 | 124.661 | 40080.759 | 1049.953 | 2.000 |
| F03 | 8.340 | 5995.2 | 0.96055 | 2.016 | 0.249 | 113.121 | 40124.366 | 881.177 | 2.000 |
| F04 | 10.941 | 4569.8 | 0.98281 | 2.016 | 0.274 | 101.411 | 39810.965 | 610.539 | 2.000 |

efSearch 32→256 時，runtime 3.943→10.941s，recall 0.80156→0.98281。

Database Size：

| Config | Runtime s | QPS | Recall@k | Peak RSS GiB | IPC | Cache MPKI | DRAM R MiB/s | DRAM W MiB/s | HW actual s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| F15 | 1.490 | 33548.4 | 0.99883 | 0.501 | 0.345 | 75.476 | 39015.266 | 197.717 | 1.488 |
| F16 | 4.191 | 11929.4 | 0.95273 | 1.174 | 0.246 | 116.981 | 40230.140 | 542.582 | 2.000 |
| F01 | 5.891 | 8487.1 | 0.91484 | 2.016 | 0.232 | 124.661 | 40080.759 | 1049.953 | 2.000 |
| F17 | 7.528 | 6642.2 | 0.81602 | 3.700 | 0.211 | 131.543 | 39631.842 | 1577.344 | 2.000 |

各配置使用不同 serialized assets；即使只改一項 Manifest 因素，index graph 建構、資料生成與 recall 差異仍需一起解讀。沒有跨次 build 重複，不能把一次資產差異當成普遍因果結論。

Dimension：

| Config | Runtime s | QPS | Recall@k | Peak RSS GiB | IPC | Cache MPKI | DRAM R MiB/s | DRAM W MiB/s | HW actual s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| F01 | 5.891 | 8487.1 | 0.91484 | 2.016 | 0.232 | 124.661 | 40080.759 | 1049.953 | 2.000 |
| F18 | 9.537 | 5242.8 | 0.88438 | 3.733 | 0.194 | 156.872 | 40888.736 | 732.853 | 2.000 |

各配置使用不同 serialized assets；即使只改一項 Manifest 因素，index graph 建構、資料生成與 recall 差異仍需一起解讀。沒有跨次 build 重複，不能把一次資產差異當成普遍因果結論。

Distribution：

| Config | Runtime s | QPS | Recall@k | Peak RSS GiB | IPC | Cache MPKI | DRAM R MiB/s | DRAM W MiB/s | HW actual s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| F01 | 5.891 | 8487.1 | 0.91484 | 2.016 | 0.232 | 124.661 | 40080.759 | 1049.953 | 2.000 |
| F19 | 10.512 | 4756.6 | 0.27578 | 2.016 | 0.218 | 131.711 | 40019.025 | 1198.191 | 2.000 |

各配置使用不同 serialized assets；即使只改一項 Manifest 因素，index graph 建構、資料生成與 recall 差異仍需一起解讀。沒有跨次 build 重複，不能把一次資產差異當成普遍因果結論。

Graph Connectivity：

| Config | Runtime s | QPS | Recall@k | Peak RSS GiB | IPC | Cache MPKI | DRAM R MiB/s | DRAM W MiB/s | HW actual s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| F01 | 5.891 | 8487.1 | 0.91484 | 2.016 | 0.232 | 124.661 | 40080.759 | 1049.953 | 2.000 |
| F20 | 4.226 | 11830.8 | 0.80625 | 1.897 | 0.236 | 119.674 | 39543.242 | 1279.837 | 2.000 |

各配置使用不同 serialized assets；即使只改一項 Manifest 因素，index graph 建構、資料生成與 recall 差異仍需一起解讀。沒有跨次 build 重複，不能把一次資產差異當成普遍因果結論。

Total Query Count：

| Config | Runtime s | QPS | Recall@k | Peak RSS GiB | IPC | Cache MPKI | DRAM R MiB/s | DRAM W MiB/s | HW actual s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| F13 | 1.185 | 8438.0 | 0.91484 | 2.016 | 0.221 | 131.027 | 40070.857 | 988.277 | 1.194 |
| F01 | 5.891 | 8487.1 | 0.91484 | 2.016 | 0.232 | 124.661 | 40080.759 | 1049.953 | 2.000 |
| F14 | 11.795 | 8478.1 | 0.91484 | 2.016 | 0.222 | 131.485 | 40166.429 | 1004.918 | 2.000 |

F13 的 profiling search 自然結束於 2s 前；其硬體摘要使用實際短 prefix，不與完整 2s 混稱。固定 query pool 與共同 query prefix 下，QPS 仍只作描述性比較。

Index Type：

| Config | Runtime s | QPS | Recall@k | Peak RSS GiB | IPC | Cache MPKI | DRAM R MiB/s | DRAM W MiB/s | HW actual s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| F16 | 4.191 | 11929.4 | 0.95273 | 1.174 | 0.246 | 116.981 | 40230.140 | 542.582 | 2.000 |
| F25 | 26.977 | 37.1 | 1.00000 | 1.047 | 0.562 | 112.335 | 27282.194 | 160.161 | 2.000 |
| F26 | 4.228 | 236.5 | 1.00000 | 1.047 | 0.502 | 9.315 | 6015.204 | 282.686 | 2.000 |
| F27 | 1.460 | 6849.9 | 0.99961 | 1.053 | 0.327 | 93.708 | 41624.076 | 163.844 | 1.473 |
| F28 | 5.417 | 1846.0 | 1.00000 | 1.053 | 0.261 | 126.890 | 43356.013 | 179.587 | 2.000 |
| F29 | 9.548 | 1047.3 | 1.00000 | 1.053 | 0.572 | 103.592 | 25358.962 | 108.803 | 2.000 |
| F30 | 1.399 | 35744.6 | 0.25234 | 0.407 | 1.115 | 9.320 | 16352.891 | 143.132 | 1.346 |
| F31 | 3.817 | 13100.5 | 0.25234 | 0.407 | 1.189 | 9.912 | 18688.902 | 313.743 | 2.000 |
| F32 | 14.610 | 3422.3 | 0.25234 | 0.407 | 1.227 | 9.854 | 5968.498 | 106.797 | 2.000 |

F16 與 F25–F32 均為 C、N=500000、d=384、k=10，但 query count、batch、threads、efSearch/nprobe 與 recall 不同，並非完全受控的 index 效能比較。IVF nlist=1024；IVFPQ PQ m=48、nbits=8 只由保留 scripts/assets.py 定義，不混入 hardware features。

| Config | Type | Queries | Batch | Threads | efSearch | nprobe | Recall |
|---|---|---:|---:|---:|---:|---:|---:|
| F16 | HNSWFlat | 50000 | 64 | 4 | 64 | null | 0.9527343750000001 |
| F25 | FlatL2 | 1000 | 1 | 1 | null | null | 1.0 |
| F26 | FlatL2 | 1000 | 64 | 4 | null | null | 1.0 |
| F27 | IVFFlat | 10000 | 64 | 4 | null | 8 | 0.999609375 |
| F28 | IVFFlat | 10000 | 64 | 4 | null | 32 | 1.0 |
| F29 | IVFFlat | 10000 | 1 | 1 | null | 32 | 1.0 |
| F30 | IVFPQ | 50000 | 64 | 4 | null | 8 | 0.25234375 |
| F31 | IVFPQ | 50000 | 64 | 4 | null | 32 | 0.25234375 |
| F32 | IVFPQ | 50000 | 1 | 1 | null | 32 | 0.25234375 |

F25/F26、F28/F29、F31/F32 同時改 batch 與 threads，不能分離各自效應；F27/F28 的 nprobe 差異伴隨 recall 改變，F30/F31 則在本次 256-query validation 得到相同 recall。F25 的 dry run 達上限但 GT 為完整查詢，不能拿 dry runtime 當 GT runtime。

工程完整性通過與研究限制需分別解讀。完整 20s 且達 coverage 標準者只有 F23/F25；短任務對長 prefix 屬結構性缺失。現有資料可做附帶 scope/coverage 限制的初步描述分析，不能直接宣稱已證明 Memory-bound，亦未進行模型訓練或正式因果推論。

所有問題與影響配置記錄於 FINAL_ACCEPTANCE.json warnings；不自動重收。若出現工程錯誤則列於 errors 並降為 FAIL；研究語意無法確認才需要 REVIEW_REQUIRED。

Research Review Archive：`<PROJECT_ROOT>/exports/faiss_research_review_20261201_final_acceptance.tar.gz`。包含六項要求輸出、可重現分析程式、雜湊驗證證據、Manifest、Protocol、PMU capability、版本記錄、128 cells 的小型 metadata 與 32 個 production raw perf/OS telemetry；不含大型 index、database/query arrays、search output NPZ 或完整 Nsight report。另有 SHA256 sidecar 與 review_archive_receipt.json。
