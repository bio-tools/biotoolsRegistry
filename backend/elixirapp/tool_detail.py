import re
from urllib.parse import quote

from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.views.decorators.http import require_safe
from django.views.decorators.cache import never_cache

from elixir.queries import get_tool_detail, ToolNotFound
from elixir.serializers import ResourceSerializer
from elixir.resource_ui import SchemaUnavailable, public_fields, resource_descriptor
from elixirapp.resource_editor import can_edit, can_manage_permissions
from elixirapp.rsec import tool_links


def publication_identifiers(publication):
    doi = re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', (publication.doi or '').strip(), flags=re.I)
    pmid = (publication.pmid or '').strip()
    return {
        'doi': doi if re.fullmatch(r'''10\.\d{4,9}/[^\s<>"']+''', doi, flags=re.I) else '',
        'pmid': pmid if re.fullmatch(r'[0-9]+', pmid) else '',
    }


def elixir_badges(mask):
    return [(label, url, logo) for bit, label, url, logo in (
        (1, 'ELIXIR Deposition Database', 'https://elixir-europe.org/platforms/data/elixir-deposition-databases', 'edd.png'),
        (2, 'ELIXIR Core Data Resource', 'https://elixir-europe.org/platforms/data/core-data-resources', 'cdr.png'),
        (4, 'Recommended Interoperability Resource', 'https://elixir-europe.org/platforms/interoperability/rir-selection', 'rir.png'),
    ) if isinstance(mask, int) and 0 < mask < 8 and mask & bit]


def public_values(value, field):
    if isinstance(value, dict) and field['kind'] == 'object':
        return {name: public_values(item, child) for name, item in value.items()
                if (child := field.get('fields', {}).get(name)) and child.get('public')}
    if isinstance(value, list) and field['kind'] == 'array':
        return [public_values(item, field['item']) for item in value]
    return value


def function_sections(data, field):
    handled = {f'function.{parent}.{leaf}' for parent in ('operation', 'input.data', 'input.format', 'output.data', 'output.format')
               for leaf in ('uri', 'term')}
    handled.add('function.note')
    return [
        {'record': function, 'extra': public_fields(function, field['item'], handled=handled)}
        for function in public_values(data.get('function') or [], field)
        if isinstance(function, dict)
    ]


@require_safe
@never_cache
def detail(request, identifier):
    try:
        tool = get_tool_detail(identifier)
    except ToolNotFound as exc:
        raise Http404 from exc
    path = '/' + quote(tool.biotoolsID, safe='')
    canonical = getattr(request, 'canonical', False)
    if canonical and request.path != path:
        query = request.META.get('QUERY_STRING', '')
        return HttpResponseRedirect(path + ('?' + query if query else ''))
    badges = elixir_badges(tool.elixir_badge)
    try:
        descriptor = resource_descriptor()
    except SchemaUnavailable:
        return render(request, 'html/schema_unavailable.html', status=503)
    data = ResourceSerializer(tool).data
    fields = descriptor['contract']['fields']
    specialized = {'name', 'description', 'homepage', 'biotoolsID', 'biotoolsCURIE', 'topic', 'function', 'publication',
                   'owner', 'additionDate', 'lastUpdate', 'confidence_flag', 'elixir_badge'}
    if any(not fields[name]['public'] for name in specialized):
        return render(request, 'html/schema_unavailable.html', status=503)
    metadata = public_fields(data, descriptor['contract'], handled=specialized)
    functions = function_sections(data, fields['function'])
    publication_paths = {'publication.' + path for path in ('doi', 'pmid', 'pmcid', 'type', 'version', 'note',
        'metadata.title', 'metadata.authors.name', 'metadata.journal', 'metadata.date', 'metadata.abstract',
        'metadata.citationCount')}
    publications = [{'record': record, 'identifiers': publication_identifiers(record),
                     'extra': public_fields(value, fields['publication']['item'], handled=publication_paths)}
                    for record, value in zip(tool.publication.all(), data.get('publication') or [])]
    ecosystem = tool_links(tool.biotoolsID)
    if ecosystem:
        existing = {(item.get('url') or '').rstrip('/') for field in ('link', 'download', 'documentation')
                    for item in data.get(field) or [] if isinstance(item, dict)}
        ecosystem['services'] = {service: [link for link in links if link['url'].rstrip('/') not in existing]
                                 for service, links in ecosystem['services'].items()}
        ecosystem['services'] = {service: links for service, links in ecosystem['services'].items() if links}
    return render(request, 'html/tool_detail.html', {
        'tool': tool, 'edit_url': path + '/edit',
        'canonical_url': request.build_absolute_uri(path),
        'api_url': '/api/t' + path, 'badges': badges, 'can_edit': can_edit(request.user, tool),
        'can_manage': request.user.is_authenticated and can_manage_permissions(request.user, tool),
        'schema_fields': fields, 'schema_revision': descriptor['revision'],
        'functions': functions, 'publications': publications, 'ecosystem': ecosystem,
        'rrids': [item.value for item in tool.otherID.all() if (item.type or '').lower() == 'rrid']
                 if fields.get('otherID', {}).get('public') else [],
        'has_publication_metrics': any(entry['identifiers']['doi'] or entry['identifiers']['pmid'] for entry in publications),
        'has_publication_doi': any(entry['identifiers']['doi'] for entry in publications),
        'metadata_sections': [node for node in metadata if 'entries' in node],
        'metadata_facts': [node for node in metadata if 'entries' not in node],
    })
