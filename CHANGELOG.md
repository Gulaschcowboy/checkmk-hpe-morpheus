# Changelog

## 1.4.1 — 2026-12-08

- Security: on Checkmk 2.4 the API token, OAuth refresh token and client secret were passed to the special agent as plaintext command-line arguments (readable by local users via `ps` or `/proc/<pid>/cmdline`). They are now passed as password-store references on all supported versions (2.4, 2.5, 3.0); the agent resolves them at runtime (2.5+ public password-store API, 2.4 `cmk.utils.password_store`). The ineffective `setproctitle` mitigation is removed. No rule change needed; the next check run uses the new transport.

## 1.4.0 — 2026-12-07

First release of the independently maintained fork, published as a GitHub release (https://github.com/Gulaschcowboy/checkmk-hpe-morpheus/releases). It contains upstream 1.3.0 (automatic OAuth renewal) and all fork changes of 1.2.1-b1 to 1.3.0-b13 listed below; the version 1.4.0 distinguishes it from the upstream 1.3.0 package. Compared to 1.3.0-b13 the only functional change is the vCPU count in *Morpheus VM CPU* (see below; tested as 1.4.0-b1).

Upgrade notes (from upstream 1.x):
- Checkmk 3.0 is supported (Until Version `3.1.0`, exclusive); minimum stays `2.4.0`.
- The *Piggyback host prefix* option is removed; with name/hostname mode and a former non-empty prefix, add a *Hostname translation for piggybacked hosts* rule to keep the old host names (see 1.2.1-b2).
- Snapshot age uses the built-in rule *Virtual machine snapshots*; rules of the fork rule *Morpheus VM snapshot age* (1.3.0-b6 and older betas) no longer take effect (see 1.3.0-b7).
- Run a service discovery on the source host and the VM hosts to add the new service *Morpheus Guest Agents*; missing guest/Morpheus agents are WARN by default.
- Health alarm and license collection are enabled by default.

- Morpheus VM CPU: the summary now also shows the configured number of virtual CPUs (`maxCores` from the Morpheus API, already collected by the special agent), like the VMware check *ESX CPU* (e.g. "Usage: 12.50%, 4 virtual CPUs"). It is display only: no new metric, no levels, no rule or discovery change. If the API does not report a valid count, the part is omitted.
- Repository: remove upstream leftovers (bundled 1.0.4 sources, `package/` with the upstream 1.1.0–1.3.0 MKPs, per-version release notes, upgrade, validation, revision and publishing documents, `TEST_RESULTS.txt`). Packages are now published as GitHub release assets; see `docs/RELEASING.md`.
- Docs: version-independent `docs/UPGRADE.md` (download from GitHub releases); README compatibility table updated to Checkmk 2.4–3.0 (Until Version `3.1.0`); security reports and issues point to this repository.

## 1.3.0-b13 — 2026-12-04 (fork Gulaschcowboy/checkmk-morpheus)

- Morpheus VM Memory: when the API reports that the Morpheus agent is not installed (`agentInstalled` false), the memory values are still shown (with metrics) but no longer evaluated: the service stays OK and the summary says "unverified: Morpheus agent not installed, not evaluated". Without the agent Morpheus reports memory from the hypervisor view, which does not reflect guest usage (in the field near 0 GiB for running guests). This also applies to exactly 0 used memory, which previously caused UNKNOWN. The missing agent itself is reported by the service *Morpheus Guest Agents*. VMs with the Morpheus agent keep the configured levels; if the API does not report `agentInstalled`, the previous behavior (UNKNOWN for zero memory without agent heartbeat) is unchanged.
- The UNKNOWN text for zero memory now says "agent heartbeat" instead of "guest-agent heartbeat" (the check uses the Morpheus agent's `lastAgentUpdate`).

## 1.3.0-b12 — 2026-12-04 (fork Gulaschcowboy/checkmk-morpheus)

- Morpheus VM: a Morpheus status message on a VM with an otherwise healthy status (e.g. `provisioned` with "Host Unable to reach Appliance Url … Please verify network configuration.") is now shown as a separate result "Status message: …" and causes WARN by default (previously OK). The state is configurable in the rule *Morpheus VM* (option *State if Morpheus reports a status message for a healthy VM*: OK/WARN/CRIT/UNKNOWN). VMs with a non-healthy status keep their status-derived state and the message as before. Platform components, clouds, zones and datastores are unchanged.
- New piggyback service **Morpheus Guest Agents** per VM with two sub-checks:
  - *QEMU guest agent* (`guestAgentStatus`, the hypervisor guest agent shown in the Morpheus UI as data source, comparable to the VMware Tools): connected is OK; not connected while the VM is powered on is **WARN by default**; a VM that is not powered on is OK.
  - *Morpheus agent* (`agentInstalled`/`agentVersion`, newly collected by the special agent): installed is OK and shows the version; not installed is **WARN by default** (Morpheus recommends the agent for accurate statistics, logs and script execution).
  Both states are configurable per VM in the new rule *Morpheus guest agents* (OK/WARN/CRIT/UNKNOWN), so running without an agent has to be accepted deliberately. The service is discovered when the API reports at least one of the fields; **run a service discovery on the VM hosts after the update.**
- Morpheus VM: the guest agent output and the rule option *Expect connected guest agent while powered on* (`expect_guest_agent`) are removed from this service; existing rule values are dropped automatically when the rule is opened and ignored by the check.
- Validation: the public API default-parameter cross-check skips the shared built-in ruleset `vm_snapshots` (previously it aborted with KeyError).

## 1.3.0-b11 — 2026-12-04 (fork Gulaschcowboy/checkmk-morpheus)

- Uniform output for all Morpheus services with a data age (VM, hypervisor, cluster, hardware/sensor, multipath, platform, cloud), styled after the built-in VMware checks: current values come first in the summary; the data age is shown in days/hours/minutes and appears only in the details while it is OK. When the age reaches WARN/CRIT it moves into the summary.
- VM statistics: the value source (VM list, VM detail endpoint, cached value, value without Morpheus timestamp) is always shown in the details. On WARN/CRIT data age a short source hint is added to the summary.
- Stale data (age beyond CRIT) shows the age and "no current values" instead of outdated readings. Missing/invalid or future timestamps stay UNKNOWN as before.
- Hints such as "last valid value" or "no utilization percentage" moved from the summary to the details. Metrics and thresholds are unchanged.

## 1.3.0-b10 — 2026-12-04 (fork Gulaschcowboy/checkmk-morpheus)

- VM statistics: cached values now use the normal data age levels (900 / 1800 s) by default instead of 120 / 900 s. Morpheus refreshes VM statistics only every few minutes; in a 15-minute field test the list endpoint omitted CPU/memory/storage for some VMs for up to about 10 minutes, so the stricter defaults caused WARN for normal API gaps. Source and age stay visible in the output. Explicit *cached VM snapshot age* levels in a rule still apply and tighten the limits.
- Snapshots: the Morpheus status `complete` is treated as OK (previously WARN as an unknown status). Only the snapshot check is affected.

## 1.3.0-b9 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- VM statistics: values without a Morpheus timestamp are now kept in the metric cache together with their collection time. When the API omits CPU, memory or storage in a later run, the cached value is shown (labelled "without Morpheus timestamp … age refers to their collection time") and ages normally against the age levels. This removes the flapping UNKNOWN "Missing/invalid data timestamp". If no value and no previous sample exist, the service is UNKNOWN with an explicit message and the VM detail lookup result.
- VM storage: Morpheus `usedStorage` (guest agent, all guest filesystems) can exceed `maxStorage` (Morpheus-managed volumes only). In that case the service stays OK, shows both values and a hint, and reports no utilization percentage or percent levels. Otherwise a new metric *Storage utilization* (`morpheus_vm_storage_percent`) is written; the perfometer now uses it and stays within 0–100 %.
- VM statistics: the detail lookup status reads "detail endpoint provided no additional valid values" / "detail endpoint provided additional values" instead of "no more complete snapshot" / "more complete snapshot selected".
- Snapshots: per-VM snapshot requests run in parallel (4 workers) and respect the collection budget (5 s reserve). VMs not reached are reported as "Snapshot lookup skipped (collection budget)". The limit of 100 VMs per run is unchanged.

## 1.3.0-b8 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- Fork attribution: MKP author is now Alex Wilms; the package description and README name Pawel Wladzinski as original author and link the fork repository (https://github.com/Gulaschcowboy/checkmk-morpheus). Original copyright notices are retained (COPYRIGHT and source headers); fork copyright lines were added. No functional changes.

## 1.3.0-b7 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- Snapshot age now uses the built-in Checkmk rule *Virtual machine snapshots* (`vm_snapshots`), the same rule as the VMware snapshot check, with age levels in days/hours/minutes for the oldest and the latest snapshot. Output and graph show both ages. Without a rule, the oldest snapshot keeps the previous defaults of 7 / 30 days; the latest snapshot has no levels by default.
- The fork rule *Morpheus VM snapshot age* (`morpheus_snapshots`) is removed. Existing rules of that type no longer take effect and must be recreated as *Virtual machine snapshots* rules (note: those rules also apply to VMware hosts matching their conditions).

## 1.3.0-b6 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- VM statistics: detail lookups for powered-on VMs with missing CPU, memory or storage samples now run in parallel (4 workers, token handling serialized) and are no longer capped at ten VMs per run. They use the remaining collection budget minus a 5 s reserve; VMs not reached are reported as "lookup skipped (collection budget)". A rotation file in the agent cache orders candidates by their last attempt, so large installations get complete coverage over consecutive runs.
- VM statistics: values the API returns without a Morpheus timestamp are now used when no timestamped sample exists, but are explicitly labelled ("no Morpheus timestamp; age refers to collection time") and are never stored in the metric cache. Timestamped samples always win.
- *Collect health alarms* and *Collect license information* are now enabled by default (one request each). Rules with an explicit setting keep it; rules without the option now collect both.

## 1.3.0-b5 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- New rule option *Clouds for VM piggyback data*: all clouds (default), only these clouds, or all clouds except these. Clouds are entered by name as shown in Morpheus (case-insensitive) or by ID. Only VM piggyback data is filtered; clouds, clusters, hypervisors and datastores of all clouds stay monitored. The *Morpheus API* service shows the active filter and the number of skipped VMs, and goes WARN for names that match no visible cloud. Typical use: exclude the old cloud during a migration where the same VMs exist in two clouds.
- OAuth refresh: send `grant_type`, `client_id` and `scope=write` in the query string and only the secrets in the form body, as in the Morpheus API documentation. The previous body-only request was observed to fail with HTTP 5xx on a Morpheus 9.1 appliance while the documented form succeeded.

## 1.3.0-b4 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- Name collision error now lists every colliding name with the Morpheus VM IDs and clouds involved, so duplicates can be located without API access.

## 1.3.0-b3 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- Name mode: a VM whose name equals the source host (e.g. the Morpheus appliance VM) no longer aborts the collection. Its piggyback data only contains `morpheus_vm`, which the source host never emits, so Checkmk merges both cleanly (same pattern as the vCenter VM with the vSphere agent). Duplicate VM names are still rejected.

## 1.3.0-b2 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- OAuth: split the generic "Refresh endpoint unavailable" diagnosis into redirect, HTTP 404, HTTP 5xx, other HTTP status, TLS, timeout and connection errors. Still no raw provider text or tokens in the output.
- Name mode: the piggyback collision error now names the colliding host and says whether a VM name equals the source host or several VMs map to the same name.

## 1.3.0-b1 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- Integrate upstream PR #5 (1.3.0, automatic OAuth token renewal) on top of the fork betas 1.2.1-b1/-b2: Checkmk 3.0 support (Until Version `3.1.0`) and removal of the *Piggyback host prefix* option.
- Collector no longer accepts `--prefix`; OAuth arguments are unchanged from upstream 1.3.0.

## 1.3.0 — 2026-11-30 (upstream PR #5, not released upstream)

- Add opt-in OAuth renewal using a matching access/refresh token pair and `POST /oauth/token`; OAuth-client management and `/api/clients` are not required.
- Renew on initialization, before access-token expiry and at most daily between successful polls. On a data GET returning 401, renew and retry the GET once; never renew because of 403 or license denial.
- Persist the rolling pair on the polling site with private ownership/modes, per-session process locks, atomic updates, directory/file fsync and a recoverable pending journal. Configuration retains the bootstrap pair; rotations do not change metric/hardware cache identities.
- Coalesce competing refreshes on one site. Isolate state by appliance, client and bootstrap credentials. Preserve still-valid access on transient refresh failures, warn and retry after five minutes; fail explicitly when access is unusable.
- Add the Morpheus Authentication service with expiry, last/next refresh and provider rotation details. Preserve static-token configuration and all existing service/metric identities and thresholds.
- Use public Checkmk 2.5 password-store references for bootstrap access, refresh and optional client-secret values. Preserve the documented 2.4 argument transport and file-based CLI inputs.
- Add OAuth unit/process-lock regressions and local HTTPS-provider integration tests. Document distributed-state ownership, backup/recovery, provider rotation limits and CMC activation without a full site restart.
- Keep minimum Checkmk `2.4.0`, exclusive Until Version `2.5.0p99`, maintainer and GPL-2.0-only license.

## 1.2.1-b2 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- Remove the integration option *Piggyback host prefix* and the collector argument `--prefix`. Checkmk provides the rule **Hostname translation for piggybacked hosts** for renaming piggybacked hosts (regex, case conversion, domain stripping, explicit mappings) on the source host. ID mode keeps the identity `morpheus-vm-<server-id>`; VM name and guest hostname modes now use the Morpheus value unchanged.
- Existing rules containing the removed option still load (the stored value is ignored and dropped on the next save).
- Upgrade note: rules using name or hostname mode with a non-empty prefix change the piggyback host names. To keep the former names, add a hostname translation rule on the API source host, e.g. regex `(.*)` → `morpheus-vm-\1` (former default prefix). A rule in ID mode with a custom prefix needs `morpheus-vm-(.*)` → `<custom prefix>\1`.

## 1.2.1-b1 — 2026-12-03 (fork Gulaschcowboy/checkmk-morpheus)

- Support Checkmk 3.0: raise manifest Until Version from `2.5.0p99` to `3.1.0` (exclusive); minimum stays `2.4.0`. No plugin code changes were required — all used public APIs (`agent_based.v2`, `rulesets.v1`, `server_side_calls.v1`, `graphing.v1`) load unchanged on 2.5.0p23 and 3.0.0.
- Point `download_url` to the maintained fork.

## 1.2.0 — 2026-11-19, revised 2026-11-20

- Support the public plugin APIs of Checkmk 2.4 and 2.5. Set manifest minimum to `2.4.0` and Until Version to `2.5.0p99` (exclusive, as defined by Checkmk).
- Share operational-state mapping across appliance, cloud, VM, datastore, hypervisor, cluster, sensor and optional checks. Lifecycle, missing and unrecognized operational statuses now produce WARN; explicit failures remain CRIT.
- Recognize `maintenancing` before the API maintenance flag changes. Show maintenance derived from the flag or status and retain the raw flag in Details.
- Treat powered-off/offline hosts in completed or explicitly flagged maintenance as WARN. Preserve CRIT for unclean/fenced/unreachable/lost membership, explicit host faults and power loss before maintenance is complete or flagged.
- Carry maintenance context into cluster members and uplink availability checks. Suppress unavailable host readings instead of publishing healthy zeros.
- Show missing datastore-location status as `not reported` with WARN, except informational secondary host statuses on a positively identified local directory pool with healthy/online overall state and a healthy location baseline. Resolve typed location references to host names. Preserve type metadata when merging cloud/cluster listings; never infer locality from names. Distinguish `online: null` from an explicit offline state.
- License capacity at or below its entitlement is OK, even if allocation flags are set; usage above the finite limit is CRIT. Preserve license expiry/native alarm checks.
- Keep version 1.2.0 for this revision; expose collector build revision 2026-11-20 in Morpheus API Details and document same-version reinstallation.
- Warn for partial snapshot coverage, unknown alarm severity, absent inventory items and license limits that become unlimited. Preserve UNKNOWN for invalid measurements and unavailable API datasets.
- Keep failed multipath state critical even when counters are incomplete; suppress path metrics for offline datastores and validate counters/memory pairs before emitting usage metrics.
- Preserve existing service/host/metric/rule names, cache timestamps, graph priority and thresholds. Add no endpoint or permission requirement.
- Build deterministic MKP archives; add a package/source integrity validator and current English upgrade, status and publication guides.

## 1.1.1 — compatibility package

- Site compatibility update: extend the package version bound to permit Checkmk 2.5 sites. No monitoring logic change from 1.1.0. Superseded by the explicit bounds and two-version API validation in 1.2.0.

## 1.1.0 — 2026-11-09

- Public feature release consolidating the changes from 1.0.5 through 1.0.8.
- Add per-VM power checks with configurable expected states, power and snapshot overviews, and opt-in infrastructure and VM checks.

## 1.0.8 — 2026-11-09

- Add a power service for each VM on the API source host with configurable expected state.

## 1.0.7 — 2026-11-09

- Add a VM power overview and a snapshot overview to the API source host.
- Show snapshot counts only for the configured inventory scope and mark incomplete coverage explicitly.

## 1.0.6 — 2026-11-05

- Add opt-in snapshot count, oldest-known age and API size checks; API errors do not become healthy zero counts.
- Add opt-in volume inventory checks with optical-media filtering. API usedStorage is informational and does not assert guest filesystem fullness or measurement freshness.
- Add opt-in virtual-switch and per-host uplink configuration sync checks. Do not interpret interface active or config sync as physical NIC/LACP health.
- Add opt-in appliance/account-wide alarms and ID-matched VM alarm summaries, filtering acknowledged, closed and inactive records.
- Add opt-in license expiration and finite-capacity checks. Null limits are unlimited; zero limits remain enforced. Compute percentage from used/max, not the provider percentUsed scale.
- Keep mandatory VM inventory when optional endpoints fail, with an explicit Extended API collection service.
- Treat zero used RAM without a connected/reported guest-agent heartbeat as unverified.
- Add read-only API audit and one-minute VM statistics phase sampling tools. Existing metric timestamps/age limits are not changed to hide upstream missing data.
- Local validation: 124 unit tests, public Checkmk 2.4 API checks and archive/source/privacy verification. Live exact-archive acceptance remains required.

## 1.0.5 — 2026-11-02

- Treat explicit failed cluster membership, including unclean/fenced/unreachable/lost, as CRIT; an unknown host power state no longer hides a known host failure.
- Suppress CPU, RAM and hardware readings for unavailable hypervisors instead of displaying healthy zero values or old sensors.
- Retain CPU, RAM, storage and disk IO independently with their original timestamps; complementary list/detail groups never share fabricated timestamps.
- Read legacy VM caches and migrate to per-group schema 2; retain capacity-change and power-off protections.
- Add conditional VM Disk IO discovery with API-reported read/write IOPS and a primary graph.
- Add online/total member metrics to the existing cluster State service, without claiming quorum validation.
- Clarify datastore multipath scope and document remaining API coverage gaps.
- No existing host/service/metric identities or age thresholds are changed. New Disk IO items require service discovery.
- Local validation: 85 unit tests and public Checkmk 2.4 API checks; exact-archive validation on a live site is still required.

## 1.0.4 — 2026-10-30

- Prepare an English README, public installation/configuration instructions, contribution and security guidance, and publication materials.
- Publish this release under GPL-2.0-only; include the license text inside the installed MKP and license/maintainer headers in project sources.
- Keep monitoring behavior from 1.0.3. No new service names or metrics are introduced by 1.0.4.
- Add an optional HTTPS project URL argument to the builder and write build output to the project's `dist/` directory.
- Further anonymize sample datastore names. No live customer configuration is included.
- Local validation: 67 unit tests and public Checkmk 2.4 API/graph checks. Target-site validation of the exact release remains required.

## 1.0.3 — 2026-10-30

- Use readable infrastructure and cloud service names, without IDs for unique objects.
- Qualify duplicates by cloud and then by IDs when needed.
- Keep object IDs in service details.
- Upgrade note: infrastructure/cloud service items changed. Discover replacement services, review vanished services, and update rules that match old names/IDs. Existing history is not automatically moved to new names.

## 1.0.2 — 2026-10-29

- Retain timestamped last-complete VM snapshots across incomplete API samples; warn at 120 seconds and become critical at 900 seconds by default.
- Preserve original timestamps; reject reuse after capacity changes and clear snapshots after observed power-off.
- Add primary graphs, named metrics, accurate units and Perf-O-Meters across VM, infrastructure and appliance checks.
- Preserve existing metric names and RRD scales; convert MiB to bytes in graph expressions only.

## 1.0.1 — 2026-10-29

- Accept API CPU readings above 100% without normalization or clamping.
- Allow VM CPU thresholds above 100.
- Try bounded per-VM detail lookups when listing statistics are incomplete.

## 1.0.0 — 2026-10-29

- Set the public package title and maintainer metadata.
- Preserve monitoring logic from 0.2.2.

## 0.2.2 — 2026-10-29

- Add detail and timestamp-preserving hardware-cache fallbacks.

## 0.2.1 — 2026-10-29

- Treat cluster `syncing` as a transitional state while retaining freshness/member checks.

## 0.2.0 — 2026-10-29

- Add datastores, multipath, hypervisors, clusters, hardware summaries and optional sensors.

## 0.1.0 — 2026-10-29

- Initial appliance/cloud checks and VM piggyback integration.
