# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Pawel Wladzinski <pawel.wladzinski@vayana.pl>
# Copyright (c) 2026 Alex Wilms (fork, modified; https://github.com/Gulaschcowboy/checkmk-hpe-morpheus)
"""Infrastructure checks on the Morpheus API source host; VM piggyback unchanged."""
import json
import math
import re
from datetime import datetime, timezone
from cmk.agent_based.v2 import AgentSection, CheckPlugin, Service, Result, State, Metric, check_levels, render
from cmk_addons.plugins.morpheus.lib.status import (
    host_blocked, host_status_state, in_maintenance, membership_state,
    operational_state, planned_offline, power_state, status_text,
)


def parse(string_table):
    return json.loads(''.join(row[0] for row in string_table if row))

agent_section_morpheus_infrastructure = AgentSection(name='morpheus_infrastructure', parse_function=parse)


def num(v):
    return isinstance(v, (float, int)) and not isinstance(v, bool) and math.isfinite(v)


def item_name(o):
    return str(o.get('service_item') or o.get('name') or ('ID ' + str(o['id'])))


def object_identity(o):
    return Result(state=State.OK, notice='Morpheus object ID: ' + str(o['id']) + '; cloud ID: ' + str(o.get('zone', {}).get('id', 'not applicable')))


def find(section, key, item):
    return next((o for o in section.get(key, []) if item_name(o) == item), None)


def state(status):
    return operational_state(status)


def member_state(status):
    return operational_state(status)


def hypervisor_blocked(host):
    return host_blocked(host)


def unavailable_result(blocked):
    return Result(state=blocked[0], summary='Hypervisor unavailable or availability unconfirmed; readings not evaluated; ' + blocked[1])


def age(value):
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is None: return None
        return (datetime.now(timezone.utc) - stamp).total_seconds()
    except (ValueError, TypeError, AttributeError): return None


def age_results(timestamp, params, known_failure=False):
    elapsed = age(timestamp)
    if elapsed is None or elapsed < -300:
        yield Result(state=State.WARN if known_failure else State.UNKNOWN, summary='Missing/invalid/future source timestamp')
        return
    warn, crit = params.get('age_warn', 900), params.get('age_crit', 1800)
    # Like the built-in VMware checks: the age is a detail while OK and joins the summary on WARN/CRIT.
    yield from check_levels(max(0, elapsed), levels_upper=('fixed', (warn, crit)), metric_name='morpheus_data_age',
                            label='Data age', render_func=render.timespan, notice_only=True)


def with_age(values, timestamp, params):
    """Current values first, data age last; stale data shows the age and no values at all."""
    if not fresh(timestamp, params):
        yield from age_results(timestamp, params)
        if age(timestamp) is not None and age(timestamp) >= -300:
            yield Result(state=State.OK, summary='no current values')
        return
    yield from values
    yield from age_results(timestamp, params)


def fresh(timestamp, params):
    elapsed = age(timestamp)
    return elapsed is not None and -300 <= elapsed < params.get('age_crit', 1800)


def usage(value, metric, label, params, default_warn=90, default_crit=95):
    if not num(value) or not 0 <= value <= 100:
        yield Result(state=State.UNKNOWN, summary=label + ': missing or invalid value')
        return
    warn, crit = params.get('warn', default_warn), params.get('crit', default_crit)
    yield from check_levels(value, levels_upper=('fixed', (warn, crit)), metric_name=metric, label=label,
                            render_func=render.percent, boundaries=(0, 100))


def discover_collection(section):
    yield Service()


def check_collection(section):
    errors = section.get('errors', [])
    yield Result(state=State.CRIT if errors else State.OK,
        summary=f"{len(section.get('datastores', []))} datastores, {len(section.get('hypervisors', []))} hypervisors, {len(section.get('clusters', []))} clusters" + ('; ' + '; '.join(errors) if errors else ''))

check_plugin_morpheus_infra_collection = CheckPlugin(name='morpheus_infra_collection',
    sections=['morpheus_infrastructure'], service_name='Morpheus Infrastructure collection',
    discovery_function=discover_collection, check_function=check_collection)


