# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Pawel Wladzinski <pawel.wladzinski@vayana.pl>
# Copyright (c) 2026 Alex Wilms (fork, modified; https://github.com/Gulaschcowboy/checkmk-hpe-morpheus)
"""Run using Checkmk 2.4/2.5 Python and its installed public plug-in APIs."""
import importlib.util
import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from cmk.agent_based.v2 import Metric, Result, Service

ROOT = Path(__file__).resolve().parents[1]

# Resolve the same add-on namespace used by an installed Checkmk site.
import types
import sys
for package, directory in (
    ('cmk_addons', ROOT / 'src'),
    ('cmk_addons.plugins', ROOT / 'src'),
):
    if package not in sys.modules:
        module = types.ModuleType(package)
        module.__path__ = [str(directory)]
        sys.modules[package] = module

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

m = load('checks', ROOT / 'src/morpheus/agent_based/morpheus.py')
f = json.loads((ROOT / 'tests/sample_normalized.json').read_text())
f['health']['date'] = datetime.now(timezone.utc).isoformat()
f['vms'][0]['stats']['ts'] = datetime.now(timezone.utc).isoformat()
count = 0
for service in m.discover_platform(f['health']):
    assert isinstance(service, Service)
    rows = list(m.check_platform(service.item, {}, f['health']))
    assert rows and all(isinstance(r, (Metric, Result)) for r in rows)
    count += 1
for service in m.discover_clouds(f['clouds']):
    assert list(m.check_clouds(service.item, {}, f['clouds']))
    count += 1
assert list(m.check_vm({}, f['vms'][0]))
count += 1
for service in m.discover_vm_metrics(f['vms'][0]):
    assert list(m.check_vm_metrics(service.item, {}, f['vms'][0]))
    count += 1
assert list(m.check_api({'success': True, 'vm_count': 1, 'cloud_count': 1, 'duration': 1.0}))
count += 1
print(f'Public agent API: {count} sample services evaluated successfully')
f['vms'][0]['stats']['cpuUsage'] = 108.37176753233156
rows = list(m.check_vm_metrics('CPU', {}, f['vms'][0]))
assert any(isinstance(r, Metric) and r.name == 'morpheus_vm_cpu_percent' and r.value == 108.37176753233156 for r in rows)
print('Public agent API: CPU above 100% accepted without clipping or normalization')
for path in sorted((ROOT / 'src/morpheus/rulesets').glob('*.py')):
    module = load('rules_' + path.stem, path)
    for name, rule in vars(module).items():
        if name.startswith('rule_spec_'):
            form = rule.parameter_form()
            if name == 'rule_spec_morpheus':
                assert 'prefix' not in form.elements and 'prefix' in form.ignored_elements
            print('Public rules API:', name, 'form constructed')
module = load('server_calls', ROOT / 'src/morpheus/server_side_calls/special_agent.py')
print('Public server-side calls API: configuration loaded')
from cmk.server_side_calls.v1 import HostConfig, Secret, SpecialAgentCommand
parameters = {
    'url': 'https://morpheus.example.com', 'token': Secret(1),
    'name_mode': 'name', 'prefix': 'legacy-ignored', 'zone_id': 1,
    'collect_snapshots': True, 'collect_volumes': True,
    'collect_virtual_switches': True, 'collect_alarms': True,
    'collect_license': True, 'insecure': True,
}
commands = list(module.special_agent_morpheus(parameters, HostConfig(name='morpheus-api')))
assert len(commands) == 1 and isinstance(commands[0], SpecialAgentCommand)
arguments = commands[0].command_arguments
assert arguments[arguments.index('--token-id') + 1] == Secret(1)
assert '--token' not in arguments
assert not [a for a in arguments if isinstance(a, str) and a == Secret(1).unsafe()]
for option in ('--collect-snapshots', '--collect-volumes', '--collect-virtual-switches',
               '--collect-alarms', '--collect-license', '--insecure'):
    assert option in arguments
