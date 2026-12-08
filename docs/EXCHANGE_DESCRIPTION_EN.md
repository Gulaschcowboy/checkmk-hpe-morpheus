# HPE Morpheus Monitoring

Monitors HPE Morpheus (including HVM) through its REST API on Checkmk 2.4, 2.5 and 3.0. Data collection is read-only.

Independently maintained fork by Alex Wilms of the plugin originally written by Pawel Wladzinski. Documentation and issues: https://github.com/Gulaschcowboy/checkmk-hpe-morpheus

## Features

- **Appliance**: health, version, CPU, JVM heap, database, storage, Elasticsearch, RabbitMQ.
- **Infrastructure**: cloud sync, datastores (capacity, state, multipath), hypervisors (CPU, RAM, power, maintenance), clusters, hardware sensors.
- **VMs via piggyback**: state, power, CPU with number of virtual CPUs, RAM, storage, disk IOPS, guest agents (QEMU and Morpheus agent), optionally limited to selected clouds.
- **Snapshots**: age levels from the standard rule *Virtual machine snapshots*, the same rule as for VMware.
- **Health alarms and license** expiration and capacity.
- **Automatic OAuth token renewal** with a dedicated *Morpheus Authentication* service.
- VMware-style output, metrics, graphs and Perf-O-Meters.

## What's new in 1.4.1

- Security fix: on Checkmk 2.4, API token and OAuth secrets were visible in the process list of the special agent. They are now passed as password store references on all supported versions. No rule changes needed.

## What's new in 1.4.0

First release of this fork, based on upstream 1.3.0:

- Checkmk 3.0 support.
- Fixed OAuth token renewal (HTTP 5xx on Morpheus 9.1) with clear error diagnosis.
- Cloud filter for VM piggyback data (useful during migrations).
- More complete VM statistics; short API gaps no longer cause UNKNOWN states.
- VM status messages (e.g. "Host Unable to reach Appliance Url") are WARN by default.
- New service *Morpheus Guest Agents* per VM.
- VM CPU shows the number of virtual CPUs.
- Snapshot age via the standard rule *Virtual machine snapshots*.
- The option *Piggyback host prefix* is removed; use *Hostname translation for piggybacked hosts*.
- Health alarm and license collection are enabled by default.

### Upgrade notes

- Rules of the former rule *Morpheus VM snapshot age* no longer apply; recreate them as *Virtual machine snapshots*.
- If a piggyback host prefix was set, add a hostname translation rule (e.g. `(.*)` → `morpheus-vm-\1`) to keep the old host names.
- Existing static-token rules keep working.

## Setup

1. Install and enable the MKP on the relevant sites.
2. Store a Morpheus API token in the Checkmk Password store.
3. Create the special agent rule **HPE Morpheus** for the API source host.
4. Discover services and activate changes. VM hosts receive piggyback data and can be created manually or through Dynamic host management.

TLS verification is enabled by default. Optional collections must be enabled explicitly.

## Good to know

- VM storage is reported by the Morpheus API; it does not replace filesystem checks. Use a guest OS agent for C:, D: or mount points.
- VM CPU keeps the provider scale and can exceed 100%.
- Maintenance states are WARN, explicit failures CRIT, missing API data UNKNOWN.

**Maintainer:** Alex Wilms  
**Original author:** Pawel Wladzinski  
**License:** GPL-2.0-only

Independent community integration; not an official HPE or Checkmk product.