def discover_datastores(section):
    for ds in section.get('datastores', []): yield Service(item=item_name(ds))


def datastore_scope(ds):
    """Classify storage from API types, never from customer-chosen names."""
    datatype = ds.get('datastoreType') or {}
    values = (ds.get('type'), datatype.get('code'), datatype.get('name'))
    types = {re.sub(r'[^a-z0-9]', '', str(value or '').lower()) for value in values}
    external = str(ds.get('externalType') or '').strip().lower()
    # Shared evidence wins over a generic directory-pool label. GFS2 can
    # itself be exposed as a directory-backed libvirt pool.
    shared = {'cluster', 'nfs', 'nfspool', 'nfsdatastore', 'vmfs', 'rbd',
              'gfs2poolglobalfilesystem2', 'hpeclustereddatastoresharedlun'}
    paths = ds.get('multipath') or {}
    has_paths = any(num(paths.get(key)) and paths[key] > 0
                    for key in ('multipathPaths', 'multipathActive', 'multipathFailed'))
    path_status = str(paths.get('multipathState') or '').strip().lower()
    if (types & shared or any('gfs2' in value or 'nfs' in value for value in types)
            or external in ('netfs', 'nfs', 'rbd', 'dir:gfs2', 'gfs2')
            or has_paths or path_status in ('active', 'failed', 'error', 'degraded')):
        return 'shared'
    if types & {'directorypool', 'directorydatastore', 'directorydatastorelocal'}:
        return 'local'
    return 'unclassified'


def location_label(location, section):
    reference = str(location.get('refType') or '').strip()
    identity = str(location.get('refId', 'not reported'))
    if reference.lower() in ('computeserver', 'server'):
        host = next((host for host in section.get('hypervisors', [])
                     if str(host.get('id')) == identity), None)
        if host and host.get('name'):
            return f"Host {host['name']} (ID {identity})"
        return 'Host ID ' + identity
    return 'Location ' + identity + (f' ({reference})' if reference else '')


def check_datastore_state(item, section):
    ds = find(section, 'datastores', item)
    if ds is None:
        yield Result(state=State.WARN, summary='Datastore absent from current inventory'); return
    yield object_identity(ds)
    yield Result(state=State.OK, summary='Cloud: ' + str(ds.get('zone', {}).get('name')))
    online = ds.get('online')
    yield Result(state=State.OK if online is True else State.CRIT if online is False else State.WARN,
                 summary='Online: ' + status_text(online))
    if ds.get('active') is False: yield Result(state=State.WARN, summary='Datastore inactive')
    yield Result(state=state(ds.get('status')), summary='Status: ' + status_text(ds.get('status')))
    maintenance = ds.get('maintenanceStatus')
    if maintenance is not None:
        yield Result(state=state(maintenance), summary='Maintenance: ' + str(maintenance))
    if ds.get('statusMessage'):
        yield Result(state=State.OK, summary=str(ds['statusMessage']).replace('\n', ' ')[:300])
    locations = ds.get('locations') or []
    scope = datastore_scope(ds)
    yield Result(state=State.OK, notice='Datastore location policy: ' + scope
                 + '; type: ' + status_text(ds.get('type'))
                 + '; external type: ' + status_text(ds.get('externalType')))
    optional_missing = (scope == 'local' and online is True
                        and state(ds.get('status')) == State.OK
                        and any(state(loc.get('status')) == State.OK for loc in locations))
    for loc in locations:
        status = loc.get('status')
        label = location_label(loc, section)
        message = str(loc.get('statusMessage') or '').replace('\n', ' ')[:300]
        if (optional_missing and (status is None or isinstance(status, str) and not status.strip())
                and str(loc.get('refType') or '').strip().lower() in ('computeserver', 'server')
                and not message):
            yield Result(state=State.OK, notice=label + ': status not reported; '
                         'additional local directory-pool location is informational, host access not verified')
        else:
            yield Result(state=state(status), summary=label + ': ' + status_text(status)
                         + ('; ' + message if message else ''))