assert '--prefix' not in arguments
assert not [a for a in arguments if isinstance(a, str) and a.startswith('--vm-cloud')]
minimal = list(module.special_agent_morpheus({'url': 'https://morpheus.example.com', 'token': Secret(1)},
                                             HostConfig(name='morpheus-api')))[0].command_arguments
assert '--collect-alarms' in minimal and '--collect-license' in minimal
assert '--collect-snapshots' not in minimal and '--collect-volumes' not in minimal
disabled = list(module.special_agent_morpheus({'url': 'https://morpheus.example.com', 'token': Secret(1),
                                              'collect_alarms': False, 'collect_license': False},
                                             HostConfig(name='morpheus-api')))[0].command_arguments
assert '--collect-alarms' not in disabled and '--collect-license' not in disabled
for mode in ('include', 'exclude'):
    filtered = list(module.special_agent_morpheus(dict(parameters, vm_clouds=(mode, ['VMware-Cloud', '7'])),
                                                  HostConfig(name='morpheus-api')))[0].command_arguments
    assert [a for a in filtered if isinstance(a, str) and a.startswith('--vm-cloud')] == ['--vm-cloud-%s=VMware-Cloud' % mode, '--vm-cloud-%s=7' % mode]
assert not [a for a in list(module.special_agent_morpheus(dict(parameters, vm_clouds=('all', None)),
            HostConfig(name='morpheus-api')))[0].command_arguments if isinstance(a, str) and a.startswith('--vm-cloud')]
print('Public server-side calls API: password reference and all feature arguments validated')
oauth_parameters = dict(parameters, oauth_refresh={
    'refresh_token': Secret(2), 'client_id': 'morph-api', 'client_secret': Secret(3)})
arguments = list(module.special_agent_morpheus(oauth_parameters, HostConfig(name='morpheus-api')))[0].command_arguments
for option, secret in (('--refresh-token', Secret(2)), ('--client-secret', Secret(3))):
    assert arguments[arguments.index(option + '-id') + 1] == secret
    assert option not in arguments
assert arguments[arguments.index('--client-id') + 1] == 'morph-api'
assert len(list(m.discover_auth({'mode': 'oauth_refresh'}))) == 1
assert not list(m.discover_auth({'mode': 'static'}))
for status, expected in (('ok', 0), ('warning', 1), ('critical', 2)):
    auth = {'mode': 'oauth_refresh', 'status': status, 'message': 'Example OAuth state',
            'expires_at': datetime.now(timezone.utc).timestamp() + 3600,
            'rotation': 'rotated'}
    assert max(r.state.value for r in m.check_auth(auth) if isinstance(r, Result)) == expected
print('Public OAuth API: optional form, password-store references only (no plaintext arguments), authentication discovery and states passed')
import os
import tempfile
import importlib.machinery
from unittest.mock import patch
loader = importlib.machinery.SourceFileLoader('public_oauth_collector', str(ROOT / 'src/morpheus/libexec/agent_morpheus'))
spec = importlib.util.spec_from_loader(loader.name, loader)
collector = importlib.util.module_from_spec(spec)
loader.exec_module(collector)
try:
    from cmk.password_store.v1_unstable import PasswordStore, Secret as StoreSecret
except ImportError:
    PasswordStore = None
if PasswordStore is not None:
    # Generate an encrypted fixture with the real 2.5+ public API, then exercise
    # the collector's actual reference resolver without printing any secret.
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        key = os.urandom(32)
        (directory / 'key').write_bytes(key)
        store = directory / 'passwords'
        store.write_bytes(PasswordStore(StoreSecret(key)).dump_bytes({
            'example-access': StoreSecret('example-access-value'),
            'example-refresh': StoreSecret('example-refresh-value')}))
        with patch.dict(os.environ, {'PASSWORD_STORE_SECRET_FILE': str(directory / 'key')}):
            assert collector.read_secret(types.SimpleNamespace(token_id='example-access:' + str(store)), 'token') == 'example-access-value'
            assert collector.read_secret(types.SimpleNamespace(refresh_token_id='example-refresh:' + str(store)), 'refresh_token') == 'example-refresh-value'
    print('Public Checkmk 2.5 password-store API: encrypted access/refresh references resolved successfully')
