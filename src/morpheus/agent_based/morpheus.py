# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Pawel Wladzinski <pawel.wladzinski@vayana.pl>
# Copyright (c) 2026 Alex Wilms (fork, modified; https://github.com/Gulaschcowboy/checkmk-hpe-morpheus)
import json
import math
from datetime import datetime, timezone
from cmk.agent_based.v2 import AgentSection, CheckPlugin, Service, Result, State, Metric, check_levels, render
from cmk_addons.plugins.morpheus.lib.status import (
    operational_state, power_state, status_key, status_text,
)


def parse(string_table):
    return json.loads(''.join(row[0] for row in string_table if row))

agent_section_morpheus_api = AgentSection(name='morpheus_api', parse_function=parse)
agent_section_morpheus_auth = AgentSection(name='morpheus_auth', parse_function=parse)
agent_section_morpheus_platform = AgentSection(name='morpheus_platform', parse_function=parse)
agent_section_morpheus_clouds = AgentSection(name='morpheus_clouds', parse_function=parse)
agent_section_morpheus_vm = AgentSection(name='morpheus_vm', parse_function=parse)


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def age(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            return None
        return (datetime.now(timezone.utc) - dt).total_seconds()
    except ValueError:
        return None


def freshness(value, warn, crit, hint=None):
    """Data age like the built-in VMware checks: details only while OK, summary on WARN/CRIT.

    ``hint`` is a short reason (e.g. the value source) appended to the summary when the
    age is not OK, so a high age is explained without opening the details.
    """
    elapsed = age(value)
    if elapsed is None:
        yield Result(state=State.UNKNOWN, summary='Missing/invalid data timestamp')
    elif elapsed < -300:
        yield Result(state=State.UNKNOWN, summary='Data timestamp is in the future; check clocks')
    else:
        results = list(check_levels(max(0, elapsed), levels_upper=('fixed', (warn, crit)),
                                    metric_name='morpheus_data_age', label='Data age',
                                    render_func=render.timespan, notice_only=True))
        yield from results
        if hint and any(isinstance(r, Result) and r.state != State.OK for r in results):
            yield Result(state=State.OK, summary=hint)


def status_result(obj, good):
    status = status_key(obj.get('status'))
    state = State.CRIT if obj.get('success') is False else operational_state(status, good)
    status = status_text(obj.get('status'))

    msg = str(obj.get('statusMessage') or '').replace('\n', ' ')[:300]
    yield Result(state=state, summary=status + (': ' + msg if msg else ''))


def percent(value, name, label, warn=90.0, crit=95.0, upper=100):
    if not number(value) or value < 0 or (upper is not None and value > upper):
        yield Result(state=State.UNKNOWN, summary=label + ': missing/out-of-range value')
        return
    yield from check_levels(value, levels_upper=('fixed', (warn, crit)), metric_name=name, label=label,
                            render_func=render.percent, boundaries=(0, upper))


def discover_single(section):
    yield Service()


def check_api(section):
    if section.get('success') is not True:
        yield Result(state=State.CRIT, summary=section.get('message') or 'API collection failed')
        return
    yield Result(state=State.OK, summary=f"Collected {section['vm_count']} VMs, {section['cloud_count']} clouds")
    vm_filter = section.get('vm_filter')
    if isinstance(vm_filter, dict):
        verb = 'only' if vm_filter.get('mode') == 'include' else 'all except'
        yield Result(state=State.OK, summary=f"VM piggyback data: {verb} clouds {', '.join(map(str, vm_filter.get('clouds') or []))}"
                     f" ({vm_filter.get('skipped_vms', 0)} VMs skipped)")
    for warning in section.get('warnings') or []:
        yield Result(state=State.WARN, summary=str(warning))
    if section.get('revision'):
        yield Result(state=State.OK, notice='Collector version: ' + str(section.get('version'))
                     + '; build revision: ' + str(section['revision']))
    yield Metric('morpheus_api_duration', section['duration'])
    yield Metric('morpheus_vm_count', section['vm_count'])

check_plugin_morpheus_api = CheckPlugin(name='morpheus_api', service_name='Morpheus API',
    discovery_function=discover_single, check_function=check_api)


def discover_auth(section):
    if section.get('mode') == 'oauth_refresh':
        yield Service()


def check_auth(section):
    state = {'ok': State.OK, 'warning': State.WARN, 'critical': State.CRIT}.get(section.get('status'), State.UNKNOWN)
    yield Result(state=state, summary=section.get('message') or 'Invalid OAuth authentication status')
    expires = section.get('expires_at')
    now = datetime.now(timezone.utc).timestamp()
    if number(expires):
        remaining = expires - now
        yield Result(state=State.CRIT if remaining <= 0 else State.OK,
                     summary=f'Access token valid for {max(0, remaining) / 86400:.2f} days')
    for field, label in (('last_refresh', 'Last successful refresh'), ('next_refresh', 'Next scheduled refresh'),
                         ('retry_at', 'Next refresh retry')):
        if number(section.get(field)) and section[field] > 0:
            try:
                when = datetime.fromtimestamp(section[field], timezone.utc).isoformat()
            except (ValueError, OverflowError, OSError):
                continue
            yield Result(state=State.OK, notice=label + ': ' + when)
    rotation = section.get('rotation')
    text = {'rotated': 'Morpheus returned a new refresh token; it was saved locally',
            'unchanged': 'Morpheus reused the refresh token; its expiration is not exposed',
            'not_returned': 'Morpheus omitted a refresh token; the previous value is retained',
            'not_observed': 'No successful refresh has been observed yet'}.get(rotation, 'Not reported')
    yield Result(state=State.OK, notice='Refresh token rotation: ' + text)


check_plugin_morpheus_auth = CheckPlugin(name='morpheus_auth', service_name='Morpheus Authentication',
    discovery_function=discover_auth, check_function=check_auth)


COMPONENTS = ('cpu', 'memory', 'threads', 'database', 'storage', 'elastic', 'rabbit')


def discover_platform(section):
    yield Service(item='Application')
    for key in COMPONENTS:
        if isinstance(section.get(key), dict):
            yield Service(item=key)


def check_platform(item, params, section):
    if item == 'Application':
        state = State.OK if section.get('success') is True and section.get('setupNeeded') is False else State.CRIT
        yield Result(state=State.OK, summary=f"Version {section.get('buildVersion', 'unknown')}")
        flags = f"success: {section.get('success')}, setup needed: {section.get('setupNeeded')}"
        yield Result(state=state, summary=flags) if state != State.OK else Result(state=State.OK, notice=flags)
        yield from freshness(section.get('date'), params.get('age_warn', 900), params.get('age_crit', 1800))
        return
    component = section.get(item)
    if component is None:
        yield Result(state=State.UNKNOWN, summary='Component missing from API response')
        return
    yield from status_result(component, {'ok', 'healthy', 'green'})
    warn, crit = params.get('warn', 90.0), params.get('crit', 95.0)
    if item == 'cpu':
        yield from percent(component.get('cpuLoad'), 'morpheus_process_cpu', 'Morpheus CPU', warn, crit)
        yield from percent(component.get('cpuTotalLoad'), 'morpheus_system_cpu', 'System CPU', warn, crit)
    elif item == 'memory':
        value = component.get('memoryPercent')
        yield from percent(value * 100 if number(value) else None, 'morpheus_jvm_percent', 'JVM heap', warn, crit)
        for key, metric in [('usedMemory', 'morpheus_jvm_used_mib'), ('maxMemory', 'morpheus_jvm_max_mib'), ('systemAvailableMemory', 'morpheus_system_available_mib')]:
            if number(component.get(key)):
                yield Metric(metric, component[key] / 1048576)
    elif item == 'database':
        used, maximum = component.get('usedConnections'), component.get('maxConnections')
        if number(used) and number(maximum) and maximum > 0:
            yield from percent(100 * used / maximum, 'morpheus_db_connections_percent', 'DB connections', warn, crit)
            yield Metric('morpheus_db_connections', used)
    elif item == 'storage':
        yield from percent(component.get('percent'), 'morpheus_appliance_storage_percent', 'Appliance storage', warn, crit)
    elif item == 'threads' and number(component.get('totalThreads')):
        yield Metric('morpheus_threads', component['totalThreads'])
    elif item == 'rabbit':
        for key in ('busyQueuesCount', 'errorQueuesCount'):
            if number(component.get(key)):
                count = component[key]
                yield Result(state=State.WARN if count > 0 else State.OK, summary=f'{key}: {count}')
                yield Metric('morpheus_' + key.lower(), count)

check_plugin_morpheus_platform = CheckPlugin(name='morpheus_platform', service_name='Morpheus %s',
    discovery_function=discover_platform, check_function=check_platform,
    check_ruleset_name='morpheus_platform', check_default_parameters={'warn': 90.0, 'crit': 95.0, 'age_warn': 900, 'age_crit': 1800})


def discover_clouds(section):
    for cloud in section:
        yield Service(item=str(cloud.get('service_item') or cloud.get('name') or ('ID ' + str(cloud['id']))))


def check_clouds(item, params, section):
    cloud = next((c for c in section if str(c.get('service_item') or c.get('name') or ('ID ' + str(c['id']))) == item), None)
    if cloud is None:
        yield Result(state=State.WARN, summary='Cloud no longer in returned inventory')
        return
    yield Result(state=State.OK, summary=str(cloud.get('name', item)))
    yield Result(state=State.OK, notice='Morpheus cloud ID: ' + str(cloud['id']))
    if cloud.get('enabled') is False:
        yield Result(state=State.OK, summary='Cloud disabled; synchronization age not checked')
        return
    yield from status_result(cloud, {'ok', 'healthy'})
    yield from freshness(cloud.get('lastSync'), params.get('age_warn', 900), params.get('age_crit', 1800))

check_plugin_morpheus_clouds = CheckPlugin(name='morpheus_clouds', service_name='Morpheus Cloud %s',
    discovery_function=discover_clouds, check_function=check_clouds,
    check_ruleset_name='morpheus_clouds', check_default_parameters={'age_warn': 900, 'age_crit': 1800})


VM_GOOD_STATUSES = frozenset({'provisioned', 'running', 'stopped', 'off', 'on', 'suspended', 'paused'})


def check_vm(params, section):
    yield Result(state=State.OK, summary=f"{section.get('name')} (ID {section['id']}), cloud: {section.get('zone', {}).get('name')}, hypervisor: {section.get('parentServer', {}).get('name')}")
    status_state = operational_state(status_key(section.get('status')), VM_GOOD_STATUSES)
    msg = str(section.get('statusMessage') or '').replace('\n', ' ').strip()[:300]
    if msg and status_state == State.OK:
        # Morpheus keeps a status message on otherwise healthy VMs for provisioning or
        # connectivity problems (e.g. "Host Unable to reach Appliance Url").
        yield Result(state=State.OK, summary=status_text(section.get('status')))
        msg_state = (State.OK, State.WARN, State.CRIT, State.UNKNOWN)[int(params.get('status_message_state', 1))]
        yield Result(state=msg_state, summary='Status message: ' + msg)
    else:
        yield from status_result(section, VM_GOOD_STATUSES)
    power = power_state(section.get('powerState'))
    expected = params.get('expected_power', 'any')
    if power not in ('on', 'off', 'suspended', 'paused'):
        yield Result(state=State.WARN, summary='Power: ' + status_text(section.get('powerState')))
    else:
        yield Result(state=State.CRIT if expected != 'any' and power != expected else State.OK, summary='Power: ' + power)
    if section.get('maintenanceMode'):
        yield Result(state=State.WARN, summary='Morpheus maintenance mode enabled')

check_plugin_morpheus_vm = CheckPlugin(name='morpheus_vm', service_name='Morpheus VM',
    discovery_function=discover_single, check_function=check_vm,
    check_ruleset_name='morpheus_vm', check_default_parameters={'expected_power': 'any', 'status_message_state': 1})


def discover_guest_agents(section):
    if 'guestAgentStatus' in section or 'agentInstalled' in section:
        yield Service()


def _configured_state(params, key):
    return (State.OK, State.WARN, State.CRIT, State.UNKNOWN)[int(params.get(key, 1))]


def check_guest_agents(params, section):
    """One service with two sub-checks, configurable like the VMware guest tools check.

    guestAgentStatus is the hypervisor guest agent (QEMU guest agent on HVM, shown in the
    Morpheus UI as data source); agentInstalled/agentVersion is the separate Morpheus agent.
    """
    if 'guestAgentStatus' in section:
        guest = str(section.get('guestAgentStatus') or 'unknown')
        if guest == 'connected':
            yield Result(state=State.OK, summary='QEMU guest agent: connected')
        elif power_state(section.get('powerState')) == 'on':
            yield Result(state=_configured_state(params, 'guest_agent_not_connected_state'),
                         summary='QEMU guest agent: ' + guest)
        else:
            yield Result(state=State.OK, summary='QEMU guest agent: %s (VM not powered on)' % guest)
    else:
        yield Result(state=State.OK, summary='QEMU guest agent: not reported by the API')
    if 'agentInstalled' in section:
        if section.get('agentInstalled'):
            version = section.get('agentVersion')
            yield Result(state=State.OK, summary='Morpheus agent: installed' + (' (version %s)' % version if version else ''))
        else:
            yield Result(state=_configured_state(params, 'morpheus_agent_not_installed_state'),
                         summary='Morpheus agent: not installed')
    else:
        yield Result(state=State.OK, summary='Morpheus agent: not reported by the API')

check_plugin_morpheus_vm_guest_agents = CheckPlugin(name='morpheus_vm_guest_agents', service_name='Morpheus Guest Agents',
    sections=['morpheus_vm'], discovery_function=discover_guest_agents, check_function=check_guest_agents,
    check_ruleset_name='morpheus_vm_guest_agents',
    check_default_parameters={'guest_agent_not_connected_state': 1, 'morpheus_agent_not_installed_state': 1})


def discover_vm_metrics(section):
    stats = section.get('stats', {})
    if stats:
        for item in ('CPU', 'Memory', 'Storage'):
            yield Service(item=item)
    if ('Disk IO' in section.get('metric_snapshots', {}) or
            all(number(stats.get(k)) and stats[k] >= 0 for k in ('readIOPS', 'writeIOPS'))):
        yield Service(item='Disk IO')


def check_vm_metrics(item, params, section):
    power = power_state(section.get('powerState'))
    if power != 'on':
        yield Result(state=State.OK if power in ('off', 'paused', 'suspended') else State.WARN,
                     summary='VM power: ' + status_text(section.get('powerState')) + '; metrics unavailable while power is not confirmed on')
        return
    snapshots = section.get('metric_snapshots')
    if isinstance(snapshots, dict) and item not in snapshots:
        detail = section.get('stats_detail_status')
        yield Result(state=State.UNKNOWN, summary='No valid ' + item + ' values from the Morpheus API yet and no previous sample available'
                     + ('; VM detail lookup: ' + str(detail) if detail else ''))
        return
    sample = snapshots.get(item, {}) if isinstance(snapshots, dict) else {
        'stats': section.get('stats', {}), 'source': section.get('stats_source')}
    stats = sample.get('stats', {})
    source = sample.get('source')
    timestamp = stats.get('ts')
    # Value source: always in the details; on WARN/CRIT data age a short form joins the summary.
    hint = None
    if source == 'cache' and sample.get('origin') == 'untimed':
        timestamp = sample.get('collected_at')
        origin_note = ('Statistics source: last ' + item + ' values without Morpheus timestamp '
                       '(current API metric missing or invalid); age refers to their collection time')
        hint = 'last value without Morpheus timestamp'
    elif source == 'untimed':
        # No Morpheus timestamp: the age shown is the time since collection, not since measurement.
        timestamp = sample.get('collected_at')
        origin = 'VM detail endpoint' if sample.get('origin') == 'detail' else 'VM list'
        origin_note = 'Statistics source: ' + origin + ', no Morpheus timestamp; age refers to collection time'
        hint = 'no Morpheus timestamp'
    elif source == 'detail':
        origin_note = 'Statistics source: VM detail endpoint'
    elif source == 'cache':
        origin_note = 'Statistics source: last valid ' + item + ' sample (current API metric missing, invalid or older)'
        hint = 'last valid value'
    else:
        origin_note = 'Statistics source: VM list'
    elapsed = age(timestamp)
    age_warn, age_crit = params.get('age_warn', 900), params.get('age_crit', 1800)
    # Morpheus itself refreshes VM statistics only every few minutes, so cached values use the
    # normal age levels by default. Explicit cache age levels from a rule still tighten them.
    if source == 'cache':
        age_warn = min(age_warn, params.get('cache_age_warn', age_warn))
        age_crit = min(age_crit, params.get('cache_age_crit', age_crit))
    if elapsed is None or elapsed >= age_crit or elapsed < -300:
        # Values too old (or not datable): report the age only, no value and no value metrics.
        yield from freshness(timestamp, age_warn, age_crit, hint)
        yield Result(state=State.OK, summary='no current values')
        yield Result(state=State.OK, notice=origin_note)
        return
    yield from vm_metric_values(item, params, section, stats)
    yield Result(state=State.OK, notice=origin_note)
    yield from freshness(timestamp, age_warn, age_crit, hint)


def gib(value):
    return f'{value / 1073741824:.2f} GiB'


def vm_metric_values(item, params, section, stats):
    warn, crit = params.get('warn', 90.0), params.get('crit', 95.0)
    if item == 'Disk IO':
        read, write = stats.get('readIOPS'), stats.get('writeIOPS')
        if not all(number(v) and v >= 0 for v in (read, write)):
            yield Result(state=State.UNKNOWN, summary='Missing/invalid read/write IOPS'); return
        yield Result(state=State.OK, summary=f'Read: {read:.2f} IOPS, Write: {write:.2f} IOPS')
        yield Result(state=State.OK, notice='Values as reported by the Morpheus API')
        yield Metric('morpheus_vm_read_iops', read)
        yield Metric('morpheus_vm_write_iops', write)
    elif item == 'CPU':
        # Preserve provider-reported CPU; some sources aggregate across cores.
        # Do not silently divide only values above 100 or clamp the reading.
        yield from percent(stats.get('cpuUsage'), 'morpheus_vm_cpu_percent', 'Usage', warn, crit, upper=None)
        # Configured vCPU count, shown like the VMware check ("N virtual CPUs"); omitted if not reported.
        cores = section.get('maxCores')
        if number(cores) and cores >= 1 and cores == int(cores):
            yield Result(state=State.OK, summary=f"{int(cores)} virtual CPU{'s' if cores != 1 else ''}")
        yield Result(state=State.OK, notice='CPU usage as reported by the Morpheus API')
        if number(stats.get('cpuUsage')) and stats['cpuUsage'] > 100:
            yield Result(state=State.OK, notice='API CPU scale exceeds 100%; value is not normalized by vCPU count')
    else:
        suffix = 'Memory' if item == 'Memory' else 'Storage'
        used, total = stats.get('used' + suffix), stats.get('max' + suffix)
        if not number(used) or not number(total) or used < 0 or total <= 0 or (item == 'Memory' and used > total):
            detail = section.get('stats_detail_status')
            yield Result(state=State.UNKNOWN, summary='No valid usage/capacity data' + ('; ' + detail if detail else ''))
            return
        if item == 'Memory' and 'agentInstalled' in section and not section.get('agentInstalled'):
            # Without the Morpheus agent the API reports a hypervisor-side value (often near zero
            # for a running guest). Show it for transparency, but do not apply levels to it.
            yield Metric('morpheus_vm_memory_used_mib', used / 1048576)
            yield Metric('morpheus_vm_memory_max_mib', total / 1048576)
            yield Metric('morpheus_vm_memory_percent', 100 * used / total, boundaries=(0, 100))
            yield Result(state=State.OK, summary=f'Used: {render.percent(100 * used / total)}, {gib(used)} of {gib(total)} '
                         '(unverified: Morpheus agent not installed, not evaluated)')
            yield Result(state=State.OK, notice='Without the Morpheus agent the API reports memory from the hypervisor view, '
                         'which does not reflect guest memory usage (Morpheus: less accurate). Levels are not applied; '
                         'the missing agent is reported by the service Morpheus Guest Agents.')
            return
        if item == 'Memory' and used == 0 and (section.get('guestAgentStatus') != 'connected' or not section.get('lastAgentUpdate')):
            yield Result(state=State.UNKNOWN, summary='API reports zero used memory without a connected/reported agent heartbeat; memory usage is unverified')
            return
        # API storage semantics depend on provider: expose absolute values only.
        yield Metric('morpheus_vm_' + suffix.lower() + '_used_mib', used / 1048576)
        yield Metric('morpheus_vm_' + suffix.lower() + '_max_mib', total / 1048576)
        if item == 'Memory':
            yield from percent(100 * used / total, 'morpheus_vm_memory_percent', 'Used', warn, crit)
            yield Result(state=State.OK, summary=f'{gib(used)} of {gib(total)}')
            yield Result(state=State.OK, notice='Memory usage as reported by the Morpheus API')
        elif used > total:
            # usedStorage comes from the guest agent and covers all guest filesystems;
            # maxStorage only covers Morpheus-managed volumes. No ratio is meaningful here.
            yield Result(state=State.OK, summary=f'{gib(used)} used, {gib(total)} Morpheus-managed capacity')
            yield Result(state=State.OK, notice='API usage (guest agent, all guest filesystems) exceeds Morpheus-managed capacity; '
                         'volumes outside Morpheus are counted in usage only, no utilization percentage. '
                         'Values do not describe individual guest filesystems.')
        else:
            yield Result(state=State.OK, summary=f'Used: {render.percent(100 * used / total)}, {gib(used)} of {gib(total)}')
            yield Result(state=State.OK, notice='Storage as reported by the Morpheus API; values do not describe individual guest filesystems')
            yield Metric('morpheus_vm_storage_percent', 100 * used / total, boundaries=(0, 100))

check_plugin_morpheus_vm_metrics = CheckPlugin(name='morpheus_vm_metrics', service_name='Morpheus VM %s',
    sections=['morpheus_vm'], discovery_function=discover_vm_metrics, check_function=check_vm_metrics,
    check_ruleset_name='morpheus_vm_metrics', check_default_parameters={'warn': 90.0, 'crit': 95.0, 'age_warn': 900, 'age_crit': 1800})
