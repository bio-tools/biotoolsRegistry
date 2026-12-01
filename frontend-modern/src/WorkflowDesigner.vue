<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue';
import EdamSelector from './EdamSelector.vue';
import ChoiceSelector from './ChoiceSelector.vue';
import WorkflowDiagram from './WorkflowDiagram.vue';
import { BrowserRequestError, browserRequest } from './browser-auth';
import { connect, readDraft, type Graph, type Step, type IO, type Term } from './workflow-graph';

type WorkspaceView = 'compose' | 'mine' | 'community';
type DraftSummary = { id: string; title: string; revision: string };
type WorkflowSummary = { id: string; title: string; author: string };
type Candidate = {
  resource: Step['resource'];
  function: Pick<Step['function'], 'id' | 'operations' | 'token'>;
  io: Pick<IO, 'data' | 'formats'> & { id: string | null; direction: Step['selection']['direction'] };
  evidence: Step['selection']['evidence'];
  referenceFingerprint: string;
  schemaRevision: string;
  vocabularyRevisions: Step['vocabularyRevisions'];
};

const graph = ref<Graph>({ version: 1, steps: [], connections: [] });
const data = ref<string[]>([]), format = ref<string[]>([]), operation = ref<string[]>([]);
const direction = ref('input'), related = ref(false), includeUnknown = ref(false);
const results = ref<Candidate[]>([]), next = ref<string | null>(null), error = ref(''), status = ref('');
const searched = ref(false), matchError = ref('');
const matchingTools = computed(() => {
  const tools = new Map<string, Candidate[]>();
  for (const item of results.value) {
    const entries = tools.get(item.resource.id);
    if (entries) entries.push(item);
    else tools.set(item.resource.id, [item]);
  }
  return [...tools.values()].map(items => ({ resource: items[0]!.resource, items }));
});
const loading = ref(false), dirty = ref(false), needsReview = ref<string[]>([]), connecting = ref(false);
const unreviewedEdges = ref<string[]>([]);
const from = ref(''), to = ref(''), reason = ref(''), editing = ref('');
const signedIn = ref(!!document.querySelector<HTMLMetaElement>('meta[name="session-user"]')?.content);
const title = ref('Untitled workflow'), drafts = ref<DraftSummary[]>([]), draftMore = ref(false), draftId = ref(''), revision = ref('');
const shared = ref(false), sharedLoading = ref(false), previewReady = ref(false), shareUrl = ref(''), saving = ref(false);
const published = ref(false), publicPreview = ref(false), sharing = ref(false);
const publicAuthor = ref('');
const view = ref<WorkspaceView>('compose');
const community = ref<WorkflowSummary[]>([]), communityMore = ref(false), communityLoading = ref(false);
const draftsLoading = ref(false);
const redactedDraft = ref(false);
const pendingCreate = ref('');
const serverGraph = ref(''), serverTitle = ref('');
const canShare = computed(() => !!draftId.value && JSON.stringify(graph.value) === serverGraph.value && title.value === serverTitle.value);
let searchSequence = 0;
const request = (url: string) => fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(10000) });
async function reconnect() {
  const sessionUrl = document.querySelector<HTMLMetaElement>('meta[name="session-url"]')?.content;
  if (!sessionUrl) throw new Error('The sign-in check is unavailable.');
  let session;
  try { session = await (await browserRequest(sessionUrl)).json(); }
  catch (cause) {
    if (cause instanceof BrowserRequestError && cause.status === 401) {
      signedIn.value = false;
      throw new Error('Your session ended. Sign in and reconnect; your design is unchanged.');
    }
    throw cause;
  }
  const user = document.querySelector<HTMLMetaElement>('meta[name="session-user"]');
  const csrf = document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]');
  if (!user || !csrf || typeof session.userId !== 'string' || typeof session.csrfToken !== 'string' ||
      !/^[a-zA-Z0-9]{64}$/.test(session.csrfToken)) throw new Error('The sign-in check failed.');
  if (user.content && user.content !== session.userId) throw new Error('The account changed. Download your work before reloading.');
  user.content = session.userId; csrf.content = session.csrfToken; signedIn.value = true;
}
async function reconnectAndList() {
  try { await reconnect(); error.value = ''; await listDrafts(); status.value = 'Signed in. Your current design is unchanged.'; }
  catch (cause) { error.value = cause instanceof Error ? cause.message : 'Could not reconnect. Your current design is unchanged.'; }
}
async function api(url: string, method = 'GET', body?: unknown, expected?: string, anonymous = false) {
  if (!anonymous && method !== 'GET') await reconnect();
  const csrf = document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content || '';
  const user = document.querySelector<HTMLMetaElement>('meta[name="session-user"]')?.content || '';
  const response = await fetch(url, { method, cache: 'no-store', signal: AbortSignal.timeout(10000),
    headers: { Accept: 'application/json', ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(method !== 'GET' ? { 'X-CSRFToken': csrf } : {}), ...(expected ? { 'If-Match': expected } : {}),
      ...(user && !anonymous ? { 'X-Biotools-User': user } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body) });
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 401) signedIn.value = false;
    const notes = result.notes?.map((item: { note: string }) => item.note).filter(Boolean).join('; ');
    throw new Error((result.error?.message || 'The request failed. Your current draft is unchanged.') + (notes ? ` Saved notes: ${notes}` : ''));
  }
  return result;
}
async function listDrafts(append = false) {
  if (!signedIn.value || draftsLoading.value) return;
  draftsLoading.value = true;
  try {
    const body = await api('/_workflow/designs/?' + new URLSearchParams({ offset: String(append ? drafts.value.length : 0) }));
    drafts.value = append ? [...drafts.value, ...body.items] : body.items; draftMore.value = body.more;
  }
  catch (cause) { error.value = cause instanceof Error ? cause.message : 'Could not load drafts.'; }
  finally { draftsLoading.value = false; }
}
async function listCommunity(append = false) {
  if (communityLoading.value) return;
  communityLoading.value = true;
  error.value = '';
  try {
    const body = await api('/_workflow/public/?' + new URLSearchParams({ offset: String(append ? community.value.length : 0) }));
    community.value = append ? [...community.value, ...body.items] : body.items;
    communityMore.value = body.more;
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Could not load community workflows.'; }
  finally { communityLoading.value = false; }
}
function showView(next: WorkspaceView) {
  if (view.value !== next) { error.value = ''; status.value = ''; }
  view.value = next;
  const url = new URL(location.href);
  if (next === 'compose') url.searchParams.delete('view'); else url.searchParams.set('view', next);
  history.replaceState(history.state, '', url);
  if (next === 'mine') listDrafts();
  if (next === 'community') listCommunity();
}
async function newWorkflow() {
  if (saving.value || (dirty.value && !window.confirm('Start a new design and discard the current unsaved changes?'))) return;
  graph.value = { version: 1, steps: [], connections: [] };
  title.value = 'Untitled workflow';
  draftId.value = ''; revision.value = ''; pendingCreate.value = ''; shareUrl.value = '';
  serverGraph.value = ''; serverTitle.value = ''; published.value = false; redactedDraft.value = false;
  needsReview.value = []; unreviewedEdges.value = []; from.value = ''; to.value = ''; reason.value = ''; editing.value = '';
  showView('compose');
  await nextTick(); dirty.value = false;
  document.getElementById('workflow-title')?.focus();
}
async function save(copy = false) {
  if (saving.value) return;
  if (!copy && redactedDraft.value && !window.confirm('This replaces the saved draft with the visible placeholders and discards its hidden snapshots. Save as a new draft to preserve the original. Continue?')) return;
  saving.value = true; error.value = '';
  const savedGraph = JSON.stringify(graph.value), originalTitle = title.value;
  const savedTitle = copy ? `Copy of ${originalTitle}`.slice(0, 120) : originalTitle;
  try {
    const id = copy ? '' : draftId.value;
    if (!id && !pendingCreate.value) pendingCreate.value = crypto.randomUUID();
    const body = await api(id ? `/_workflow/designs/${id}/` : '/_workflow/designs/', id ? 'PUT' : 'POST',
      { title: savedTitle, graph: JSON.parse(savedGraph), ...(!id ? { id: pendingCreate.value } : {}) }, id ? revision.value : undefined);
    draftId.value = body.id; revision.value = body.revision; published.value = body.published;
    redactedDraft.value = false;
    pendingCreate.value = '';
    serverGraph.value = savedGraph; serverTitle.value = body.title;
    if (copy || title.value === originalTitle) title.value = body.title;
    if (copy) { shared.value = false; needsReview.value = graph.value.steps.map(step => step.id); history.replaceState(null, '', location.pathname); showView('compose'); }
    await nextTick();
    dirty.value = JSON.stringify(graph.value) !== savedGraph || title.value !== body.title;
    status.value = dirty.value ? 'Saved a copy; newer edits are still unsaved.' :
      id ? 'Draft saved privately. Public access and previous sharing links were removed.' : 'Draft saved privately.';
    shareUrl.value = ''; await listDrafts();
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Save failed. Your current draft is unchanged.'; }
  finally { saving.value = false; }
}
async function openDraft(id: string) {
  if (dirty.value && !window.confirm('Replace the current unsaved design? Download it first if you want to keep it.')) return;
  try {
    const body = await api(`/_workflow/designs/${id}/`);
    const nextGraph = readDraft(JSON.stringify(body.graph));
    graph.value = nextGraph; title.value = body.title; draftId.value = body.id; revision.value = body.revision; pendingCreate.value = '';
    published.value = body.published; from.value = ''; to.value = ''; reason.value = ''; editing.value = '';
    redactedDraft.value = body.unresolved.length > 0;
    unreviewedEdges.value = nextGraph.connections.map(edge => edge.id);
    serverGraph.value = JSON.stringify(nextGraph); serverTitle.value = body.title;
    needsReview.value = nextGraph.steps.map(step => step.id); shareUrl.value = ''; error.value = '';
    showView('compose');
    await nextTick(); dirty.value = false;
    document.getElementById('workflow-title')?.focus();
    status.value = redactedDraft.value ? 'Some functions are hidden or unavailable. Their details are withheld; the original draft remains stored.' :
      'Draft opened. Review stored function snapshots before adding connections.';
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Could not open draft.'; }
}
async function deleteDraft(id: string, expected: string) {
  if (!window.confirm('Delete this saved draft?')) return;
  try {
    await api(`/_workflow/designs/${id}/`, 'DELETE', undefined, expected);
    if (draftId.value === id) { draftId.value = ''; revision.value = ''; pendingCreate.value = ''; serverGraph.value = ''; serverTitle.value = ''; dirty.value = true; shareUrl.value = ''; published.value = false; }
    status.value = 'Saved draft deleted. The current design remains in the browser.'; await listDrafts();
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Could not delete draft.'; }
}
async function shareDraft(action: 'create' | 'revoke' | 'publish' | 'unpublish') {
  if (sharing.value || !draftId.value || (['create', 'publish'].includes(action) && !canShare.value)) return;
  if (action === 'publish' && !window.confirm('Publish this workflow, its notes, and your username for anyone to view?')) return;
  sharing.value = true;
  error.value = '';
  try {
    const body = await api(`/_workflow/designs/${draftId.value}/share/`, 'POST', { action }, revision.value);
    revision.value = body.revision; published.value = body.published;
    if (action === 'create' || action === 'revoke') shareUrl.value = body.token ? `${location.origin}/workflows/design/#share=${body.token}` : '';
    status.value = {
      create: 'Sharing enabled. Anyone with this link can view the saved design.', revoke: 'Sharing revoked.',
      publish: 'Workflow published in Community.', unpublish: 'Workflow removed from Community.',
    }[action];
    await listDrafts();
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Could not change sharing.'; }
  finally { sharing.value = false; }
}
async function openShared(token: string, isPublic = false) {
  publicPreview.value = isPublic;
  shared.value = true; sharedLoading.value = true; previewReady.value = false;
  try {
    const body = isPublic ? await api(`/_workflow/public/${encodeURIComponent(token)}/`, 'GET', undefined, undefined, true) :
      await api('/_workflow/shared/', 'POST', { token }, undefined, true);
    graph.value = readDraft(JSON.stringify(body.graph)); title.value = body.title;
    publicAuthor.value = isPublic ? body.author : '';
    previewReady.value = true;
    unreviewedEdges.value = graph.value.connections.map(edge => edge.id);
    needsReview.value = graph.value.steps.map(step => step.id); shared.value = true;
    await nextTick(); dirty.value = false; error.value = '';
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'The shared design is unavailable.'; shared.value = true; }
  finally { sharedLoading.value = false; }
}
const endpointKey = (step: string, io: string) => JSON.stringify([step, io]);
const outputs = computed(() => graph.value.steps.flatMap(step => step.function.output.map(io => ({ step, io }))));
const inputs = computed(() => graph.value.steps.flatMap(step => step.function.input.map(io => ({ step, io }))));
const termLabel = (term: Term | null) =>
  term ? term.term || (term.uri ? 'Unlabelled EDAM term' : 'Unknown') : 'Unknown';
const ioLabel = (io: IO) => [termLabel(io.data), io.formats.map(termLabel).join(', ') || 'Unknown format'].join(' / ');
const describeEndpoint = (stepId: string, ioId: string, direction: 'input' | 'output') => {
  const index = graph.value.steps.findIndex(item => item.id === stepId), step = graph.value.steps[index];
  const ioIndex = step?.function[direction].findIndex(item => item.id === ioId) ?? -1;
  const io = step?.function[direction][ioIndex];
  return `${step ? `${index + 1}. ${step.resource.name}` : 'Missing step'}: ${io ? `${direction} ${ioIndex + 1} — ${ioLabel(io)}` : 'Missing annotation'}`;
};
const params = () => ({ direction: direction.value, data: data.value[0] || '', format: format.value[0] || '',
  operation: operation.value[0] || '', mode: related.value ? 'related' : 'exact', include: includeUnknown.value ? 'unknown' : 'matches' });
const operationOnly = (item: Candidate) =>
  item.evidence.data?.state === 'not_requested' && item.evidence.format?.state === 'not_requested';

async function search(cursor?: string) {
  const current = ++searchSequence;
  if (!cursor) { results.value = []; next.value = null; }
  matchError.value = ''; error.value = ''; loading.value = true; searched.value = true;
  try {
    const query = new URLSearchParams(params());
    if (cursor) query.set('cursor', cursor);
    const response = await request('/_workflow/matches/?' + query);
    const body = await response.json();
    if (!response.ok) throw new Error(body.error?.message || 'Matching failed. Please retry.');
    if (current !== searchSequence) return;
    results.value.push(...body.items.map((item: Candidate) => ({ ...item, schemaRevision: body.schemaRevision,
      vocabularyRevisions: body.vocabularyRevisions }))); next.value = body.pagination.next;
  } catch (cause) { if (current === searchSequence) matchError.value = cause instanceof Error ? cause.message : 'Matching failed. Please retry.'; }
  finally { if (current === searchSequence) loading.value = false; }
}

async function add(item: Candidate) {
  error.value = '';
  try {
    const query = new URLSearchParams({ ref: item.function.token });
    const response = await request('/_workflow/function/?' + query);
    const body = await response.json();
    if (!response.ok) throw new Error(body.error?.message || 'The function could not be loaded.');
    const selected = body.function[item.io.direction].find((io: IO) => io.id === item.io.id);
    const ioChanged = !operationOnly(item) && (item.io.id === null ? body.function[item.io.direction].length !== 0 :
      !selected || JSON.stringify(selected.data) !== JSON.stringify(item.io.data) ||
      JSON.stringify(selected.formats) !== JSON.stringify(item.io.formats));
    if (ioChanged || body.schemaRevision !== item.schemaRevision || body.resource.revision.token !== item.resource.revision.token ||
        JSON.stringify(body.function.operations) !== JSON.stringify(item.function.operations)) {
      throw new Error('This function changed since the search. Search again before adding it.');
    }
    graph.value.steps.push({ id: crypto.randomUUID(), resource: body.resource, function: body.function, note: '',
      schemaRevision: item.schemaRevision, vocabularyRevisions: item.vocabularyRevisions,
      selection: { direction: item.io.direction, ioId: item.io.id, fingerprint: item.referenceFingerprint, evidence: item.evidence } });
    status.value = `${body.resource.name} added. Its annotations are a snapshot, not a guarantee of compatibility.`;
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'The function could not be loaded.'; }
}

async function addConnection() {
  if (connecting.value) return;
  connecting.value = true;
  error.value = '';
  try {
    const [fromStep, fromIo] = JSON.parse(from.value), [toStep, toIo] = JSON.parse(to.value);
    const editId = editing.value, connectionReason = reason.value;
    if (needsReview.value.includes(fromStep) || needsReview.value.includes(toStep)) throw new Error('Review the imported step snapshots first.');
    const source = graph.value.steps.find(step => step.id === fromStep), target = graph.value.steps.find(step => step.id === toStep);
    if (!source || !target) throw new Error('Choose existing steps.');
    try { await Promise.all([validateSnapshot(source), validateSnapshot(target)]); }
    catch (cause) { needsReview.value = [...new Set([...needsReview.value, fromStep, toStep])]; throw cause; }
    const withoutCurrent = { ...graph.value, connections: graph.value.connections.filter(edge => edge.id !== editId) };
    const edge = connect(withoutCurrent, { step: fromStep, io: fromIo }, { step: toStep, io: toIo }, connectionReason, editId || crypto.randomUUID());
    const sourceSnapshot = JSON.stringify(source), targetSnapshot = JSON.stringify(target);
    const output = source.function.output.find(io => io.id === fromIo)!, input = target.function.input.find(io => io.id === toIo)!;
    const comparison = await api('/_workflow/compare/', 'POST', { output: { data: output.data, formats: output.formats },
      input: { data: input.data, formats: input.formats } }, undefined, true);
    for (const step of [source, target]) {
      if (comparison.schemaRevision !== step.schemaRevision || Object.entries(step.vocabularyRevisions).some(([scope, revision]) =>
          comparison.vocabularyRevisions[scope] && comparison.vocabularyRevisions[scope] !== revision)) {
        needsReview.value = [...new Set([...needsReview.value, fromStep, toStep])];
        throw new Error('The schema or EDAM vocabulary changed during the check. Review the steps and try again.');
      }
    }
    if (comparison.state !== 'exact' && !connectionReason.trim()) throw new Error('Explain why you want to connect these annotations.');
    if (JSON.stringify(graph.value.steps.find(step => step.id === fromStep)) !== sourceSnapshot ||
        JSON.stringify(graph.value.steps.find(step => step.id === toStep)) !== targetSnapshot ||
        (editId && !graph.value.connections.some(item => item.id === editId))) throw new Error('The design changed during the check. Try again.');
    connect({ ...graph.value, connections: graph.value.connections.filter(item => item.id !== editId) }, edge.from, edge.to, connectionReason, edge.id);
    edge.evidence = comparison.state; edge.dimensions = comparison.dimensions;
    edge.schemaRevision = comparison.schemaRevision; edge.vocabularyRevisions = comparison.vocabularyRevisions;
    const index = graph.value.connections.findIndex(item => item.id === editId);
    if (index < 0) graph.value.connections.push(edge); else graph.value.connections.splice(index, 1, edge);
    unreviewedEdges.value = unreviewedEdges.value.filter(id => id !== edge.id);
    editing.value = ''; reason.value = ''; status.value = 'Connection saved. Matching annotations do not guarantee execution.';
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Choose an output and an input.'; }
  finally { connecting.value = false; }
}

function removeStep(id: string) {
  graph.value.steps = graph.value.steps.filter(step => step.id !== id);
  graph.value.connections = graph.value.connections.filter(edge => edge.from.step !== id && edge.to.step !== id);
  needsReview.value = needsReview.value.filter(item => item !== id);
}
function editConnection(edge: Graph['connections'][number]) {
  from.value = endpointKey(edge.from.step, edge.from.io); to.value = endpointKey(edge.to.step, edge.to.io);
  reason.value = edge.reason; editing.value = edge.id;
  document.getElementById('workflow-from')?.focus();
}
function move(index: number, offset: number) {
  const target = index + offset;
  if (target < 0 || target >= graph.value.steps.length) return;
  [graph.value.steps[index], graph.value.steps[target]] = [graph.value.steps[target], graph.value.steps[index]];
}
async function findNext(io: IO, stepId?: string) {
  if (stepId) from.value = endpointKey(stepId, io.id);
  const canonical = (uri: string | null | undefined, scope: 'data' | 'format') =>
    !!uri && new RegExp(`^http://edamontology\\.org/${scope}_[0-9]{4}$`).test(uri);
  const formats = io.formats.filter(item => canonical(item.uri, 'format'));
  const unavailable = (!!io.data && !canonical(io.data.uri, 'data')) || formats.length !== io.formats.length;
  direction.value = 'input'; data.value = canonical(io.data?.uri, 'data') ? [io.data!.uri!] : [];
  format.value = formats[0]?.uri ? [formats[0].uri] : [];
  operation.value = [];
  status.value = !data.value.length && !format.value.length
    ? 'This output has no usable EDAM data type or format. Choose one to search for the next tool.'
    : `Output selected for an input search.${formats.length > 1 ? ' The first output format is selected; you can choose another.' : ''}${unavailable ? ' Some annotations lack usable EDAM identifiers; review the search fields.' : ''} Choose an operation if desired, then search.`;
  if (stepId) { await nextTick(); document.getElementById('workflow-find')?.focus(); }
}
function selectOutput(value: string) {
  if (!value) return;
  try {
    const [stepId, ioId] = JSON.parse(value);
    const io = graph.value.steps.find(step => step.id === stepId)?.function.output.find(item => item.id === ioId);
    if (io) findNext(io);
  } catch { /* An invalid or removed endpoint leaves the search unchanged. */ }
}
function download() {
  const blob = new Blob([JSON.stringify({ ...graph.value, title: title.value }, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob), link = document.createElement('a');
  link.href = url; link.download = 'biotools-workflow-design.json'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000); dirty.value = false;
}
async function restore(event: Event) {
  const input = event.target as HTMLInputElement, file = input.files?.[0];
  if (!file) return;
  try {
    if (file.size > 1_000_000) throw new Error('The draft is too large.');
    const text = await file.text(), restored = readDraft(text), imported = JSON.parse(text);
    if (imported.title !== undefined && (typeof imported.title !== 'string' || !imported.title.trim() || imported.title.length > 120)) {
      throw new Error('The draft title is invalid.');
    }
    graph.value = restored; needsReview.value = restored.steps.map(step => step.id);
    unreviewedEdges.value = restored.connections.map(edge => edge.id);
    if (imported.title !== undefined) title.value = imported.title;
    draftId.value = ''; revision.value = ''; pendingCreate.value = ''; serverGraph.value = ''; serverTitle.value = ''; shareUrl.value = '';
    redactedDraft.value = false; published.value = false; from.value = ''; to.value = ''; reason.value = ''; editing.value = '';
    status.value = 'Draft restored. Review each stored function against the current registry before adding connections.';
    error.value = '';
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'The draft could not be restored.'; }
  input.value = '';
}
async function validateSnapshot(step: Step) {
    const response = await request('/_workflow/function/?' + new URLSearchParams({ ref: step.function.token }));
    const current = await response.json();
    if (!response.ok || current.schemaRevision !== step.schemaRevision || current.resource.revision.token !== step.resource.revision.token ||
        JSON.stringify(current.function) !== JSON.stringify(step.function)) {
      throw new Error('This function changed or is unavailable. Keep this snapshot for reference and add a current function after reviewing it.');
    }
    for (const [scope, revision] of Object.entries(step.vocabularyRevisions)) {
      const vocabulary = await request('/_edam/terms/?' + new URLSearchParams({ scope }));
      const body = await vocabulary.json();
      if (!vocabulary.ok || body.vocabulary?.revision !== revision) throw new Error('The EDAM vocabulary changed or is unavailable. Review the snapshot and search again.');
    }
}
async function review(step: Step) {
  try {
    await validateSnapshot(step);
    needsReview.value = needsReview.value.filter(id => id !== step.id); status.value = `${step.resource.name} matches its stored snapshot.`;
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'The function could not be reviewed.'; }
}
watch(graph, () => { dirty.value = true; }, { deep: true });
watch(title, () => { dirty.value = true; });
watch([data, format, operation, direction, related, includeUnknown], () => {
  searchSequence++; loading.value = false; next.value = null; results.value = []; searched.value = false; matchError.value = '';
});
function beforeUnload(event: BeforeUnloadEvent) { if (dirty.value) { event.preventDefault(); event.returnValue = ''; } }
onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload);
  const token = new URLSearchParams(location.hash.slice(1)).get('share');
  const query = new URLSearchParams(location.search), publicId = query.get('workflow');
  if (token) openShared(token);
  else if (publicId) openShared(publicId, true);
  else if (query.get('view') === 'community') showView('community');
  else if (query.get('view') === 'mine') showView('mine');
});
onUnmounted(() => window.removeEventListener('beforeunload', beforeUnload));
</script>

<template>
  <section v-if="shared" class="read-only-workflow" aria-labelledby="shared-title">
    <a class="workflow-back" :href="publicPreview ? '/workflows/design/?view=community' : '/workflows/design/'">{{ publicPreview ? 'Back to community workflows' : 'Open the workflow designer' }}</a>
    <h2 id="shared-title">{{ previewReady ? title : 'Workflow preview' }}</h2>
    <p v-if="publicAuthor">By {{ publicAuthor }}</p>
    <p v-if="previewReady">{{ publicPreview ? 'Published workflow. Copy it to edit your own version.' : 'This shared design is read-only.' }}</p>
    <p v-if="sharedLoading" role="status">Loading workflow…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <WorkflowDiagram v-if="graph.steps.length" :graph="graph" :unreviewed-edges="unreviewedEdges" :needs-review="needsReview" />
    <button v-if="previewReady && signedIn" type="button" :disabled="saving" @click="save(true)">Copy to my drafts</button>
    <p v-else-if="previewReady"><a href="/login" target="_blank" rel="noopener">Sign in</a> to copy this design to your drafts. <button type="button" class="secondary" @click="reconnectAndList">Reconnect</button></p>
  </section>
  <template v-else>
  <nav class="workflow-nav" aria-label="Workflow workspace">
    <button type="button" class="secondary" :aria-pressed="view === 'mine'" @click="showView('mine')">My workflows</button>
    <button type="button" class="secondary" :aria-pressed="view === 'community'" @click="showView('community')">Community</button>
    <button type="button" class="secondary" :aria-pressed="view === 'compose'" @click="showView('compose')">Compose</button>
  </nav>
  <div class="workflow-feedback"><p v-if="status" role="status">{{ status }}</p><p v-if="error" role="alert">{{ error }}</p></div>
  <section v-if="view === 'mine'" class="workflow-library" aria-labelledby="my-workflows">
    <div class="workflow-section-heading"><h2 id="my-workflows">My workflows</h2><button type="button" :disabled="saving || sharing" @click="newWorkflow">New workflow</button></div>
    <p v-if="!signedIn"><a href="/login?next=/workflows/design/%3Fview%3Dmine" target="_blank" rel="noopener">Sign in</a> to see your saved workflows. <button type="button" class="secondary" @click="reconnectAndList">Reconnect</button></p>
    <p v-else-if="draftsLoading && !drafts.length" role="status">Loading saved workflows…</p>
    <p v-else-if="!drafts.length && !error" class="workflow-empty">No saved workflows yet.</p>
    <ul v-if="signedIn && drafts.length" class="workflow-list">
      <li v-for="draft in drafts" :key="draft.id">
        <button class="workflow-name" type="button" :disabled="saving || sharing" @click="openDraft(draft.id)">{{ draft.title }}</button>
        <button type="button" class="secondary" :aria-label="`Delete ${draft.title}`" :disabled="saving || sharing" @click="deleteDraft(draft.id, draft.revision)">Delete</button>
      </li>
    </ul>
    <button v-if="draftMore && signedIn" type="button" class="secondary" :disabled="draftsLoading" @click="listDrafts(true)">More saved workflows</button>
  </section>
  <section v-else-if="view === 'community'" class="workflow-library" aria-labelledby="community-workflows">
    <div class="workflow-section-heading"><h2 id="community-workflows">Community workflows</h2><a href="/workflows">Annotated image archive</a></div>
    <p v-if="communityLoading && !community.length" role="status">Loading published workflows…</p>
    <p v-else-if="!community.length && !error" class="workflow-empty">No workflows have been published yet.</p>
    <ul v-if="community.length" class="workflow-list">
      <li v-for="item in community" :key="item.id"><a class="workflow-name" :href="`/workflows/design/?workflow=${encodeURIComponent(item.id)}`">{{ item.title }}</a><span>By {{ item.author }}</span></li>
    </ul>
    <button v-if="communityMore" type="button" class="secondary" :disabled="communityLoading" @click="listCommunity(true)">More community workflows</button>
  </section>
  <div v-else class="workflow-workspace">
  <section class="workflow-draft" aria-labelledby="workflow-draft"><h2 id="workflow-draft">Your workflow design</h2>
    <div class="workflow-toolbar">
      <label for="workflow-title">Design title<input id="workflow-title" v-model="title" maxlength="120"></label>
      <button v-if="signedIn" type="button" :disabled="saving || sharing" @click="save()">Save private draft</button>
      <span v-else><a href="/login" target="_blank" rel="noopener">Sign in</a> to save. <button type="button" class="secondary" @click="reconnectAndList">Reconnect</button></span>
    </div>
    <p v-if="published" class="workflow-visibility">Published in Community. Saving changes will move this workflow back to private.</p>
    <p v-if="needsReview.length" role="status">Some stored function snapshots need review. Their displayed connection evidence may be out of date.</p>
    <p v-if="redactedDraft" role="status">Hidden or unavailable functions are shown as placeholders. Save as a new draft to preserve the original stored snapshots.</p>
    <p v-if="!graph.steps.length" class="workflow-empty">Your design is empty. Search for a tool function and add it to begin.</p>
    <WorkflowDiagram v-if="graph.steps.length" :graph="graph" :unreviewed-edges="unreviewedEdges" :needs-review="needsReview" />
    <details class="workflow-disclosure"><summary>Sharing and draft files</summary>
      <div class="workflow-actions">
        <button v-if="signedIn && draftId" type="button" class="secondary" :disabled="saving || sharing" @click="save(true)">Save as a new draft</button>
        <button type="button" class="secondary" @click="download">Download draft</button>
        <label>Restore draft <input type="file" accept="application/json,.json" @change="restore"></label>
      </div>
      <template v-if="signedIn && draftId">
        <div class="workflow-actions">
          <button type="button" class="secondary" :disabled="saving || sharing || !canShare" @click="shareDraft('create')">Create sharing link</button>
          <button type="button" class="secondary" :disabled="saving || sharing" @click="shareDraft('revoke')">Revoke sharing</button>
          <button v-if="!published" type="button" class="secondary" :disabled="saving || sharing || !canShare || !graph.steps.length" @click="shareDraft('publish')">Publish to Community</button>
          <button v-else type="button" class="secondary" :disabled="saving || sharing" @click="shareDraft('unpublish')">Remove from Community</button>
        </div>
        <label v-if="shareUrl" for="workflow-share-url">Read-only sharing link</label><input v-if="shareUrl" id="workflow-share-url" :value="shareUrl" readonly @focus="($event.target as HTMLInputElement).select()">
      </template>
    </details>
    <ol v-if="graph.steps.length" class="steps-list"><li v-for="(step, index) in graph.steps" :key="step.id">
      <h3>{{ step.resource.name }}</h3>
      <p v-if="needsReview.includes(step.id)" role="status">Stored snapshot needs review. <button type="button" @click="review(step)">Review current function</button></p>
      <details class="workflow-disclosure"><summary>Annotations and notes</summary>
      <a v-if="step.resource.id" :href="'/' + encodeURIComponent(step.resource.id)">View tool</a>
      <p class="workflow-operation">Operations: <span v-if="!step.function.operations.length">Unknown</span><span v-for="(term, index) in step.function.operations" :key="index" class="edam-chip" data-edam-scope="operation">{{ termLabel(term) }}</span></p>
      <p>Selected {{ step.selection.direction }} evidence:
        <span v-for="(evidence, scope) in step.selection.evidence" :key="scope"> {{ scope }}: {{ evidence.state }}<template v-if="evidence.obsolete"> (obsolete)</template><template v-if="evidence.relation"> ({{ evidence.relation.replaceAll('_', ' ') }})</template><template v-if="evidence.reasons"> ({{ evidence.reasons.join(', ') }})</template>;</span>
      </p>
      <p v-if="!step.function.input.length">No input annotation recorded.</p>
      <p v-for="io in step.function.input" :key="io.id" class="workflow-io">Input: <span class="edam-chip" data-edam-scope="data">{{ termLabel(io.data) }}</span> <span v-for="(term, termIndex) in io.formats" :key="termIndex" class="edam-chip" data-edam-scope="format">{{ termLabel(term) }}</span><span v-if="!io.formats.length">Unknown format</span></p>
      <p v-if="!step.function.output.length">No output annotation recorded.</p>
      <p v-for="io in step.function.output" :key="io.id" class="workflow-io">Output: <span class="edam-chip" data-edam-scope="data">{{ termLabel(io.data) }}</span> <span v-for="(term, termIndex) in io.formats" :key="termIndex" class="edam-chip" data-edam-scope="format">{{ termLabel(term) }}</span><span v-if="!io.formats.length">Unknown format</span> <button type="button" class="secondary" @click="findNext(io, step.id)">Find next tool</button></p>
      <label :for="'note-' + step.id">Notes for step {{ index + 1 }}</label><textarea :id="'note-' + step.id" v-model="step.note" maxlength="1000" />
      <button type="button" class="secondary" :aria-label="`Move step ${index + 1} up`" :disabled="index === 0" @click="move(index, -1)">Move up</button>
      <button type="button" class="secondary" :aria-label="`Move step ${index + 1} down`" :disabled="index === graph.steps.length - 1" @click="move(index, 1)">Move down</button>
      <button type="button" class="secondary" :aria-label="`Remove step ${index + 1}`" @click="removeStep(step.id)">Remove step</button>
      </details>
    </li></ol>
    <fieldset v-if="graph.steps.length" :disabled="connecting"><legend>Connect steps</legend>
      <label for="workflow-from">Output</label><ChoiceSelector v-if="outputs.length > 20" id="workflow-from" v-model="from" label="Output" :choices="outputs.map(entry => ({ value: endpointKey(entry.step.id, entry.io.id), label: describeEndpoint(entry.step.id, entry.io.id, 'output') }))" @update:model-value="selectOutput" />
      <select v-else id="workflow-from" v-model="from" @change="selectOutput(($event.target as HTMLSelectElement).value)"><option value="">Choose output</option><option v-for="entry in outputs" :key="endpointKey(entry.step.id, entry.io.id)" :value="endpointKey(entry.step.id, entry.io.id)">{{ describeEndpoint(entry.step.id, entry.io.id, 'output') }}</option></select>
      <label for="workflow-to">Input</label><ChoiceSelector v-if="inputs.length > 20" id="workflow-to" v-model="to" label="Input" :choices="inputs.map(entry => ({ value: endpointKey(entry.step.id, entry.io.id), label: describeEndpoint(entry.step.id, entry.io.id, 'input') }))" />
      <select v-else id="workflow-to" v-model="to"><option value="">Choose input</option><option v-for="entry in inputs" :key="endpointKey(entry.step.id, entry.io.id)" :value="endpointKey(entry.step.id, entry.io.id)">{{ describeEndpoint(entry.step.id, entry.io.id, 'input') }}</option></select>
      <label for="workflow-reason">Reason for an uncertain connection</label><input id="workflow-reason" v-model="reason" maxlength="1000">
      <button type="button" :disabled="!from || !to" @click="addConnection">{{ editing ? 'Update connection' : 'Connect' }}</button>
      <button v-if="editing" type="button" class="secondary" @click="editing = ''; reason = ''">Cancel edit</button>
    </fieldset>
    <ol v-if="graph.connections.length" aria-label="Connections"><li v-for="(edge, index) in graph.connections" :key="edge.id">
      {{ describeEndpoint(edge.from.step, edge.from.io, 'output') }} → {{ describeEndpoint(edge.to.step, edge.to.io, 'input') }}: <template v-if="unreviewedEdges.includes(edge.id) || needsReview.includes(edge.from.step) || needsReview.includes(edge.to.step)">unreviewed snapshot, stored evidence </template>{{ edge.evidence }}<template v-if="edge.reason"> — {{ edge.reason }}</template>
      <span v-for="(detail, scope) in edge.dimensions" :key="scope"> · {{ scope }}: {{ detail.state }}<template v-if="detail.relation"> ({{ detail.relation.replaceAll('_', ' ') }})</template><template v-if="detail.reasons"> ({{ detail.reasons.join(', ') }})</template></span>
      <button type="button" class="secondary" :aria-label="`Edit connection ${index + 1}`" @click="editConnection(edge)">Edit connection</button>
      <button type="button" class="secondary" :aria-label="`Remove connection ${index + 1}`" @click="graph.connections = graph.connections.filter(item => item.id !== edge.id)">Remove connection</button>
    </li></ol>
  </section>
  <section class="workflow-finder" aria-labelledby="workflow-find"><h2 id="workflow-find" tabindex="-1">Find a tool function</h2>
    <label for="workflow-direction">Match data type and format against</label><select id="workflow-direction" v-model="direction"><option value="input">Input</option><option value="output">Output</option></select>
    <div class="selectors">
      <EdamSelector v-model="data" scope="data" label="Data type" endpoint="/_edam/terms/" :multiple="false" />
      <EdamSelector v-model="format" scope="format" label="Format" endpoint="/_edam/terms/" :multiple="false" />
      <EdamSelector v-model="operation" scope="operation" label="Operation" endpoint="/_edam/terms/" :multiple="false" />
    </div>
    <details class="workflow-disclosure"><summary>Match options</summary>
      <label><input v-model="related" type="checkbox"> Include related EDAM terms</label>
      <label><input v-model="includeUnknown" type="checkbox"> Include missing or uncertain annotations</label>
      <p>Related terms include broader and narrower terms. Uncertain matches may have missing, obsolete or unrecognized annotations.</p>
    </details>
    <div class="workflow-actions">
      <button type="button" :disabled="loading || (!data.length && !format.length && !operation.length)" @click="search()">Search functions</button>
      <a v-if="graph.steps.length" href="#workflow-draft">View workflow figure</a>
    </div>
    <p v-if="!searched && !data.length && !format.length && !operation.length">Choose a data type, format or operation to find tools.</p>
    <section v-if="searched" class="workflow-results" aria-labelledby="workflow-results-title">
    <h3 id="workflow-results-title">Matching tools</h3>
    <p v-if="matchError" role="alert">{{ matchError }}</p>
    <p v-else role="status">
      <template v-if="loading">Searching the tool catalogue…</template>
      <template v-else-if="matchingTools.length">{{ matchingTools.length }} {{ matchingTools.length === 1 ? 'tool' : 'tools' }} found{{ next ? ' so far' : '' }}.</template>
      <template v-else-if="next">No matching tools on this page. Continue searching the catalogue.</template>
      <template v-else>No tools match the selected EDAM terms. Try fewer filters or include related terms.</template>
    </p>
    <ol v-if="matchingTools.length" class="candidate-list"><li v-for="tool in matchingTools" :key="tool.resource.id">
      <a class="candidate-tool" :href="'/' + encodeURIComponent(tool.resource.id)">{{ tool.resource.name }}</a>
      <div v-for="item in tool.items" :key="item.referenceFingerprint" class="candidate-function">
      <p v-if="!operationOnly(item)"><span class="edam-chip" data-edam-scope="data">{{ termLabel(item.io.data) }}</span> <span v-for="(term, index) in item.io.formats" :key="index" class="edam-chip" data-edam-scope="format">{{ termLabel(term) }}</span><span v-if="!item.io.formats.length">Unknown format</span></p>
      <p>Operations: <span v-if="!item.function.operations.length">Unknown</span><span v-for="(term, index) in item.function.operations" :key="index" class="edam-chip" data-edam-scope="operation">{{ termLabel(term) }}</span></p>
      <p v-if="Object.values(item.evidence).some(evidence => evidence.state === 'unknown')">Uncertain match</p>
      <details class="match-evidence"><summary>Match evidence</summary>
      <span v-for="(evidence, scope) in item.evidence" :key="scope"> · {{ scope }}: {{ evidence.state }}<template v-if="evidence.obsolete"> (obsolete)</template><template v-if="evidence.relation"> ({{ evidence.relation.replaceAll('_', ' ') }})</template><template v-if="evidence.reasons"> ({{ evidence.reasons.join(', ') }})</template></span>
      </details>
      <button type="button" @click="add(item)">Add tool to workflow</button>
      </div>
    </li></ol>
    <button v-if="next" type="button" class="secondary" :disabled="loading" @click="search(next)">More results</button>
    </section>
  </section>
  </div>
  </template>
</template>

<style scoped>
.workflow-nav { display: flex; flex-wrap: wrap; gap: 8px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
.workflow-nav button[aria-pressed="true"] { color: #fff; background: var(--brand); }
.workflow-feedback p { margin: 12px 0 0; }
.workflow-feedback [role="alert"], .read-only-workflow [role="alert"] { padding: 10px 12px; border-left: 3px solid #983832; background: #fff3f2; }
.workflow-workspace { display: grid; grid-template-columns: minmax(0, 1fr) minmax(250px, .45fr); gap: 18px; align-items: start; margin-top: 16px; }
.workflow-finder, .workflow-draft, .workflow-library, .read-only-workflow {
  min-width: 0; padding: clamp(14px, 2.2vw, 24px); border: 1px solid var(--line); border-radius: 8px; background: #fff;
}
.workflow-finder > h2, .workflow-draft > h2 { margin: 0 0 12px; padding: 0; color: var(--brand-dark); background: none; }
.workflow-library, .read-only-workflow { max-width: 900px; margin-block: 16px; }
.workflow-section-heading, .workflow-toolbar, .workflow-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; }
.workflow-section-heading { justify-content: space-between; margin-bottom: 14px; }
.workflow-section-heading h2 { margin: 0; }
.workflow-toolbar { align-items: end; margin-bottom: 16px; }
.workflow-toolbar > label { flex: 1 1 230px; min-width: 0; }
.workflow-toolbar input, #workflow-share-url { display: block; width: 100%; margin-top: 4px; }
.workflow-actions { margin-top: 12px; }
.workflow-actions input[type="file"] { display: block; max-width: 100%; }
.workflow-list, .candidate-list, .steps-list { list-style: none; padding: 0; }
.workflow-list { margin-block: 12px; border-top: 1px solid var(--line); }
.workflow-list li { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 14px; margin: 0; padding: 12px 0; border-bottom: 1px solid var(--line); }
.workflow-list .workflow-name { flex: 1 1 180px; text-align: left; color: var(--brand-dark); overflow-wrap: anywhere; font-weight: 600; }
button.workflow-name { background: transparent; border: 0; padding-inline: 0; text-decoration: underline; }
.workflow-visibility { color: var(--brand-dark); }
.workflow-empty { margin-block: 12px; padding: 18px; border-radius: 6px; background: var(--surface); }
.workflow-disclosure, .match-evidence { margin-block: 12px; }
.workflow-disclosure summary, .match-evidence summary { cursor: pointer; font-weight: 600; color: var(--brand-dark); }
.workflow-disclosure > label { display: block; margin-block: 6px; }
.workflow-operation, .workflow-io { margin: 8px 0; }
.edam-chip { margin: 2px 3px; }
.selectors { display: grid; gap: 12px; margin: 12px 0; }
.workflow-finder > label { display: block; }
.candidate-list > li, .steps-list > li { border-block-start: 1px solid var(--line); padding: 12px 0; overflow-wrap: anywhere; }
.workflow-results { margin-top: 16px; }
.workflow-results h3 { margin: 0 0 8px; }
.candidate-tool { display: inline-block; font-weight: 700; margin-bottom: 8px; }
.candidate-function + .candidate-function { border-block-start: 1px solid var(--line); margin-top: 8px; padding-top: 8px; }
.steps-list h3, .candidate-list p, .steps-list details { margin: 0 0 8px; }
.candidate-list button, .steps-list details button { margin: 4px 6px 4px 0; }
.workflow-draft textarea { display: block; width: 100%; }
.workflow-draft fieldset { min-width: 0; padding: 12px; margin: 14px 0; }
.workflow-draft fieldset label { display: block; margin: 8px 0 4px; }
.workflow-draft fieldset select, .workflow-draft fieldset input { max-width: 100%; }
.workflow-draft fieldset button { margin-top: 6px; }
.workflow-back { display: inline-block; margin: 0 0 12px; }
@media (max-width: 800px) { .workflow-workspace { grid-template-columns: minmax(0, 1fr); } }
</style>