else:
    # Checkmk 2.4: same encrypted file format via cmk.utils.password_store.
    from cmk.utils import password_store
    with tempfile.TemporaryDirectory() as temporary:
        store = Path(temporary) / 'passwords'
        password_store.save({'example-access': 'example-access-value'}, store)
        assert collector.read_secret(types.SimpleNamespace(token_id='example-access:' + str(store)), 'token') == 'example-access-value'
    print('Checkmk 2.4 password store: encrypted access reference resolved successfully')

# Infrastructure checks use the same runtime classes and current timestamps.
infra = load('infrastructure', ROOT / 'src/morpheus/agent_based/infrastructure.py')
data = json.loads((ROOT / 'tests/sample_infrastructure.json').read_text())
now = datetime.now(timezone.utc).isoformat()
for ds in data['datastores']: ds['sync_timestamp'] = now
for hv in data['hypervisors']: hv['stats']['ts'] = now
for c in data['clusters']: c['lastSync'] = now
count_infra = 0
count_summary = 0
for name, plugin in vars(infra).items():
    if not name.startswith('check_plugin_'): continue
    for service in plugin.discovery_function(data):
        kwargs = {'section': data}
        if service.item is not None: kwargs['item'] = service.item
        if plugin.check_default_parameters is not None: kwargs['params'] = plugin.check_default_parameters
        rows = list(plugin.check_function(**kwargs))
        assert rows and all(isinstance(r, (Metric, Result)) for r in rows), (name, service.item)
        count_infra += 1
        if name != 'check_plugin_morpheus_sensor': count_summary += 1
print(f'Infrastructure API: {count_infra} sample services evaluated, including {count_summary} without detailed sensors')
extended = load('extended_checks', ROOT / 'src/morpheus/agent_based/extended.py')
sample_extended = json.loads((ROOT/'tests/sample_extended.json').read_text())
count_extended = 0
for name, plugin in vars(extended).items():
    if not name.startswith('check_plugin_'): continue
    section = sample_extended[{'morpheus_vm': 'vm', 'morpheus_extended': 'extensions', 'morpheus_vm_inventory': 'inventory'}[plugin.sections[0]]]
    for service in plugin.discovery_function(section):
        kwargs = {'section': section}
        if service.item is not None: kwargs['item'] = service.item
        if plugin.check_default_parameters is not None: kwargs['params'] = plugin.check_default_parameters
        result = list(plugin.check_function(**kwargs))
        assert result and all(isinstance(r, (Metric, Result)) for r in result)
        count_extended += 1
print(f'Extended API: {count_extended} snapshot/volume/license/alarm/switch/uplink sample services evaluated')
graphing = load('graphing', ROOT / 'src/morpheus/graphing/infrastructure.py')
print('Public graphing API: metrics and graphs constructed')

# Every primary metric gets a template; age remains an automatic auxiliary graph.
from cmk.graphing.v1.metrics import Constant, Product, Fraction, WarningOf, CriticalOf
def references(value):
    if isinstance(value, str): return {value}
    if isinstance(value, Constant): return set()
    if isinstance(value, Product): return set().union(*(references(x) for x in value.factors))
    if isinstance(value, Fraction): return references(value.dividend) | references(value.divisor)
    if isinstance(value, (WarningOf, CriticalOf)): return references(value.metric_name)
    raise AssertionError(type(value))

defined_metrics = {v.name: v for k,v in vars(graphing).items() if k.startswith('metric_')}
defined_graphs = {v.name: v for k,v in vars(graphing).items() if k.startswith('graph_')}
defined_perfometers = {v.name: v for k,v in vars(graphing).items() if k.startswith('perfometer_')}
graphed = set()
for graph in defined_graphs.values():
    used = set().union(*(references(x) for x in (*graph.compound_lines, *graph.simple_lines)))
    assert used <= defined_metrics.keys(), (graph.name, used - defined_metrics.keys())
    assert 'morpheus_data_age' not in used, graph.name
    graphed |= used
