# Graph Analysis & Intermediary-Chain Detection — TRACE Lite Milestone 1

All graph analysis is built from the canonical transactions with their computed risk scores. No chain is claimed unless it is supported by actual transactions, timestamps and forwarding evidence.

## 1. Graph model

Implemented in `graph/graph_builder.py`.

- **Nodes** = accounts appearing as sender or receiver (optionally includes isolated accounts when an accounts table is supplied).
- **Edges** = every transaction, directed `sender_account → receiver_account`.
- Representation: **`networkx.MultiDiGraph`** with edge key = `transaction_id`.

### Why `MultiDiGraph`?

1. **Direction matters:** money movement is inherently directed; reversing an edge would invert the meaning of source/intermediary/destination.
2. **Parallel transfers preserved:** several transfers between the same accounts remain distinct edges (keyed by transaction ID), preserving individual transaction ID, amount, timestamp, channel, risk score, explanation and triggered indicators. Collapsing them would destroy evidence required for chain/amount/time analysis.
3. Attribute-rich edges and nodes simplify Plotly hover details and chain evidence extraction.

### Node attributes

`account`, `risk_score`, `risk_level`, `incoming_count`, `outgoing_count`, `total_received`, `total_sent`, `counterparty_count`, `potential_intermediary`, `is_new_account`, `reasons`, `explanation`.

### Edge attributes

`transaction_id` (also edge key), `sender_account`, `receiver_account`, `amount`, `timestamp`, `channel`, `city`, `risk_score`, `risk_level`, `explanation`, `reasons`, `transaction_order`.

## 2. Network metrics (`graph/network_analysis.py`)

For structural metrics a simple `nx.DiGraph` view (`structural_graph`) collapses parallel edges and sums amounts per ordered pair as edge weight (so one heavily repeated pair does not distort structural metrics). Metrics computed for every node:

- `unique_in_neighbors`, `unique_out_neighbors` — distinct in/out neighbors in the simple directed graph.
- `betweenness_centrality` — normalized betweenness on the simple directed graph (unweighted), quantifying how often an account lies on shortest paths between other accounts (connector/intermediary position).
- `pagerank` — PageRank on the simple directed graph weighted by summed transfer amount.
- `degree_centrality` — normalized total degree on the simple directed graph.
- `analyze_network` summary: node/edge count, density, weakly/strongly connected components, largest weak component size, isolated node count, top-betweenness accounts, candidate intermediaries list, potential intermediary count.

Network metrics are computed before account scoring and merged into the accounts table so `network_intermediary_position` / explanations use consistent values. The final graph is rebuilt with canonical risk attributes before chain detection and UI display.

## 3. Suspicious account selection & neighborhoods

### `get_neighborhood(graph, account, hops=1|2)`
- Neighbor discovery uses the **undirected view** of the directed graph (both incoming and outgoing relationships count as immediate neighbors), via `single_source_shortest_path_length(..., cutoff=hops)`.
- Returns selected node set, hop distance map (first-degree vs second-degree counts), the **induced directed subgraph** preserving original edge directions/attributes, and a neighbor table: account, hop, direction (`incoming`, `outgoing`, `both`, `indirect`), risk score/level, potential intermediary flag, is-new-account, in/out counts, totals, number of edges to the selected account, and total volume with it.
- Tested on A→B→C→D: A at 1 hop = {A,B}; at 2 hops = {A,B,C}.

### UI investigation
The Network Analysis page defaults to an account neighborhood (1 or 2 hops) of a selected account sorted by risk. It displays:
- Selected account risk score/bar, top reasons, 1-hop/2-hop counts, in/out counts, intermediary flag.
- Risk-coloured directed Plotly graph: Low `#1b8a5a`, Medium `#d97706`, High `#c62828`, center highlighted with dark ring and enlarged node; node size scales with transaction count; potential intermediaries enlarged. Directed edges grouped by risk colour, arrowhead annotations show direction, midpoint markers expose hover details (transaction ID, amount, timestamp, channel, risk score/level, explanation). Up to 80 highest-risk edges are drawn for readability (caption states the full neighborhood counts; all related transactions are listed in tables).
- Neighbor table including connected accounts' risk scores/levels.
- Tabs: incoming transactions, outgoing transactions, second-degree neighbors.
- Optional checkbox to hide edges below score 40 in the chart.
- A focused **medium/high-risk subgraph** view (all accounts connected by transactions scored ≥40, top 80 edges drawn).
- Button to jump to Account Investigation for the selected account; Account Investigation page links back to Network Analysis.

## 4. Candidate intermediary accounts

Computed in `analytics/account_features.py` (`potential_intermediary`, `intermediary_support_count`). An account is a candidate only when **all** core conditions hold:

1. `incoming_count >= 1` and `outgoing_count >= 1`.
2. `forwarded_incoming_count >= 1` — at least one incoming transfer had ≥50% forwarded within the window.
3. `forwarded_volume_ratio >= 0.5` — at least half of received volume was matched to fast forwarding (capped by actual total sent).
4. `pass_through_ratio >= 0.5` — at least half of received volume was sent onward overall.
5. **Support count ≥ 2** among independent supporting indicators:
   - fast forwarding speed: `min_forward_delay_minutes <= 120` minutes;
   - layering support: `layering_event_count >= 1`;
   - coordinated fan-in: `fan_in_24h_max >= 3`;
   - new-account + strong forwarding: `is_new_account` and `forwarded_volume_ratio >= 0.75`.

