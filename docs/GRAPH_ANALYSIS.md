# Graph & Temporal Network Analysis — Release Candidate 1

## 1. Graph model

`graph/graph_builder.py` builds a directed `networkx.MultiDiGraph`:

- Nodes are accounts with attributes risk score/level, roles (`account_roles`, `primary_role`, `role_evidence`), counts/totals, potential intermediary flag, pattern IDs, reasons/explanation.
- Edges are individual transactions keyed by `transaction_id`, preserving parallel transfers and carrying sender/receiver, amount, timestamp, channel, city, risk score/level, reasons/explanation.
- Self-loops are preserved in the graph for completeness but excluded from flow/forwarding/chains/patterns (documented flow semantics).

`graph/network_analysis.py` collapses parallel transfers into a simple weighted directed graph for structural metrics:

- Betweenness centrality (normalized, unweighted simple graph),
- Degree centrality,
- Unique in/out neighbors,
- **Weighted PageRank implemented in pure Python** (`weighted_pagerank`) via deterministic power iteration on the collapsed graph (weights = summed transfer amounts, dangling nodes distributed uniformly, tolerance 1e-10, max 200 iterations). This removes the Milestone 1 silent uniform `1/n` fallback caused by missing SciPy; PageRank values vary across accounts and sum to 1.0.

`get_neighborhood(graph, account, hops)` returns 1- or 2-hop undirected-radius neighborhoods with directed induced subgraph, per-neighbor hop/direction/risk/volume/role mapping.

## 2. Monetary matching / allocation policy

`analytics/monetary_matching.py` (`match_account_flows`) is shared by transaction features, account features, aggregation and split-flow detectors:

- Excludes self-transfers.
- Strict chronological rule: an inflow is eligible to fund an outflow only when `inflow_time < outflow_time`; identical timestamps are simultaneous activity, not claimed sequential forwarding.
- Only inflows within the configured window (default 24h) of the outflow are eligible.
- FIFO consumption: oldest available inflow lot first; each inflow and outflow matched at most up to its actual amount; an inflow can split across outflows, and an outflow can draw from multiple inflows.
- Produces auditable `FlowMatch` records (account, incoming/outgoing tx IDs, matched amount, timestamps, delay, counterparties) and account totals.
- **Interpretation:** matches are bounded allocation hypotheses, not proof of fund provenance or control. UI/explanations/pattern records state this limitation.

## 3. Temporal network patterns (`analytics/temporal_patterns.py`)

All patterns use the unified schema in `analytics/pattern_schema.py`:

`pattern_id`, `pattern_type`, `pattern_label`, `accounts`, `transaction_ids`, `directed_relations`, `timestamps`, `amounts`, `start_time`, `end_time`, `duration_minutes`, `consistency` (max consecutive relative difference, amount range, total, retention, distinct senders/receivers), `strength` (0–1), `roles`, `evidence_family`, `explanation`, `limitations`, `overlap` (overlapping pattern IDs/shared transaction IDs), `supporting_evidence`. After scoring, ranking adds `max_transaction_risk`, `mean_transaction_risk`, `max_account_risk`, `pattern_risk_score`, `rank`.

### 3.1 Linear flows

Candidate intermediaries are base accounts with `potential_intermediary=True` (FIFO forwarded ratio ≥0.5, pass-through ≥0.5, at least two independent support indicators among fast delay, layering, fan-in, new-account strong forwarding). Chronological DFS finds directed paths where:

- each next hop is strictly later than the previous and within `chain_hop_window_hours` (24h),
- consecutive transfer amount ratio is within `chain_min_amount_ratio`–`chain_max_amount_ratio` (0.25–2.0),
- no account is repeated,
- max 6 hops; terminal path deduplicated and capped (50).
- Pattern strength combines amount preservation, hop speed and intermediary count.

Legacy chain records (`graph/chain_detection.py: chains_from_patterns`) are built from ranked linear patterns with final transaction/account risk scores, full hop evidence, overlap disclosure and limitations. Existing dashboard chain views and tests use this compatibility view.

### 3.2 Circular flows

Simple directed cycles of length 3–6 where:

- every hop is strictly later than the previous within `cycle_max_hop_hours` (24h),
- total cycle duration ≤ `cycle_max_duration_hours` (24h),
- consecutive amount ratios and the closing-loop ratio (first/last) are within `cycle_min_amount_ratio`–`cycle_max_amount_ratio` (0.5–1.5),
- deduplicated by sorted transaction-ID set; capped (50).