assert set(defined_metrics) - {'morpheus_data_age'} <= graphed
for meter in defined_perfometers.values():
    assert set().union(*(references(x) for x in meter.segments)) <= defined_metrics.keys()
assert 'morpheus_vm_cpu_percent' in defined_perfometers
assert 'morpheus_vm_memory_percent' in defined_perfometers
assert 'morpheus_vm_storage' in defined_perfometers
assert defined_perfometers['morpheus_vm_storage'].segments == ['morpheus_vm_storage_percent']
assert defined_metrics['morpheus_vm_cpu_percent'].unit.notation.symbol == '%'
assert defined_metrics['morpheus_data_age'].unit.notation.symbol == 's'
storage = defined_graphs['morpheus_vm_storage']
assert storage.compound_lines[0].factors[1].value == 1048576
assert storage.compound_lines[0].unit.notation.symbol == 'B'
print(f'Graphing coverage: {len(defined_metrics)} named metrics, {len(defined_graphs)} primary graphs, {len(defined_perfometers)} perfometers; age auxiliary; MiB-to-byte conversion checked')
# Cross-check plugin check defaults against the matching form fields.
forms = load('all_forms', ROOT / 'src/morpheus/rulesets/check_parameters.py')
by_name = {v.name: v for n,v in vars(forms).items() if n.startswith('rule_spec_')}
for module in (m, infra, extended):
    for name, plugin in vars(module).items():
        # vm_snapshots is the built-in VMware ruleset (shared on purpose), not one of our forms.
        if name.startswith('check_plugin_') and plugin.check_ruleset_name in by_name:
            keys = set(by_name[plugin.check_ruleset_name].parameter_form().elements)
            assert set(plugin.check_default_parameters).issubset(keys), name
print('Check default parameter keys match all rule forms')
vm_rule = by_name['morpheus_vm'].parameter_form()
assert vm_rule.migrate({'expected_power': 'on', 'expect_guest_agent': True}) == {'expected_power': 'on'}
agents_rule = by_name['morpheus_vm_guest_agents'].parameter_form()
assert {e.parameter_form.prefill.value for e in agents_rule.elements.values()} == {1}
print('Legacy expect_guest_agent migrated away; guest agent rule defaults to WARN')

# Exercise failure branches using real public API Result/Metric constructors.
from cmk.agent_based.v2 import State
outage = copy.deepcopy(data)
h = outage['hypervisors'][0]
h.update(status='warning', powerState='unknown', serverGroupMemberStatus='unclean')
for check in (infra.check_hypervisor_cpu, infra.check_hypervisor_memory, infra.check_hardware):
    rows = list(check(infra.item_name(h), {}, outage))
    assert any(isinstance(r, Result) and r.state == State.CRIT for r in rows)
    assert not any(isinstance(r, Metric) for r in rows)
rows = list(infra.check_hypervisor_state(infra.item_name(h), outage))
assert any(isinstance(r, Result) and r.state == State.CRIT for r in rows)
assert not any(isinstance(r, Result) and r.state == State.UNKNOWN for r in rows)
c = outage['clusters'][0]
c['members'][0]['serverGroupMemberStatus'] = 'unclean'
rows = list(infra.check_cluster(infra.item_name(c), {}, outage))
assert any(isinstance(r, Result) and r.state == State.CRIT for r in rows)
assert not any(isinstance(r, Result) and r.state == State.UNKNOWN for r in rows)
vm = copy.deepcopy(f['vms'][0])
vm['metric_snapshots'] = {
    'CPU': {'stats': {'ts': now, 'cpuUsage': 0.05}, 'source': 'list'},
    'Memory': {'stats': {'ts': now, 'usedMemory': 100, 'maxMemory': 1000}, 'source': 'cache'},
    'Disk IO': {'stats': {'ts': now, 'readIOPS': 0, 'writeIOPS': 7314}, 'source': 'detail'},
}
for item in ('CPU', 'Memory', 'Disk IO'):
    rows = list(m.check_vm_metrics(item, {}, vm))
    assert rows and all(isinstance(r, (Metric, Result)) for r in rows)
    assert all(r.state == State.OK for r in rows if isinstance(r, Result))