This deliberately does **not** flag every account with both incoming and outgoing transactions: an ordinary account that pays a bill after receiving a salary fails the ratio/support tests (tested in `test_non_intermediary_with_both_sides_and_partial_forwarding_not_flagged` and slow-forwarding test). Account age is never sufficient alone.

On the bundled sample, 23 candidates are identified, corresponding to the synthetic mule/hub accounts; all 23 are covered by at least one detected chain.

## 5. Intermediary-chain detection (`graph/chain_detection.py`)

### Search algorithm
1. Build edge records from the `MultiDiGraph`, sorted by `(timestamp, transaction_id)`.
2. Select candidate intermediaries from accounts table (`potential_intermediary == True` with in/out ≥1).
3. For each edge entering a candidate from a **non-candidate** sender (start of chain), run DFS through candidate accounts. Each consecutive transition must satisfy:
   - **Chronology & window:** `0 <= t_next - t_prev <= chain_hop_window_hours` (default 24 h).
   - **Plausible forwarding amount:** `0.25 <= amount_next / amount_prev <= 2.0` (allows skimming, partial splits, aggregated fan-in hub forwarding, but rejects unrelated transfers).
   - **No self-loop / no repeated node** in the path (cycles excluded).
   - **Depth bound:** at most `chain_max_edges = 6` edges.
4. A path is recorded when length ≥2 and it ends at a non-candidate destination (or a candidate with no valid continuation). Recording only terminal paths avoids duplicate sub-chains along a longer chain. Exact duplicate transaction sequences are deduplicated.
5. Chains are ranked by `chain_risk_score` and capped at `chain_max_chains = 50`.

### Chain risk score
```
chain_risk_score = round( min(100,
    0.40 * max_transaction_risk
  + 0.20 * avg_transaction_risk
  + 0.30 * max_account_risk_along_chain
  + 0.10 * min(100, 25 * number_of_intermediaries) ) )
```
This is a ranking/prioritisation score for chains; it is not exported as the transaction score and is not proof of fraud.

### Chain explanation (deterministic evidence)
Each chain record includes full hop evidence and reasons built from actual transactions:
- For each of the first two intermediaries: amount received from source, amount forwarded to next account, forwarded percentage, delay in minutes, and transaction IDs (`INCOMING_TX -> OUTGOING_TX`).
- Amount preservation across hops: if max relative difference ≤10%, states it is consistent with near-identical layering; otherwise states initial/final amounts, hop count, and elapsed minutes.
- Coordinated fan-in if an intermediary had ≥3 distinct senders within 24 h.
- Newly opened intermediary accounts with ages (explicitly caveated: supporting context only).
- Counts of High/Medium risk transfers in the chain, highest transaction score, highest account score along the chain.

### Hop record fields
`hop_number`, `transaction_id`, `sender_account`, `receiver_account`, `amount`, `timestamp`, `channel`, `city`, `transaction_risk_score`, `transaction_risk_level`, `explanation`, `minutes_since_previous`, `amount_ratio_vs_previous`.

## 6. Example chain from the bundled sample (illustrative, synthetic data)

**CHAIN-001** — chain risk **79/100**, 3 directed transactions, 86.2 minutes:

| Hop | Transaction | Timestamp | Sender → Receiver | Amount (KZT) | Delay | Tx risk |
|---:|---|---|---|---:|---:|---:|
| 1 | `TXN000556` | 2026-12-12 04:22:17 | ACC-100218 → ACC-100739 | 621,300 | 0 min | 98 High |
| 2 | `TXN000558` | 2026-12-12 04:58:02 | ACC-100739 → ACC-100497 | 587,800 | 36 min | 62 Medium |
| 3 | `TXN000559` | 2026-12-12 05:48:29 | ACC-100497 → ACC-100047 | 538,900 | 50 min | 59 Medium |

Evidence in the chain explanation: ACC-100739 forwarded 95% of received funds within 36 min; ACC-100497 forwarded 92% within 50 min; amounts preserved across 3 hops with max relative difference 8.3%; both intermediaries are newly opened (18 and 16 days old — supporting context only); 1 of 3 transfers is high-risk (max 98). Destination ACC-100047 is non-candidate. Chain risk 79/100.

Other sample chain shapes: 24 two-edge chains (fan-in/fan-out hub source→hub→destination paths), 7 three-edge chains, 3 four-edge chains; 34 chains total covering 45 unique transactions.

## 7. Visualization design

- **Neighborhood graph:** spring layout with fixed seed 42 for deterministic positions; risk-coloured nodes with white borders, center highlighted; potential intermediaries larger; arrows show direction; midpoint markers show edge hover evidence; legend counts by risk level; non-cluttered focused subgraph by default (up to 80 edges).
- **Chain graph:** left-to-right deterministic layout following the account sequence, node colours by account risk level, node labels with account ID and risk score, arrowheads show direction, edge midpoint labels show amount and minutes since previous hop, hover shows transaction/risk details. Slight vertical alternating offset reduces overlap.
- **Medium/high-risk subgraph:** accounts connected by transactions scored ≥40, top 80 edges, high/medium labels visible.

## 8. Limitations

- Chain search follows single edges per hop; when an account splits an incoming amount across multiple outgoing transfers, each branch can form its own path (source→hub→destination combinations). All are real chronological/amount relationships; `chain_max_chains` caps display volume.
- Dense hubs can make the medium/high-risk subgraph visually busy; the account-neighborhood mode is intended for focused investigation.
- Candidate conditions are heuristic thresholds calibrated analytically; they may need review when the organizer dataset becomes available.
- Graph metrics computed on the whole dataset; adding/removing transactions changes centrality deterministically.
- No automatic accusation/blocking: chains are investigation leads requiring human review.