Output includes retention ratio, max consecutive relative difference, loop-close ratio, per-hop ratios and duration. All cycle participants receive role `circular`. Two-node refunds are excluded by `cycle_min_length=3` (negative control tested).

### 3.3 Aggregation (fan-in → consolidated outflow)

For accounts with pass-through ≥0.5 and forwarded volume ratio ≥0.5, each outgoing transaction whose FIFO matches include inflows from ≥`aggregation_min_senders` (3) distinct senders is evaluated. Matched inflow amount must cover ≥`aggregation_min_forwarded_ratio` (50%) of the outflow; pattern contains full matched-flow list, distinct matched sender count, matched inflow amount, outflow amount, coverage ratios, latest-inflow-to-outflow delay, hub = `collection` role, senders `source`, outflow receivers `destination`. Strength combines sender count, coverage and speed.

### 3.4 Split-flow reconstruction

For each transaction with FIFO outgoing matches: if matched outflows go to ≥`split_min_recipients` (2) distinct recipients and the forwarded ratio of the inflow is within `split_min_forwarded_ratio`–`split_max_forwarded_ratio` (0.5–1.1), emit a split pattern containing the inflow, matched outflows, recipients, matched/outflow amounts, forwarded ratio, first-outflow delay and duration. Distribution hub gets role `distribution`; recipients `destination`; source `source`.

## 4. Behavioral patterns (Stage 2) and overlap

`analytics/behavioral_patterns.py` emits unified records for `repeated_transfer`, `coordinated_amount` and `takeover_burst` before graph/scoring. `compute_pattern_overlaps` populates each pattern's overlap block. On the organizer dataset, 31 patterns are detected: 15 linear, 2 circular, 2 aggregation, 4 split, 3 repeated-transfer, 2 coordinated-amount, 3 takeover-burst. Overlaps are disclosed in pattern records, explanations, chain views and UI (e.g., the split-flow pattern sharing the 900k inflow with three linear branches; circular flows overlapping partial linear chains).

## 5. Pattern ranking

`rank_patterns` uses final canonical transaction/account scores after explanations/graph:

`pattern_risk_score = round(min(100, 0.40·strength·100 + 0.30·max_tx + 0.15·mean_tx + 0.15·max_account))`

Patterns are ranked by risk score, strength, start time and pattern ID. Pattern IDs are stable (`PAT-LIN-`, `PAT-CIR-`, `PAT-AGG-`, `PAT-SPL-`, `PAT-REP-`, `PAT-CAM-`, `PAT-TOB-`).

## 6. Dashboard visualisation and limitations

- **Network neighborhood:** risk-colored directed Plotly graph with arrows, hover transaction/role details, 1–2 hop expansion, hide-low-risk-edge option, neighbor table with roles, incoming/outgoing tabs, second-degree neighbor tab.
- **Risk-colored subgraph:** medium/high-risk focused graph, decluttered labels (all labels only ≤18 nodes; denser views label high/medium/center/intermediary), top 80 edges.
- **Pattern explorer:** select any pattern to inspect type, rank, strength, pattern risk score, roles, consistency metrics, explanation, limitations, overlap, directed relation table with tx risk scores; expandable all-patterns table.
- **Chain view:** linear chains displayed with compact abbreviated amount labels (`k/M`), alternating label offsets, dynamic figure height for 5-hop paths, node labels without multiline crowding, risk-edge legend, overlap and limitation disclosure.
- **Limitations:** patterns are retrospective heuristic evidence; alternate legitimate explanations (instalments, merchant collections, payroll, refunds, treasury) exist and are stated in pattern records/UI; graph metrics describe structure only and are not proof of control.


## 7. Milestone 2B optional communities & topology workspace

`graph/community_detection.py` projects the account graph to an undirected simple weighted graph (non-self pairs only, parallel/bidirectional edges aggregated by summed amount, self-transfers excluded, isolated accounts singleton) and runs deterministic Louvain (`seed=42`, `resolution=1.0`, greedy-modularity fallback). On the organizer dataset: 15 communities, modularity 0.747734, 0 isolated accounts. Community membership is structural context only; it never alters canonical scores or implies a fraud network. Every community includes member accounts, internal non-self transaction count/volume, high-risk counts, related patterns, major accounts/roles and limitations; UI shows selected-community graph, timeline and evidence.

`components/pattern_visuals.py` renders each canonical pattern record's directed relations for all seven pattern types (linear, circular, aggregation, split, repeated-transfer, coordinated-amount, takeover-burst). Every edge maps to an actual pattern transaction ID; no edges are invented. `components/timeline.py` renders chronological evidence timestamps with delta from previous event and explicit non-causality caption.