def check_datastore_usage(item, params, section):
    ds = find(section, 'datastores', item)
    if ds is None:
        yield Result(state=State.WARN, summary='Datastore absent from current inventory'); return
    yield object_identity(ds)
    if ds.get('online') is False:
        yield Result(state=State.CRIT, summary='Datastore offline; capacity unavailable'); return
    yield from with_age(datastore_usage_values(ds, params), ds.get('sync_timestamp'), params)


def datastore_usage_values(ds, params):
    total, free = ds.get('storageSize'), ds.get('freeSpace')
    if not num(total) or total <= 0 or not num(free) or free < 0 or free > total:
        yield Result(state=State.UNKNOWN, summary='Missing or inconsistent capacity/free space; no fabricated usage percentage')
        if num(free) and free >= 0: yield Metric('morpheus_datastore_free_bytes', free)
        return
    used = total - free
    yield from usage(100 * used / total, 'morpheus_datastore_used_percent', 'Used', params, 80, 90)
    yield Result(state=State.OK, summary=f'{used / 2**30:.2f} GiB of {total / 2**30:.2f} GiB, free: {free / 2**30:.2f} GiB')
    yield Result(state=State.OK, notice=f'Capacity source: {ds.get("capacity_source")}')
    for metric, value in [('used', used), ('free', free), ('size', total)]:
        yield Metric('morpheus_datastore_' + metric + '_bytes', value)


def discover_multipath(section):
    for ds in section.get('datastores', []):
        if ds.get('multipath'): yield Service(item=item_name(ds))


def check_multipath(item, params, section):
    ds = find(section, 'datastores', item)
    if ds is None:
        yield Result(state=State.WARN, summary='Datastore absent from inventory'); return
    yield object_identity(ds)
    yield Result(state=State.OK, notice='Datastore-level API counters; not a per-hypervisor path verification')
    if ds.get('online') is False:
        yield Result(state=State.CRIT, summary='Datastore offline; multipath readings not evaluated'); return
    yield from with_age(multipath_values(ds, params), ds.get('sync_timestamp'), params)


def multipath_values(ds, params):
    p = ds.get('multipath', {})
    path_status = state(p.get('multipathState'))
    failed_state = path_status == State.CRIT
    if failed_state:
        yield Result(state=State.CRIT, summary='Multipath state: ' + status_text(p.get('multipathState')))
    paths, active, failed = p.get('multipathPaths'), p.get('multipathActive'), p.get('multipathFailed')
    if not all(num(v) and v >= 0 and int(v) == v for v in (paths, active, failed)) or active > paths or failed > paths or active + failed > paths:
        yield Result(state=State.WARN if failed_state else State.UNKNOWN, summary='Missing/inconsistent multipath counters'); return
    minimum = params.get('min_paths', 2)
    s = State.CRIT if active == 0 else State.WARN if failed > 0 or active < paths or active < minimum else State.OK
    yield Result(state=s, summary=f'Active: {active}/{paths}, failed: {failed}')
    yield Result(state=State.OK, notice=f'Minimum active paths: {minimum}; API state: {p.get("multipathState", "unknown")}')
    if path_status == State.WARN:
        yield Result(state=State.WARN, summary='Multipath state: ' + status_text(p.get('multipathState')))
    for metric, value in [('active', active), ('failed', failed), ('paths', paths)]:
        yield Metric('morpheus_multipath_' + metric, value)


def discover_hypervisors(section):
    for h in section.get('hypervisors', []): yield Service(item=item_name(h))


def check_hypervisor_state(item, section):
    h = find(section, 'hypervisors', item)
    if h is None:
        yield Result(state=State.WARN, summary='Hypervisor absent from current inventory'); return
    yield object_identity(h)
    yield Result(state=host_status_state(h), summary='Status: ' + status_text(h.get('status')))
    power = power_state(h.get('powerState'))
    severity = State.OK if power == 'on' else State.WARN if power != 'off' or planned_offline(h) else State.CRIT
    yield Result(state=severity, summary='Power: ' + status_text(h.get('powerState')))
    maintenance = in_maintenance(h)
    yield Result(state=State.WARN if maintenance else State.OK,
                 summary='Maintenance: ' + str(maintenance))
    yield Result(state=State.OK, notice='API maintenanceMode: ' + status_text(h.get('maintenanceMode')))
    if h.get('serverGroupMemberStatus') is not None:
        membership = h['serverGroupMemberStatus']
        severity = membership_state(h)
        yield Result(state=severity, summary='Membership: ' + status_text(membership))

    yield Result(state=State.OK, summary=f"Cloud: {h.get('zone', {}).get('name')}; {h.get('maxCores')} cores; {h.get('platform')} {h.get('platformVersion')}")


