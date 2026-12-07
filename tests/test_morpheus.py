# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Pawel Wladzinski <pawel.wladzinski@vayana.pl>
# Copyright (c) 2026 Alex Wilms (fork, modified; https://github.com/Gulaschcowboy/checkmk-hpe-morpheus)
import importlib.machinery
import importlib.util
import io
import json
import pathlib
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Resolve the same add-on namespace used by an installed Checkmk site.
for package, directory in (
    ('cmk_addons', ROOT / 'src'),
    ('cmk_addons.plugins', ROOT / 'src'),
):
    if package not in sys.modules:
        module = types.ModuleType(package)
        module.__path__ = [str(directory)]
        sys.modules[package] = module

def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod

agent = load('collector', ROOT / 'src/morpheus/libexec/agent_morpheus')

# Function-level tests use a tiny result-object shim, NOT a Checkmk runtime.
# On-site cmk-validate-plugins remains required.
class Record:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.__dict__.update(kwargs)

class State:
    OK, WARN, CRIT, UNKNOWN = range(4)

api_stub = types.ModuleType('cmk.agent_based.v2')
api_stub.State = State
for attr in ('AgentSection', 'CheckPlugin', 'Service', 'Result', 'Metric'):
    setattr(api_stub, attr, type(attr, (Record,), {}))
sys.modules['cmk.agent_based.v2'] = api_stub


def _check_levels(value, *, levels_upper=None, metric_name=None, label=None, render_func=str, boundaries=None, notice_only=False):
    warn, crit = levels_upper[1] if levels_upper else (None, None)
    state = State.CRIT if crit is not None and value >= crit else State.WARN if warn is not None and value >= warn else State.OK
    text = f'{label}: {render_func(value)}'
    # Like Checkmk: notice_only results move into the summary as soon as they are not OK.
    yield api_stub.Result(state=state, **({'notice': text} if notice_only and state == State.OK else {'summary': text}))
    if metric_name:
        yield api_stub.Metric(metric_name, value, levels=levels_upper[1] if levels_upper else None, boundaries=boundaries)


api_stub.check_levels = _check_levels
api_stub.render = types.SimpleNamespace(timespan=lambda seconds: f'{seconds:.0f} s', percent=lambda value: f'{value:.2f}%')
checks = load('checks', ROOT / 'src/morpheus/agent_based/morpheus.py')

FIXTURE = json.loads((ROOT / 'tests/sample_normalized.json').read_text())

