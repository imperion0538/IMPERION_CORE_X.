# Reference dashboard and analysis audit

Scope: repair the existing reference command center, retaining its embedded original artwork and 1536×864 tile coordinates. No alternate dashboard or trading automation is introduced.

| Area | Check and change | Remaining limit |
|---|---|---|
| Original design | Original artwork hash and tile coordinates are regression-tested. Menu masks cover baked lettering; one readable label per item. Floating research link removed; existing Analytics links retained. | Artwork is decorative, including its central coin. |
| Layout | Fit uses visual viewport height/width; existing portrait layout retained. Compact table rows remain within frames, details scroll independently. | Small landscape screens scale the original reference rather than redesigning it. |
| Model map | Draw actual model bins directly at tile resolution; detail is vector-based. Removed repeated portrait-PNG thumbnail download. | This is a current assumed-leverage density profile, not observed historical liquidation heat. No invented time axis. |
| Price and 24h metrics | 1h/4h changes use exact closed-minute endpoints; 24h/high/low/base volume use the exchange rolling ticker. Different horizon methods are labeled. | Exchange outages produce missing sections; sources are not simultaneous. |
| Correlation/beta | Closed hourly bars are aligned by timestamp; missing reference/gaps cannot produce spurious correlations or crash the endpoint. | Descriptive historical correlation, no predictive guarantee. |
| OI/funding | Per-field ages survive live overlays and persistence. Fresh price cannot renew stale OI/funding; stale mark cannot value fresh Binance OI. Funding annualization is arithmetic, not a forecast. | USD OI includes price effects; ownership/direction cannot be established from totals. |
| CVD | Closed-minute sums in both API and analysis; source coverage is exposed. Score/stress CVD uses only recent sources with >=80% observed minutes. | Captured aggressor flow across monitored venues, not complete market volume. |
| Minute observations | Exact half-open UTC windows include the first eligible minute and exclude the open minute. Basis uses the latest ordered observation. | Missing venue observations remain a coverage limitation. |
| Options | Null ratio when call OI is zero; stale option snapshots are not displayed as current. Partial premium-flow response is labeled. | Greeks/GEX are model estimates, signed dealer exposure unproven. |
| Score/stress | Missing inputs yield insufficient_data rather than a fabricated neutral score. Funding payment is described without claiming known long/short crowd identity. | Heuristic indexes are not calibrated probabilities or portfolio risk. |
| Source failures | Analysis gathers upstream sections independently and preserves per-source error/stale status. Public context has its own bounded wait. | Individual third-party feeds may remain unavailable. |
| On-chain | Fresh-block Ethereum RPC fallback with bounded parallel requests; configured URLs redacted. BTC mempool behavior retained. | Not verified wallet ownership or exchange net deposits. |
| Orderbook | Missing/stale sampled depth is not shown as a current book. Existing sequence-gap, crossed-book and finite-depth safeguards remain. | Sampled walls are not executable quotes or proof of persistent liquidity. |
| Technical cards / Telegram | Original templates/commands retained. A zero 4h OI change no longer falls through to a different horizon. Technical levels fall back to observed range extremes instead of invented ±1% levels; incomplete closed-bar history blocks card rendering. | Configured delivery is separate from a test message; no unsolicited Telegram message is sent by this audit. |
| Unintegrated modules | Existing Terminal/Portfolio/AI views explicitly explain that private orders/accounts/signals are not integrated. | No fabricated positions, PnL or confidence values are added to imitate the reference artwork. |

Validation: Python regression tests (including PostgreSQL tests in CI), JS syntax checks, DOM execution of all 19 detail views under available/missing APIs, and DOM execution against captured public API schemas. Live browser and production endpoint verification are performed after release; test counts and actual deployment result are reported separately.