def check_hypervisor_cpu(item, params, section):
    yield from hypervisor_metric(item, params, section, 'CPU')


def check_hypervisor_memory(item, params, section):
    yield from hypervisor_metric(item, params, section, 'Memory')


def hypervisor_metric(item, params, section, kind):
    h = find(section, 'hypervisors', item)
    if h is None:
        yield Result(state=State.WARN, summary='Hypervisor absent from current inventory'); return
    yield object_identity(h)
    if blocked := hypervisor_blocked(h):
        yield unavailable_result(blocked); return
    stats = h.get('stats', {})
    yield from with_age(hypervisor_values(stats, params, kind), stats.get('ts'), params)


def hypervisor_values(stats, params, kind):
    if kind == 'CPU':
        yield from usage(stats.get('cpuUsage'), 'morpheus_hypervisor_cpu', 'Usage', params)
    else:
        used, total = stats.get('usedMemory'), stats.get('maxMemory')
        if not num(used) or not num(total) or used < 0 or total <= 0 or used > total:
            yield Result(state=State.UNKNOWN, summary='Missing/invalid memory data'); return
        yield from usage(100 * used / total, 'morpheus_hypervisor_memory', 'Used', params)
        yield Result(state=State.OK, summary=f'{used / 2**30:.2f} GiB of {total / 2**30:.2f} GiB')
        yield Metric('morpheus_hypervisor_memory_used_bytes', used)
        yield Metric('morpheus_hypervisor_memory_size_bytes', total)


def discover_hardware(section):
    for h in section.get('hypervisors', []):
        if h.get('hardware_summary', {}).get('count', 0): yield Service(item=item_name(h))


def check_hardware(item, params, section):
    h = find(section, 'hypervisors', item)
    if h is None:
        yield Result(state=State.WARN, summary='Hypervisor absent from current inventory'); return
    yield object_identity(h)
    if blocked := hypervisor_blocked(h):
        yield unavailable_result(blocked); return
    timestamp = h.get('hardware_timestamp') or h.get('stats', {}).get('ts')
    source = h.get('hardware_source', 'list')
    yield from with_age(hardware_values(h), timestamp, params)
    yield Result(state=State.OK, notice='Hardware source: ' + ('last valid snapshot (current API omitted sensors)' if source == 'cache' else source))


def hardware_values(h):
    hw = h.get('hardware_summary', {})
    if not hw.get('count'):
        yield Result(state=State.WARN, summary='Hardware sensors no longer reported'); return
    problems = hw.get('problems', [])
    yield Result(state=State.OK, summary=f"{hw.get('count')} sensors, {hw.get('unavailable')} not available, {len(problems)} non-OK")
    if hw.get('unavailable', 0) >= hw['count']:
        yield Result(state=State.WARN, summary='All hardware sensor readings are unavailable')
    for sensor in problems:
        yield Result(state=state(sensor.get('status')), summary=f"{sensor.get('name')}: {sensor.get('status')} {sensor.get('reading', '')}"[:300])
    yield Metric('morpheus_hardware_problems', len(problems))


def discover_sensors(section):
    for h in section.get('hypervisors', []):
        for sensor in h.get('sensors', []):
            yield Service(item=item_name(h) + ' / ' + str(sensor.get('name')))