print('Public API regressions: unclean/power-unknown host, cluster failure, per-metric sources and disk IOPS passed')

# Evaluate the reported maintenance and partial-location scenarios using actual
# Result/State constructors and the framework's severity aggregation.
maintenance = copy.deepcopy(data)
host = maintenance['hypervisors'][0]
host.update(status='maintenancing', powerState='on', maintenanceMode=False,
            serverGroupMemberStatus='online')
rows = list(infra.check_hypervisor_state(infra.item_name(host), maintenance))
assert State.worst(*(r.state for r in rows if isinstance(r, Result))) == State.WARN
store = maintenance['datastores'][0]
store.update(online=True, status='provisioned', maintenanceStatus='available',
             locations=[{'refId': 1, 'status': 'provisioned'}, {'refId': 2, 'status': None}])
rows = list(infra.check_datastore_state(infra.item_name(store), maintenance))
assert State.worst(*(r.state for r in rows if isinstance(r, Result))) == State.WARN
store['locations'].append({'refId': 3, 'status': 'failed'})
rows = list(infra.check_datastore_state(infra.item_name(store), maintenance))
assert State.worst(*(r.state for r in rows if isinstance(r, Result))) == State.CRIT
host.update(status='maintenance', powerState='off', serverGroupMemberStatus='offline')
for check in (infra.check_hypervisor_cpu, infra.check_hypervisor_memory, infra.check_hardware):
    rows = list(check(infra.item_name(host), {}, maintenance))
    assert State.worst(*(r.state for r in rows if isinstance(r, Result))) == State.WARN
    assert not any(isinstance(r, Metric) for r in rows)
host['serverGroupMemberStatus'] = 'fenced'
rows = list(infra.check_hypervisor_state(infra.item_name(host), maintenance))
assert State.worst(*(r.state for r in rows if isinstance(r, Result))) == State.CRIT
print('Public status policy: maintenance and partial locations WARN; real failures CRIT')

# Same-version revision: a known local pool can have unreported secondary
# locations; explicit faults and shared/unknown storage remain evaluated.
local = copy.deepcopy(data)
store = local['datastores'][0]
store.update(type='Directory Pool', externalType='dir', multipath={}, online=True,
             status='provisioned', maintenanceStatus='available', locations=[
                 {'refType': 'ComputeServer', 'refId': 1, 'status': 'provisioned'},
                 {'refType': 'ComputeServer', 'refId': 2, 'status': None},
             ])
rows = list(infra.check_datastore_state(infra.item_name(store), local))
assert State.worst(*(r.state for r in rows if isinstance(r, Result))) == State.OK
assert any(isinstance(r, Result) and not r.summary and 'informational' in r.details for r in rows)
store['type'] = 'NFS Pool'
rows = list(infra.check_datastore_state(infra.item_name(store), local))
assert State.worst(*(r.state for r in rows if isinstance(r, Result))) == State.WARN
store['type'] = 'Directory Pool'
store['locations'][1]['status'] = 'failed'
rows = list(infra.check_datastore_state(infra.item_name(store), local))
assert State.worst(*(r.state for r in rows if isinstance(r, Result))) == State.CRIT
for used, expected in ((8, State.OK), (9, State.CRIT)):
    source = {'license': {'success': True, 'data': {'limits': [
        {'code': 'sockets', 'used': used, 'max': 8, 'warning': True, 'limitReached': True}
    ]}}}
    rows = list(extended.check_license_limit('sockets', source))
    assert State.worst(*(r.state for r in rows if isinstance(r, Result))) == expected
print('Public revision policy: local optional locations OK, shared gaps WARN, failures CRIT; 8/8 licensed sockets OK')