class Tests(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(FIXTURE['health']['buildVersion'], '9.1.0.1')
        self.assertEqual(FIXTURE['vms'][0]['status'], 'provisioned')
        self.assertEqual(FIXTURE['vms'][0]['powerState'], 'on')
        out = agent.render(FIXTURE, 1.2)
        self.assertIn('<<<<morpheus-vm-27>>>>', out)
        self.assertNotIn('PUBLIC KEY', out)
        self.assertEqual(checks.parse([[json.dumps(FIXTURE['health'])]])['buildVersion'], '9.1.0.1')

    def test_pagination(self):
        class Fake:
            def __init__(self): self.calls = []
            def get(self, endpoint, **kw):
                self.calls.append(kw['offset'])
                return {'servers': [{'id': i} for i in range(kw['offset'], min(kw['offset'] + 2, 5))], 'meta': {'total': 5}}
        fake = Fake()
        self.assertEqual(len(agent.API.listing(fake, 'servers', 'servers')), 5)
        self.assertEqual(fake.calls, [0, 2, 4])

    def test_pagination_incomplete(self):
        fake = types.SimpleNamespace(get=lambda *a, **k: {'servers': [], 'meta': {'total': 10}})
        with self.assertRaises(agent.CollectionError): agent.API.listing(fake, 'servers', 'servers')

    def test_pagination_duplicate(self):
        fake = types.SimpleNamespace(get=lambda *a, **k: {'servers': [{'id': 1}], 'meta': {'total': 3}})
        with self.assertRaises(agent.CollectionError): agent.API.listing(fake, 'servers', 'servers')

    def test_whitelist(self):
        vm = agent.normalize_vm({'id': 1, 'name': 'x', 'sshPassword': 'SECRET', 'config': {'password': 'SECRET'}, 'stats': {'cpuUsage': 0.25, 'secret': 'SECRET'}})
        h = agent.normalize_health({'health': {'database': {'stats': {'password': 'SECRET'}, 'usedConnections': 5}}})
        self.assertNotIn('SECRET', json.dumps([vm, h]))

    def test_name_modes(self):
        vm = {'id': 3, 'name': 'VM1', 'hostname': 'vm1.example'}
        self.assertEqual(agent.host_name(vm, 'id'), 'morpheus-vm-3')
        self.assertEqual(agent.host_name(vm, 'hostname'), 'vm1.example')
        self.assertEqual(agent.host_name({'id': 4}, 'name'), 'morpheus-vm-4')
        with self.assertRaises(agent.CollectionError): agent.host_name({'id': 1, 'name': 'x\n<<<<evil>>>>'}, 'name')

    def test_cloud_names_and_duplicate_resolution(self):
        clouds = [{'id': 1, 'name': 'Example-HVM'}, {'id': 2, 'name': 'Example-VMware'}]
        agent.assign_service_items(clouds)
        self.assertEqual([x.item for x in checks.discover_clouds(clouds)], ['Example-HVM', 'Example-VMware'])
        rows = list(checks.check_clouds('Example-HVM', {}, clouds))
        self.assertTrue(any(getattr(r, 'notice', '') == 'Morpheus cloud ID: 1' for r in rows))
        clouds[1]['name'] = 'Example-HVM'
        agent.assign_service_items(clouds)
        self.assertEqual([x.item for x in checks.discover_clouds(clouds)], ['Example-HVM (ID 1)', 'Example-HVM (ID 2)'])

    def test_name_collision(self):
        class Fake:
            def get(self, *a, **k): return {'health': {}}
            def listing(self, endpoint, *a, **k):
                return [] if endpoint == 'zones' else [{'id': 1, 'name': 'x', 'zone': {'id': 5, 'name': 'HVM-A'}}, {'id': 2, 'name': 'x', 'zone': {'id': 6}}]
        with self.assertRaisesRegex(agent.CollectionError, r"several VMs map to 'x' \(ID 1, cloud HVM-A, ID 2, cloud 6\)"):
            agent.collect(Fake(), name_mode='name')

    def _cloud_fake(self):
        class Fake:
            def get(self, *a, **k): return {'health': {}}
            def listing(self, endpoint, *a, **k):
                if endpoint == 'zones':
                    return [{'id': 1, 'name': 'VME-Cloud'}, {'id': 2, 'name': 'VMware-Cloud'}]
                return [{'id': 10, 'name': 'SRV004', 'zone': {'id': 1, 'name': 'VME-Cloud'}},
                        {'id': 11, 'name': 'SRV004', 'zone': {'id': 2, 'name': 'VMware-Cloud'}},
                        {'id': 12, 'name': 'only-vmware', 'zone': {'id': 2, 'name': 'VMware-Cloud'}}]
        return Fake()

    def test_vm_cloud_exclude_by_name_resolves_collision(self):
        data = agent.collect(self._cloud_fake(), name_mode='name', skip_infrastructure=True,
                             vm_clouds=('exclude', ['vmware-cloud']))
        self.assertEqual([vm['id'] for vm in data['vms']], [10])
        # Infrastructure/cloud services stay complete; only VM piggyback is filtered.
        self.assertEqual([c['name'] for c in data['clouds']], ['VME-Cloud', 'VMware-Cloud'])
        self.assertEqual(data['vm_filter'], {'mode': 'exclude', 'clouds': ['vmware-cloud'], 'skipped_vms': 2})
        self.assertEqual(data['warnings'], [])
        rendered = agent.render(data, 0.1)
        self.assertIn('<<<<SRV004>>>>', rendered)
        self.assertNotIn('only-vmware', rendered)

    def test_vm_cloud_include_by_name_or_id_and_unknown_warns(self):
        data = agent.collect(self._cloud_fake(), name_mode='id', skip_infrastructure=True,
                             vm_clouds=('include', ['2', 'Nope']))
        self.assertEqual([vm['id'] for vm in data['vms']], [11, 12])
        self.assertEqual(len(data['warnings']), 1)
        self.assertIn("'Nope'", data['warnings'][0])
        api = json.loads(agent.render(data, 0.1).split('\n')[1])
        rows = list(checks.check_api(api))
        self.assertTrue(any(r.state == checks.State.WARN and 'Nope' in r.summary for r in rows))
        self.assertTrue(any('only clouds 2, Nope (1 VMs skipped)' in r.summary for r in rows if r.state == checks.State.OK))

    def test_name_collision_with_source_host(self):
        class Fake:
            def get(self, *a, **k): return {'health': {}}
            def listing(self, endpoint, *a, **k):
                return [] if endpoint == 'zones' else [{'id': 1, 'name': 'manager'}]
        data = agent.collect(Fake(), name_mode='name', source_host='manager')
        self.assertEqual([vm['piggyback_name'] for vm in data['vms']], ['manager'])
        rendered = agent.render(data, 0.1)
        self.assertIn('<<<<manager>>>>\n<<<morpheus_vm:sep(0)>>>', rendered)

    def test_no_partial_piggyback(self):
        class Fake:
            def get(self, *a, **k): return {'health': {}}
            def listing(self, *a, **k): raise agent.CollectionError('no inventory')
        output = io.StringIO()
        with patch.object(sys, 'argv', ['agent_morpheus', '--url', 'https://example', '--token', 'SECRET']), patch.object(agent, 'API', return_value=Fake()), patch('sys.stdout', output), patch('sys.stderr', io.StringIO()):
            self.assertEqual(agent.main(), 1)
        self.assertNotIn('<<<<', output.getvalue())
        self.assertNotIn('SECRET', output.getvalue())
        self.assertIn('"success":false', output.getvalue())

    def test_https_and_redirect(self):
        for url in ('http://example', 'https://user:secret@example', 'https://example/api', 'https://example?x=1'):
            with self.assertRaises(agent.CollectionError): agent.API(url, 'token')
        self.assertIsNone(agent.NoRedirect().redirect_request(None, None, 302, 'x', {}, 'https://other'))

    def test_power_defaults(self):
        vm = dict(FIXTURE['vms'][0], powerState='off')
        states = [r.state for r in checks.check_vm({}, vm) if hasattr(r, 'state')]
        self.assertNotIn(State.CRIT, states)
        states = [r.state for r in checks.check_vm({'expected_power': 'on'}, vm) if hasattr(r, 'state')]
        self.assertIn(State.CRIT, states)

    def fresh_vm(self):
        vm = dict(FIXTURE['vms'][0]); vm['stats'] = dict(vm['stats'])
        vm['stats']['ts'] = datetime.now(timezone.utc).isoformat()
        return vm

    def test_cpu_not_scaled(self):
        vm = self.fresh_vm(); vm['stats']['cpuUsage'] = 0.25
        rows = list(checks.check_vm_metrics('CPU', {}, vm))
        value = next(r.args[1] for r in rows if r.args and r.args[0] == 'morpheus_vm_cpu_percent')
        self.assertEqual(value, 0.25)

    def test_multicore_cpu_above_100_is_not_unknown_or_clamped(self):
        vm = self.fresh_vm(); vm['stats']['cpuUsage'] = 108.37176753233156
        rows = list(checks.check_vm_metrics('CPU', {}, vm))
        metric = next(r for r in rows if r.args and r.args[0] == 'morpheus_vm_cpu_percent')
        self.assertEqual(metric.args[1], 108.37176753233156)
        self.assertEqual(metric.boundaries, (0, None))
        self.assertFalse(any(getattr(r, 'state', None) == State.UNKNOWN for r in rows))
        self.assertTrue(any(getattr(r, 'state', None) == State.CRIT for r in rows))

    def test_cpu_shows_virtual_cpu_count(self):
        vm = self.fresh_vm(); vm['stats']['cpuUsage'] = 12.5
        for cores, text in ((4, '4 virtual CPUs'), (1, '1 virtual CPU'), (8.0, '8 virtual CPUs')):
            vm['maxCores'] = cores
            summaries = [r.summary for r in checks.check_vm_metrics('CPU', {}, vm) if hasattr(r, 'summary')]
            self.assertIn(text, summaries)
        for cores in (None, 0, -2, 2.5, True, 'x', float('nan')):
            vm['maxCores'] = cores
            rows = list(checks.check_vm_metrics('CPU', {}, vm))
            self.assertFalse(any('virtual CPU' in getattr(r, 'summary', '') for r in rows))
            self.assertTrue(all(r.state == State.OK for r in rows if hasattr(r, 'state')))
        vm.pop('maxCores')
        rows = list(checks.check_vm_metrics('CPU', {}, vm))
        self.assertTrue(all(r.state == State.OK for r in rows if hasattr(r, 'state')))

    def test_cpu_levels_use_api_scale(self):
        vm = self.fresh_vm(); vm['stats']['cpuUsage'] = 108.37
        rows = list(checks.check_vm_metrics('CPU', {'warn': 180, 'crit': 190}, vm))
        self.assertTrue(all(r.state == State.OK for r in rows if hasattr(r, 'state')))

    def test_invalid_cpu_still_unknown(self):
        for value in (None, -1, True, float('nan'), float('inf')):
            vm = self.fresh_vm(); vm['stats']['cpuUsage'] = value
            rows = list(checks.check_vm_metrics('CPU', {}, vm))
            self.assertTrue(any(getattr(r, 'state', None) == State.UNKNOWN for r in rows))

    def test_other_percentages_keep_upper_bound(self):
        rows = list(checks.percent(108, 'memory', 'Memory'))
        self.assertTrue(any(getattr(r, 'state', None) == State.UNKNOWN for r in rows))

    def test_detail_snapshot_preserves_original_timestamp_and_whitelist(self):
        vm = self.fresh_vm()
        original_ts = vm['stats']['ts']
        vm['stats'] = {'ts': original_ts, 'maxMemory': 100}
        detail_stats = dict(FIXTURE['vms'][0]['stats'], ts='2026-10-29T10:00:00Z', secret='SECRET')
        api = types.SimpleNamespace(get=lambda path: {'server': {'id': vm['id'], 'stats': detail_stats}, 'stats': {'secret': 'SECRET'}})
        agent.complete_vm_stats(api, [vm])
        self.assertEqual(vm['stats_source'], 'detail')
        self.assertEqual(vm['stats']['ts'], '2026-10-29T10:00:00Z')
        self.assertNotIn('SECRET', json.dumps(vm))

    def test_detail_failure_keeps_inventory_and_list_readings(self):
        vm = self.fresh_vm(); vm['stats'].pop('usedMemory')
        previous = dict(vm['stats'])
        def fail(path): raise agent.CollectionError('SECRET')
        agent.complete_vm_stats(types.SimpleNamespace(get=fail), [vm])
        self.assertEqual(vm['stats'], previous)
        self.assertEqual(vm['stats_detail_status'], 'detail request failed')
        self.assertNotIn('SECRET', json.dumps(vm))

    def test_complete_vm_does_not_need_detail(self):
        vm = self.fresh_vm()
        with patch.object(agent.API, 'get', side_effect=AssertionError('unexpected lookup')):
            agent.complete_vm_stats(types.SimpleNamespace(), [vm])
        self.assertEqual(vm['stats_source'], 'list')

    def test_wrong_detail_id_is_rejected(self):
        vm = self.fresh_vm(); vm['stats'].pop('usedMemory')
        api = types.SimpleNamespace(get=lambda path: {'server': {'id': 999, 'stats': FIXTURE['vms'][0]['stats']}})
        agent.complete_vm_stats(api, [vm])
        self.assertNotIn('usedMemory', vm['stats'])
        self.assertEqual(vm['stats_detail_status'], 'invalid detail identity')

    def test_detail_does_not_mix_two_incomplete_samples(self):
        vm = self.fresh_vm(); vm['stats'].pop('usedMemory')
        stats = dict(vm['stats'], usedMemory=123)
        stats.pop('cpuUsage')
        api = types.SimpleNamespace(get=lambda path: {'server': {'id': vm['id'], 'stats': stats}})
        agent.complete_vm_stats(api, [vm])
        self.assertNotIn('usedMemory', vm['stats'])
        self.assertIn('cpuUsage', vm['stats'])

    def test_detail_uses_remaining_budget_without_fixed_limit(self):
        calls = []
        def get(path):
            calls.append(path)
            return {'server': {'id': path.split('/')[-1], 'stats': {}}}
        vms = [{'id': i, 'powerState': 'on', 'stats': {}} for i in range(20)]
        agent.complete_vm_stats(types.SimpleNamespace(get=get), vms)
        self.assertEqual(sorted(calls), sorted('servers/%d' % i for i in range(20)))
        self.assertNotIn('budget', vms[-1]['stats_detail_status'])
        calls.clear()
        agent.complete_vm_stats(types.SimpleNamespace(get=get, deadline=agent.time.monotonic() + agent.DETAIL_RESERVE - 1), vms)
        self.assertEqual(calls, [])
        self.assertIn('budget', vms[-1]['stats_detail_status'])
        calls.clear()
        agent.complete_vm_stats(types.SimpleNamespace(get=get, deadline=agent.time.monotonic() + agent.DETAIL_RESERVE + 5), vms)
        self.assertEqual(len(calls), 20)

    def test_detail_rotation_prefers_least_recently_queried(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = agent.VMStatsCache(pathlib.Path(directory))
            cache.write_rotation({'1': 100.0, '2': 50.0, '3': 200.0})
            calls = []
            def get(path):
                calls.append(path)
                return {'server': {'id': path.split('/')[-1], 'stats': {}}}
            api = types.SimpleNamespace(get=get, vm_stats_cache=cache)
            vms = [{'id': i, 'powerState': 'on', 'stats': {}} for i in (1, 2, 3, 4)]
            with patch.object(agent, 'DETAIL_WORKERS', 1):
                agent.complete_vm_stats(api, vms)
            self.assertEqual(calls, ['servers/4', 'servers/2', 'servers/1', 'servers/3'])
            rotation = cache.read_rotation()
            self.assertEqual(set(rotation), {'1', '2', '3', '4'})
            self.assertTrue(all(value > 200.0 for value in rotation.values()))

    def test_data_age_is_detail_while_ok_and_summary_on_warn(self):
        vm = self.fresh_vm(); vm['stats']['ts'] = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
        vm['metric_snapshots'] = {'CPU': {'source': 'detail', 'stats': dict(vm['stats'])}}
        rows = list(checks.check_vm_metrics('CPU', {}, vm))
        age_rows = [r for r in rows if 'Data age' in (getattr(r, 'summary', '') or getattr(r, 'notice', ''))]
        self.assertEqual(len(age_rows), 1)
        self.assertFalse(getattr(age_rows[0], 'summary', ''))
        self.assertEqual(age_rows[0].state, State.OK)
        self.assertTrue(getattr(rows[0], 'summary', '').startswith('Usage'))
        vm['metric_snapshots']['CPU']['stats']['ts'] = (datetime.now(timezone.utc) - timedelta(seconds=1000)).isoformat()
        rows = list(checks.check_vm_metrics('CPU', {}, vm))
        warn = [r for r in rows if 'Data age' in getattr(r, 'summary', '')]
        self.assertEqual(len(warn), 1)
        self.assertEqual(warn[0].state, State.WARN)

    def test_stale_data_shows_age_and_no_values(self):
        vm = self.fresh_vm()
        vm['metric_snapshots'] = {'CPU': {'source': 'detail', 'stats': dict(vm['stats'], ts=(datetime.now(timezone.utc) - timedelta(seconds=4000)).isoformat())}}
        rows = list(checks.check_vm_metrics('CPU', {}, vm))
        self.assertTrue(any(getattr(r, 'summary', '') == 'no current values' for r in rows))
        self.assertTrue(any(getattr(r, 'state', None) == State.CRIT and 'Data age' in getattr(r, 'summary', '') for r in rows))
        self.assertFalse(any(r.args and r.args[0] == 'morpheus_vm_cpu_percent' for r in rows))

    def test_list_values_without_timestamp_are_labelled(self):
        vm = self.fresh_vm(); vm['stats'].pop('ts')
        api = types.SimpleNamespace(get=lambda path: self.fail('no detail lookup expected'))
        agent.complete_vm_stats(api, [vm])
        sample = vm['metric_snapshots']['CPU']
        self.assertEqual((sample['source'], sample['origin']), ('untimed', 'list'))
        self.assertNotIn('ts', sample['stats'])
        rows = list(checks.check_vm_metrics('CPU', {}, vm))
        texts = [getattr(r, 'summary', '') or getattr(r, 'notice', '') for r in rows]
        self.assertTrue(any('no Morpheus timestamp' in t and 'collection time' in t for t in texts))
        self.assertTrue(any(r.args and r.args[0] == 'morpheus_vm_cpu_percent' for r in rows))

    def test_untimed_values_are_cached_with_their_collection_time(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = agent.VMStatsCache(pathlib.Path(directory))
            vm = self.fresh_vm(); vm['stats'].pop('ts')
            api = types.SimpleNamespace(get=lambda path: self.fail('no detail lookup expected'), vm_stats_cache=cache)
            agent.complete_vm_stats(api, [vm])
            agent.retain_vm_stats(api, [vm])
            stored = cache.read(vm['id'])
            self.assertEqual(stored['groups'], {})
            collected_at = vm['metric_snapshots']['CPU']['collected_at']
            self.assertEqual(stored['untimed']['CPU']['collected_at'], collected_at)
            self.assertNotIn('ts', stored['untimed']['CPU']['stats'])
            # Next run: the API omits the metric; the old untimed value fills the gap
            # and keeps its original collection time.
            later = self.fresh_vm(); later['stats'] = {k: v for k, v in later['stats'].items() if k in ('maxMemory', 'maxStorage')}
            later['powerState'] = 'on'
            api_later = types.SimpleNamespace(get=lambda path: {'server': {'id': later['id'], 'stats': {}}}, vm_stats_cache=cache)
            agent.complete_vm_stats(api_later, [later])
            agent.retain_vm_stats(api_later, [later])
            sample = later['metric_snapshots']['CPU']
            self.assertEqual((sample['source'], sample['origin'], sample['collected_at']), ('cache', 'untimed', collected_at))
            rows = list(checks.check_vm_metrics('CPU', {}, later))
            texts = [getattr(r, 'summary', '') or getattr(r, 'notice', '') for r in rows]
            self.assertTrue(any('without Morpheus timestamp' in t and 'collection time' in t for t in texts))
            self.assertFalse(any(getattr(r, 'state', None) == State.UNKNOWN for r in rows))

    def test_missing_group_without_baseline_is_explicit(self):
        vm = self.fresh_vm(); vm['stats'].pop('usedMemory')
        api = types.SimpleNamespace(get=lambda path: {'server': {'id': vm['id'], 'stats': {}}})
        agent.complete_vm_stats(api, [vm])
        rows = list(checks.check_vm_metrics('Memory', {}, vm))
        texts = ' '.join(getattr(r, 'summary', '') for r in rows)
        self.assertIn('no previous sample', texts)
        self.assertNotIn('Missing/invalid data timestamp', texts)

    def test_snapshots_are_collected_in_parallel_with_limit_and_budget(self):
        import threading, time as _time
        active = []; peak = [0]; lock = threading.Lock()
        def get(path, **query):
            with lock:
                active.append(path); peak[0] = max(peak[0], len(active))
            _time.sleep(0.02)
            with lock:
                active.remove(path)
            if path == 'servers/3/snapshots':
                raise agent.CollectionError('servers/3/snapshots: HTTP 500')
            return {'snapshots': [{'id': 1, 'name': 's', 'secret': 'x'}]}
        vms = [{'id': i} for i in range(1, 103)]
        api = types.SimpleNamespace(get=get)
        result = agent.collect_extensions(api, vms, {}, {'snapshots': True})
        self.assertGreater(peak[0], 1)
        self.assertEqual(vms[0]['snapshots'], {'success': True, 'data': [{'id': 1, 'name': 's'}]})
        self.assertFalse(vms[2]['snapshots']['success'])
        self.assertIn('limited to 100', vms[100]['snapshots']['error'])
        self.assertIn('servers/3/snapshots: HTTP 500', result['errors'])
        self.assertIn('Snapshot collection limited to 100 VMs per run', result['errors'])
        vms = [{'id': i} for i in range(1, 4)]
        api = types.SimpleNamespace(get=lambda *a, **k: self.fail('budget exhausted'), deadline=_time.monotonic())
        result = agent.collect_extensions(api, vms, {}, {'snapshots': True})
        self.assertTrue(all(vm['snapshots']['error'] == agent.SNAPSHOT_SKIPPED for vm in vms))
        self.assertIn(agent.SNAPSHOT_SKIPPED + ' for 3 VMs', result['errors'])

    def test_storage_usage_above_capacity_has_no_percentage(self):
        vm = self.fresh_vm(); vm['stats']['usedStorage'] = 10 * vm['stats']['maxStorage']
        rows = list(checks.check_vm_metrics('Storage', {}, vm))
        self.assertFalse(any(r.args and r.args[0] == 'morpheus_vm_storage_percent' for r in rows))
        self.assertTrue(any('no utilization percentage' in getattr(r, 'notice', '') for r in rows))
        self.assertTrue(all(getattr(r, 'state', State.OK) == State.OK for r in rows))
        vm['stats']['usedStorage'] = vm['stats']['maxStorage'] // 2
        rows = list(checks.check_vm_metrics('Storage', {}, vm))
        percent = [r for r in rows if r.args and r.args[0] == 'morpheus_vm_storage_percent']
        self.assertEqual(len(percent), 1)

    def test_detail_invalid_timestamp_is_labelled_untimed(self):
        for timestamp in (None, 'bad', '2026-10-29T10:00:00'):
            vm = self.fresh_vm(); vm['stats'].pop('usedMemory')
            stats = dict(FIXTURE['vms'][0]['stats'], ts=timestamp)
            api = types.SimpleNamespace(get=lambda path: {'server': {'id': vm['id'], 'stats': stats}})
            agent.complete_vm_stats(api, [vm])
            self.assertNotIn('usedMemory', vm['stats'])
            self.assertEqual(vm['stats_detail_status'], 'detail values without Morpheus timestamp selected')
            memory = vm['metric_snapshots']['Memory']
            self.assertEqual((memory['source'], memory['origin']), ('untimed', 'detail'))

    def test_stale_data_no_cpu_metric(self):
        vm = self.fresh_vm(); vm['stats']['ts'] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        rows = list(checks.check_vm_metrics('CPU', {}, vm))
        self.assertTrue(any(getattr(r, 'state', None) == State.CRIT for r in rows))
        self.assertFalse(any(r.args and r.args[0] == 'morpheus_vm_cpu_percent' for r in rows))

    def test_missing_memory_unknown(self):
        vm = self.fresh_vm(); vm['stats'].pop('usedMemory')
        rows = list(checks.check_vm_metrics('Memory', {}, vm))
        self.assertTrue(any(getattr(r, 'state', None) == State.UNKNOWN for r in rows))

    def test_jvm_fraction(self):
        rows = list(checks.check_platform('memory', {}, FIXTURE['health']))
        value = next(r.args[1] for r in rows if r.args and r.args[0] == 'morpheus_jvm_percent')
        self.assertAlmostEqual(value, 76.41970982)

if __name__ == '__main__': unittest.main()