def check_sensor(item, params, section):
    for h in section.get('hypervisors', []):
        for sensor in h.get('sensors', []):
            if item_name(h) + ' / ' + str(sensor.get('name')) != item: continue
            yield object_identity(h)
            if blocked := hypervisor_blocked(h):
                yield unavailable_result(blocked); return
            timestamp = h.get('hardware_timestamp') or h.get('stats', {}).get('ts')
            yield from with_age(sensor_values(sensor), timestamp, params)
            if h.get('hardware_source') == 'cache':
                yield Result(state=State.OK, notice='Last valid snapshot; current API omitted sensors')
            return
    yield Result(state=State.WARN, summary='Sensor absent from current response')


def sensor_values(sensor):
    reading = str(sensor.get('reading', ''))
    yield Result(state=state(sensor.get('status')), summary=str(sensor.get('status')) + ': ' + reading)
    match = re.fullmatch(r'(-?\d+(?:\.\d+)?)\s+(degrees C|RPM|Watts|Volts|percent)', reading)
    if match:
        metric = {'degrees C': 'temperature', 'RPM': 'rpm', 'Watts': 'watts', 'Volts': 'volts', 'percent': 'percent'}[match[2]]
        yield Metric('morpheus_sensor_' + metric, float(match[1]))


def discover_clusters(section):
    for c in section.get('clusters', []): yield Service(item=item_name(c))


def check_cluster(item, params, section):
    c = find(section, 'clusters', item)
    if c is None:
        yield Result(state=State.WARN, summary='Cluster absent from current inventory'); return
    yield object_identity(c)
    cluster_status = str(c.get('status') or 'unknown').lower()
    # A normal inventory refresh must not flap the cluster service. The
    # existing lastSync age and member checks remain independent safeguards.
    yield Result(state=State.OK if cluster_status == 'syncing' else state(cluster_status),
                 summary='Status: ' + cluster_status)
    has_failure = state(cluster_status) == State.CRIT or any(
        membership_state(member) == State.CRIT
        for member in c.get('members', [])
    ) or (params.get('expect_ha') and c.get('ha_enabled') is not True)
    yield Result(state=State.OK, summary=f"{len(c.get('members', []))} members; HA enabled: {c.get('ha_enabled', 'not reported')}")
    members = c.get('members', [])
    if not members:
        yield Result(state=State.WARN, summary='No cluster members reported')
    for member in members:
        yield Result(state=membership_state(member), summary=f"{member.get('name')}: {status_text(member.get('serverGroupMemberStatus'))}")
    if members and fresh(c.get('lastSync'), params):
        online = sum(str(m.get('serverGroupMemberStatus') or '').lower() == 'online' for m in members)
        yield Result(state=State.OK, summary=f'Online members: {online}/{len(members)} (inventory, not quorum)')
        yield Metric('morpheus_cluster_members_online', online)
        yield Metric('morpheus_cluster_members_total', len(members))
    if params.get('expect_ha') and c.get('ha_enabled') is not True:
        yield Result(state=State.CRIT, summary='HA expected but not enabled/reported')
    yield from age_results(c.get('lastSync'), params, known_failure=has_failure)


def check_cluster_cpu(item, params, section):
    yield from cluster_metric(item, params, section, 'CPU')


def check_cluster_memory(item, params, section):
    yield from cluster_metric(item, params, section, 'Memory')


def cluster_metric(item, params, section, kind):
    c = find(section, 'clusters', item)
    if c is None:
        yield Result(state=State.WARN, summary='Cluster absent from inventory'); return
    yield object_identity(c)
    yield from with_age(cluster_values(c.get('stats', {}), params, kind), c.get('lastSync'), params)


def cluster_values(stats, params, kind):
    if kind == 'CPU':
        yield from usage(stats.get('cpuUsageAvg'), 'morpheus_cluster_cpu_avg', 'Usage (worker average)', params)
    else:
        used, total = stats.get('usedMemory'), stats.get('maxMemory')
        if not num(used) or not num(total) or used < 0 or total <= 0 or used > total:
            yield Result(state=State.UNKNOWN, summary='Missing/invalid workerStats memory data'); return
        yield from usage(100 * used / total, 'morpheus_cluster_memory', 'Used (workerStats)', params)
        yield Result(state=State.OK, summary=f'{used / 2**30:.2f} GiB of {total / 2**30:.2f} GiB')
        yield Metric('morpheus_cluster_memory_used_bytes', used)
        yield Metric('morpheus_cluster_memory_size_bytes', total)
        if num(stats.get('reservedMemory')):
            yield Metric('morpheus_cluster_memory_reserved_bytes', stats['reservedMemory'])


