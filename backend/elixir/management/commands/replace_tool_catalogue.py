import json
import re
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from elixir import models
from elixirapp.environment import is_production


RESOURCE_FIELDS = (
    'biotoolsID', 'name', 'description', 'homepage', 'cost', 'accessibility',
    'maturity', 'license', 'confidence_flag', 'homepage_status', 'elixir_badge',
    'additionDate',
)
SIMPLE_LISTS = (
    ('version', models.Version, 'version'),
    ('toolType', models.ToolType, 'name'),
    ('operatingSystem', models.OperatingSystem, 'name'),
    ('language', models.Language, 'name'),
    ('collectionID', models.CollectionID, 'name'),
    ('elixirPlatform', models.ElixirPlatform, 'elixirPlatform'),
    ('elixirNode', models.ElixirNode, 'elixirNode'),
    ('elixirCommunity', models.ElixirCommunity, 'elixirCommunity'),
)
OBJECT_LISTS = (
    ('topic', models.Topic, ('uri', 'term')),
    ('otherID', models.OtherID, ('type', 'value', 'version')),
    ('download', models.Download, ('url', 'type', 'note', 'version')),
    ('relation', models.Relation, ('biotoolsID', 'type')),
)
TYPED_LISTS = (
    ('link', models.Link, models.LinkType, ('url', 'note')),
    ('documentation', models.Documentation, models.DocumentationType, ('url', 'note')),
    ('publication', models.Publication, models.PublicationType, ('doi', 'pmid', 'pmcid', 'note', 'version')),
)
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.~-]{0,99}')


def fields(data, names):
    return {name: data[name] for name in names if name in data}


def insert_items(model, items, column, **parent):
    model.objects.bulk_create([model(**parent, **{column: item}) for item in items])


def insert_objects(model, items, names, **parent):
    model.objects.bulk_create([model(**parent, **fields(item, names)) for item in items])


def insert_functions(resource, functions):
    for entry in functions:
        function = models.Function.objects.create(resource=resource, **fields(entry, ('note', 'cmd')))
        insert_objects(models.Operation, entry.get('operation') or [], ('uri', 'term'), function=function)
        for direction, model in (('input', models.Input), ('output', models.Output)):
            for item in entry.get(direction) or []:
                data = models.Data.objects.create(**fields(item['data'], ('uri', 'term'))) if item.get('data') else None
                io = model.objects.create(function=function, data=data)
                insert_objects(models.Format, item.get('format') or [], ('uri', 'term'), **{direction: io})


def insert_tool(entry, owner, permission):
    identifier = entry['biotoolsID']
    resource = models.Resource.objects.create(
        owner=owner, editPermission=permission, biotoolsCURIE=f'biotools:{identifier}',
        was_id_validated=entry.get('validated', 0), **fields(entry, RESOURCE_FIELDS),
    )
    if entry.get('lastUpdate'):
        models.Resource.objects.filter(pk=resource.pk).update(lastUpdate=entry['lastUpdate'])
    for key, model, column in SIMPLE_LISTS:
        insert_items(model, entry.get(key) or [], column, resource=resource)
    for key, model, names in OBJECT_LISTS:
        insert_objects(model, entry.get(key) or [], names, resource=resource)
    for key, model, type_model, names in TYPED_LISTS:
        for item in entry.get(key) or []:
            row = model(resource=resource, **fields(item, names))
            if model is models.Publication:
                # Preserve citation identifiers without fetching enrichment.
                row._preserve_metadata = True
            row.save()
            insert_items(type_model, item.get('type') or [], 'type', **{key: row})
    for item in entry.get('credit') or []:
        credit = models.Credit.objects.create(
            resource=resource, **fields(item, ('name', 'url', 'orcidid', 'gridid', 'rorid', 'fundrefid', 'typeEntity', 'note')),
        )
        insert_items(models.CreditTypeRole, item.get('typeRole') or [], 'typeRole', credit=credit)
    insert_functions(resource, entry.get('function') or [])


def read_snapshot(path):
    with path.open(encoding='utf-8') as source:
        snapshot = json.load(source)
    if isinstance(snapshot, dict):
        entries = snapshot.get('list')
        if (not isinstance(entries, list) or snapshot.get('count') != len(entries)
                or snapshot.get('next') or snapshot.get('previous')):
            raise CommandError('Expected a complete export with matching count and no pagination links.')
    else:
        entries = snapshot
    if not isinstance(entries, list) or not entries:
        raise CommandError('The snapshot must contain at least one public tool.')

    identifiers = set()
    for entry in entries:
        identifier = entry.get('biotoolsID') if isinstance(entry, dict) else None
        if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier):
            raise CommandError('Every tool must have a valid bio.tools identifier.')
        key = identifier.lower()
        if key in identifiers:
            raise CommandError(f'Duplicate bio.tools identifier: {identifier}')
        identifiers.add(key)
        if any(not isinstance(entry.get(name), str) or not entry[name] for name in ('name', 'homepage', 'description')):
            raise CommandError(f'{identifier} is missing a name, homepage, or description.')
    return entries, identifiers


class Command(BaseCommand):
    help = 'Replace the staging tool catalogue from a public bio.tools JSON snapshot.'

    def add_arguments(self, parser):
        parser.add_argument('snapshot', type=Path)
        parser.add_argument('--apply', action='store_true', help='Replace tools after checking the snapshot.')
        parser.add_argument('--owner', help='Existing staging username to own the imported tools.')
        parser.add_argument('--expect-database', help='Name of the staging MySQL database to replace tools in.')

    def handle(self, *args, **options):
        try:
            entries, identifiers = read_snapshot(options['snapshot'])
        except (OSError, ValueError) as exc:
            raise CommandError(f'Could not read snapshot: {exc}') from exc
        self.stdout.write(f'Found {len(entries):,} distinct tool records.')
        if not options['apply']:
            self.stdout.write('Snapshot count and IDs checked. Use --apply to replace the catalogue.')
            return

        if is_production():
            raise CommandError('Catalogue replacement is for a staging deployment.')
        if connection.vendor != 'mysql' or options['expect_database'] != connection.settings_dict['NAME']:
            raise CommandError('Pass the configured staging MySQL database name with --expect-database.')
        owner = get_user_model().objects.filter(username=options['owner']).first()
        if owner is None:
            raise CommandError('Pass an existing staging user with --owner.')

        with transaction.atomic():
            self.replace_catalogue(entries, identifiers, owner)
        self.stdout.write(self.style.SUCCESS(f'Imported {len(entries):,} tools. Rebuild staging Elasticsearch before reopening the site.'))

    def replace_catalogue(self, entries, identifiers, owner):
        old_tools = models.Resource.objects.all()
        # A tool can have several historical rows. Keep the existing identifier
        # reservations, and reserve any imported IDs the staging DB has not seen.
        reserved = {value.lower() for value in models.ResourceIdentifier.objects.values_list('identifier', flat=True)}
        models.ResourceIdentifier.objects.bulk_create(
            [models.ResourceIdentifier(identifier=key) for key in sorted(identifiers - reserved)], batch_size=1000,
        )
        while old_ids := list(old_tools.order_by('pk').values_list('pk', flat=True)[:1000]):
            old_tools.filter(pk__in=old_ids).delete()

        for number, entry in enumerate(entries, 1):
            # Give each tool its own permission record so edits stay independent.
            permission = models.EditPermission.objects.create(type='private')
            insert_tool(entry, owner, permission)
            if number % 1000 == 0:
                self.stdout.write(f'Loaded {number:,}/{len(entries):,} tools in the transaction.')
