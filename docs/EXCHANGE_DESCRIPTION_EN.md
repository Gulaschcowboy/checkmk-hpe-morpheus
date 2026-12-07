# HPE Morpheus Monitoring

HPE Morpheus REST API monitoring for Checkmk 2.4, 2.5 and 3.0. Resource collection is read-only; optional OAuth renewal uses the authentication endpoint.

This is an independently maintained fork by Alex Wilms of the plugin originally written by Pawel Wladzinski. Source, documentation and issues: https://github.com/Gulaschcowboy/checkmk-hpe-morpheus

## Features

- Appliance health/version, CPU, JVM heap, database connections, storage, threads, Elasticsearch and RabbitMQ.
- Cloud synchronization; datastores with capacity, location state and datastore-level multipath counters.
- Hypervisor CPU/RAM, power, maintenance and membership; cluster state, inventory member counts, reported HA configuration and worker metrics.
- Hardware summaries and optional individual sensors.
- VM state, power, guest agents, CPU/RAM, API storage and conditional disk IOPS through piggyback, optionally limited to selected clouds. RAM of VMs without the Morpheus agent is shown but not evaluated, because Morpheus then only reports a hypervisor-side value.
- VM power overview with named VM lists and individual source-host power checks with optional expected-ON/OFF rules.
- Health alarms and license expiration/capacity (enabled by default).
- Optional snapshots with age levels from the standard Checkmk rule *Virtual machine snapshots* (same rule as the VMware snapshot check), scoped snapshot overview, API volumes and virtual-switch/uplink configuration.
- Readable metric units, primary utilization/capacity graphs and Perf-O-Meters.
- Optional automatic OAuth token renewal and a dedicated Morpheus Authentication service.

## What's new in 1.4.0

1.4.0 is the first release of this fork. It is based on upstream 1.3.0 (automatic OAuth renewal) and adds:


- **Checkmk 3.0 support** (Until Version 3.1.0, exclusive); minimum stays 2.4.0.
- **Automatic OAuth renewal** (from upstream 1.3.0, with fixes): configure a matching access/refresh token pair in the Checkmk Password store and enable renewal in the HPE Morpheus rule. The polling site renews before access expiry and at least daily, stores the rotated pair privately and reports failures in the Morpheus Authentication service with a specific diagnosis (redirect, HTTP 404/5xx, TLS, timeout, connection). The refresh request follows the documented Morpheus form, which fixes HTTP 5xx responses seen on Morpheus 9.1 appliances.
- **Cloud filter for VM piggyback data**: all clouds, only selected clouds, or all except selected clouds (by name or ID). Infrastructure of all clouds stays monitored; useful during migrations where the same VMs exist in two clouds.
- **More complete VM statistics**: missing CPU, memory and storage samples are looked up in parallel within the collection budget, with rotation so large installations get full coverage over consecutive runs. Values without a Morpheus timestamp are used only as a labelled fallback; they are cached with their collection time so short API gaps no longer cause UNKNOWN states. Cached values age against the normal data age levels; source and age stay visible.
- **VMware-style output**: all Morpheus services show current values first; the data age (days/hours/minutes) stays in the details while OK and moves into the summary only on WARN/CRIT, together with a short hint on the value source.
- **VM status messages**: a Morpheus status message on an otherwise healthy VM (e.g. "Host Unable to reach Appliance Url") is shown separately and is WARN by default; the state is configurable in the rule *Morpheus VM*.
- **Guest agents**: one service *Morpheus Guest Agents* per VM checks the QEMU guest agent (connected while powered on) and the Morpheus agent (installed, with version). Both are WARN by default if missing and configurable in the rule *Morpheus guest agents*.
- **VM CPU**: the summary shows the configured number of virtual CPUs next to the usage, like the VMware check.
- **Snapshot status**: snapshots reported as `complete` are OK.
- **VM storage**: when the guest-reported usage (all guest filesystems) exceeds the Morpheus-managed capacity, the service shows both values with a hint instead of an implausible percentage. A new storage utilization metric drives the perfometer.
- **Faster snapshot collection**: per-VM snapshot requests run in parallel within the collection budget.
- **Snapshot age** now uses the standard rule *Virtual machine snapshots* with levels in days/hours/minutes for the oldest and the latest snapshot; output and graph show both ages. Without a rule the oldest snapshot keeps 7 / 30 days.
- **Piggyback naming**: the *Piggyback host prefix* option is removed; use the Checkmk rule *Hostname translation for piggybacked hosts* instead. A VM named like the API source host (e.g. the Morpheus appliance VM) no longer aborts collection; real name collisions are reported with VM IDs and clouds.
- Health alarm and license collection are enabled by default.

### Upgrade notes

- Rules of the removed fork rule *Morpheus VM snapshot age* no longer take effect; recreate them as *Virtual machine snapshots* rules (these also apply to VMware hosts matching their conditions).
- Name/hostname mode with a former non-empty prefix changes piggyback host names; add a hostname translation rule, e.g. `(.*)` → `morpheus-vm-\1`, to keep the old names.
- Existing static-token rules remain supported. Use a separate token pair for each independent polling site; revoked or expired refresh tokens still require a new pair.

## Operational status policy

Maintenance, `maintenancing` and incomplete operational states produce WARN. Missing secondary host-location statuses on a positively identified healthy/online local directory pool with a healthy baseline are informational; shared or unclassified storage retains WARN for missing status. Host names are shown where typed references can be resolved. License use at its entitlement, such as 8/8, is valid and OK; exceeding the finite limit is CRIT. Explicit failures, unclean/fenced membership and unplanned host outages remain CRIT. Completed/flagged maintenance can identify a planned offline host without publishing healthy zero resource readings. Invalid measurements and unavailable API datasets remain UNKNOWN.

## Compatibility and configuration

Manifest minimum: **2.4.0**. Until Version: **3.1.0**, an exclusive upper boundary in Checkmk. The plugin uses only public plugin APIs (`agent_based.v2`, `rulesets.v1`, `server_side_calls.v1`, `graphing.v1`); the fork is tested on Checkmk **2.5** and **3.0**. The Morpheus deployment evidence is API **9.1 with HVM**; provider field availability varies.

Install and enable the MKP on relevant central/remote sites. Store a token in Checkmk's Password store, configure the **HPE Morpheus** special-agent rule for an API source host, discover services and activate changes. VM hosts consume piggyback data and may be created manually or through a Dynamic host management connection.

Connection fields have no customer defaults. TLS verification is enabled by default. Optional collections must be explicitly enabled and can require additional read access.

## Interpretation

API storage and volumes are not guest filesystem fullness checks; use a guest OS agent for C:, D: or mount points. VM CPU preserves the provider scale, which can exceed 100%. Independent metric caches retain original timestamps and cannot recover samples the API never returns. Cluster member counts do not prove quorum, datastore multipath does not verify every host path, and virtual-switch sync does not prove physical NIC/LACP health. Alarm/license summaries are appliance/account-wide.

**Maintainer:** Alex Wilms  
**Original author:** Pawel Wladzinski  
**License:** GPL-2.0-only  
**Source, documentation and issues:** https://github.com/Gulaschcowboy/checkmk-hpe-morpheus

Independent community integration; not an official HPE or Checkmk product.