SECTIONS = ['morpheus_infrastructure']
DEFAULTS = {'warn': 90.0, 'crit': 95.0, 'age_warn': 900, 'age_crit': 1800}
check_plugin_morpheus_datastore_state = CheckPlugin(name='morpheus_datastore_state', sections=SECTIONS, service_name='Morpheus Datastore %s State', discovery_function=discover_datastores, check_function=check_datastore_state)
check_plugin_morpheus_datastore_usage = CheckPlugin(name='morpheus_datastore_usage', sections=SECTIONS, service_name='Morpheus Datastore %s Usage', discovery_function=discover_datastores, check_function=check_datastore_usage, check_ruleset_name='morpheus_datastore_usage', check_default_parameters={**DEFAULTS, 'warn': 80.0, 'crit': 90.0})
check_plugin_morpheus_multipath = CheckPlugin(name='morpheus_multipath', sections=SECTIONS, service_name='Morpheus Datastore %s Multipath', discovery_function=discover_multipath, check_function=check_multipath, check_ruleset_name='morpheus_multipath', check_default_parameters={'age_warn': 900, 'age_crit': 1800, 'min_paths': 2})
check_plugin_morpheus_hypervisor_state = CheckPlugin(name='morpheus_hypervisor_state', sections=SECTIONS, service_name='Morpheus Hypervisor %s State', discovery_function=discover_hypervisors, check_function=check_hypervisor_state)
check_plugin_morpheus_hypervisor_cpu = CheckPlugin(name='morpheus_hypervisor_cpu', sections=SECTIONS, service_name='Morpheus Hypervisor %s CPU', discovery_function=discover_hypervisors, check_function=check_hypervisor_cpu, check_ruleset_name='morpheus_infra_metrics', check_default_parameters=DEFAULTS)
check_plugin_morpheus_hypervisor_memory = CheckPlugin(name='morpheus_hypervisor_memory', sections=SECTIONS, service_name='Morpheus Hypervisor %s Memory', discovery_function=discover_hypervisors, check_function=check_hypervisor_memory, check_ruleset_name='morpheus_infra_metrics', check_default_parameters=DEFAULTS)
check_plugin_morpheus_hardware = CheckPlugin(name='morpheus_hardware', sections=SECTIONS, service_name='Morpheus Hardware %s', discovery_function=discover_hardware, check_function=check_hardware, check_ruleset_name='morpheus_hardware', check_default_parameters={'age_warn': 120, 'age_crit': 900})
check_plugin_morpheus_sensor = CheckPlugin(name='morpheus_sensor', sections=SECTIONS, service_name='Morpheus Sensor %s', discovery_function=discover_sensors, check_function=check_sensor, check_ruleset_name='morpheus_hardware', check_default_parameters={'age_warn': 120, 'age_crit': 900})
check_plugin_morpheus_cluster_state = CheckPlugin(name='morpheus_cluster_state', sections=SECTIONS, service_name='Morpheus Cluster %s State', discovery_function=discover_clusters, check_function=check_cluster, check_ruleset_name='morpheus_cluster_state', check_default_parameters={'age_warn': 900, 'age_crit': 1800, 'expect_ha': False})
check_plugin_morpheus_cluster_cpu = CheckPlugin(name='morpheus_cluster_cpu', sections=SECTIONS, service_name='Morpheus Cluster %s CPU', discovery_function=discover_clusters, check_function=check_cluster_cpu, check_ruleset_name='morpheus_infra_metrics', check_default_parameters=DEFAULTS)
check_plugin_morpheus_cluster_memory = CheckPlugin(name='morpheus_cluster_memory', sections=SECTIONS, service_name='Morpheus Cluster %s Memory', discovery_function=discover_clusters, check_function=check_cluster_memory, check_ruleset_name='morpheus_infra_metrics', check_default_parameters=DEFAULTS)
