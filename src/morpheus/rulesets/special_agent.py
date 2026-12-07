# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Pawel Wladzinski <pawel.wladzinski@vayana.pl>
# Copyright (c) 2026 Alex Wilms (fork, modified; https://github.com/Gulaschcowboy/checkmk-hpe-morpheus)
from cmk.rulesets.v1 import Help, Label, Title
from cmk.rulesets.v1.form_specs import (
    BooleanChoice, CascadingSingleChoice, CascadingSingleChoiceElement, DefaultValue, Dictionary, DictElement,
    FixedValue, Integer, List, Password, String, SingleChoice, SingleChoiceElement, migrate_to_password, validators,
)
from cmk.rulesets.v1.rule_specs import SpecialAgent, Topic


def form():
    return Dictionary(elements={
        'url': DictElement(required=True, parameter_form=String(
            title=Title('Morpheus URL'),
            custom_validate=(validators.LengthInRange(min_value=9),))),
        'token': DictElement(required=True, parameter_form=Password(
            title=Title('API bearer token'), migrate=migrate_to_password)),
        'oauth_refresh': DictElement(parameter_form=Dictionary(
            title=Title('Automatically renew API tokens (OAuth refresh token)'),
            help_text=Help('Enter a matching access/refresh token pair from the same Morpheus API key. '
                           'The polling site saves the rotated credentials privately and renews at least daily. '
                           'Does not require access to OAuth client administration. '
                           'Expired/revoked refresh tokens still require a new pair.'),
            elements={
                'refresh_token': DictElement(required=True, parameter_form=Password(
                    title=Title('Initial refresh token'), migrate=migrate_to_password)),
                'client_id': DictElement(required=True, parameter_form=String(
                    title=Title('OAuth client ID'), prefill=DefaultValue('morph-api'),
                    custom_validate=(validators.LengthInRange(min_value=1, max_value=200),))),
                'client_secret': DictElement(parameter_form=Password(
                    title=Title('OAuth client secret (only if required by the client)'),
                    migrate=migrate_to_password)),
            })),
        'insecure': DictElement(parameter_form=BooleanChoice(
            title=Title('Disable TLS certificate verification'), label=Label('Accept self-signed/untrusted certificate'))),
        'skip_infrastructure': DictElement(parameter_form=BooleanChoice(
            title=Title('Disable infrastructure collection (datastores, clusters and hypervisors)'))),
        'hardware_details': DictElement(parameter_form=BooleanChoice(
            title=Title('Discover individual hardware sensors'),
            help_text=Help('May create hundreds of services on the API source host. The hardware summary is always collected.'))),
        'collect_snapshots': DictElement(parameter_form=BooleanChoice(title=Title('Collect VM snapshots'),
            help_text=Help('Adds one GET per VM, up to 100 VMs per run and within the collector time budget. Failed requests remain unavailable, not zero snapshots.'))),
        'collect_volumes': DictElement(parameter_form=BooleanChoice(title=Title('Discover individual API volumes'),
            help_text=Help('Volume state and API capacity/usedStorage are informational inventory data. They do not verify guest filesystem fullness.'))),
        'collect_virtual_switches': DictElement(parameter_form=BooleanChoice(title=Title('Collect virtual switches and per-host uplinks'),
            help_text=Help('Requires infrastructure collection. Checks configuration realization/sync status, not physical NIC carrier, LACP health or error counters.'))),
        'collect_alarms': DictElement(required=True, parameter_form=BooleanChoice(title=Title('Collect appliance/account-wide health alarms'), prefill=DefaultValue(True),
            help_text=Help('The source summary includes all API-visible appliance/account alarms, regardless of the cloud filter. VM alarms are matched by server ID.'))),
        'collect_license': DictElement(required=True, parameter_form=BooleanChoice(title=Title('Collect appliance license expiration and capacity'), prefill=DefaultValue(True),
            help_text=Help('License data is appliance/account-wide and may require additional read permission.'))),
        'timeout': DictElement(parameter_form=Integer(title=Title('Timeout per HTTP request'),
            prefill=DefaultValue(20), custom_validate=(validators.NumberInRange(min_value=1, max_value=45),))),
        'zone_id': DictElement(parameter_form=Integer(title=Title('Restrict infrastructure and VMs to cloud ID'),
            help_text=Help('Omit to include all clouds visible to the API account. Enter the cloud ID from the target appliance.'),
            custom_validate=(validators.NumberInRange(min_value=1),))),
        'vm_clouds': DictElement(parameter_form=CascadingSingleChoice(
            title=Title('Clouds for VM piggyback data'),
            help_text=Help('Restricts only the VM piggyback data. Clouds, clusters, hypervisors and datastores of all '
                           'clouds stay monitored. Enter cloud names as shown in Morpheus (case-insensitive) or cloud IDs. '
                           'Names that match no cloud raise a warning on the Morpheus API service.'),
            prefill=DefaultValue('all'),
            elements=[
                CascadingSingleChoiceElement(name='all', title=Title('All clouds'),
                    parameter_form=FixedValue(value=None, label=Label('VM piggyback data for all clouds'))),
                CascadingSingleChoiceElement(name='include', title=Title('Only these clouds'),
                    parameter_form=List(element_template=String(title=Title('Cloud name or ID'),
                        custom_validate=(validators.LengthInRange(min_value=1),)),
                        custom_validate=(validators.LengthInRange(min_value=1),))),
                CascadingSingleChoiceElement(name='exclude', title=Title('All clouds except these'),
                    parameter_form=List(element_template=String(title=Title('Cloud name or ID'),
                        custom_validate=(validators.LengthInRange(min_value=1),)),
                        custom_validate=(validators.LengthInRange(min_value=1),))),
            ])),
        'name_mode': DictElement(required=True, parameter_form=SingleChoice(
            title=Title('Piggyback host identity'), prefill=DefaultValue('id'),
            help_text=Help('ID mode yields morpheus-vm-<server-id>; name modes use the Morpheus value unchanged. '
                           'To rename piggybacked hosts, use the Checkmk rule "Hostname translation for piggybacked hosts" '
                           'on the API source host.'),
            elements=[
                SingleChoiceElement(name='id', title=Title('Stable Morpheus server ID')),
                SingleChoiceElement(name='name', title=Title('VM name (must be unique)')),
                SingleChoiceElement(name='hostname', title=Title('Guest hostname (must be unique)'))])),
    },
        # Removed option; keep existing rules loadable. Use "Hostname translation for piggybacked hosts".
        ignored_elements=('prefix',),
    )

rule_spec_morpheus = SpecialAgent(name='morpheus', title=Title('HPE Morpheus'),
    topic=Topic.CLOUD, parameter_form=form)
