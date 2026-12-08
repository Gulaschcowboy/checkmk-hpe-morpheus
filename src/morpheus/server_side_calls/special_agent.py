# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Pawel Wladzinski <pawel.wladzinski@vayana.pl>
# Copyright (c) 2026 Alex Wilms (fork, modified; https://github.com/Gulaschcowboy/checkmk-hpe-morpheus)
from cmk.server_side_calls.v1 import SpecialAgentConfig, SpecialAgentCommand, noop_parser


def secret_argument(name, value):
    # Pass the Secret object itself, never value.unsafe(): the core replaces it
    # with a password-store reference "<id>:<file>" (2.4 and later), which the
    # agent resolves at runtime. No credential appears in ps or /proc/<pid>/cmdline.
    return [name + '-id', value]


def commands(params, host_config):
    args = ['--url', params['url'], *secret_argument('--token', params['token']),
            '--source-host', host_config.name,
            '--name-mode', params.get('name_mode', 'id'),
            '--timeout', str(params.get('timeout', 20))]
    if oauth := params.get('oauth_refresh'):
        args.extend(secret_argument('--refresh-token', oauth['refresh_token']))
        args.extend(['--client-id', oauth.get('client_id', 'morph-api')])
        if oauth.get('client_secret') is not None:
            args.extend(secret_argument('--client-secret', oauth['client_secret']))
    if params.get('skip_infrastructure'):
        args.append('--skip-infrastructure')
    if params.get('hardware_details'):
        args.append('--hardware-details')
    # Alarms and license cost one request each and are on unless explicitly disabled.
    defaults = {'alarms': True, 'license': True}
    for feature in ('snapshots', 'volumes', 'virtual_switches', 'alarms', 'license'):
        if params.get('collect_' + feature, defaults.get(feature, False)):
            args.append('--collect-' + feature.replace('_', '-'))
    if params.get('insecure'):
        args.append('--insecure')
    if params.get('zone_id'):
        args.extend(['--zone-id', str(params['zone_id'])])
    mode, clouds = params.get('vm_clouds') or ('all', None)
    if mode in ('include', 'exclude'):
        for cloud in clouds or []:
            args.append('--vm-cloud-' + mode + '=' + cloud)
    yield SpecialAgentCommand(command_arguments=args)

special_agent_morpheus = SpecialAgentConfig(name='morpheus',
    parameter_parser=noop_parser, commands_function=commands)
