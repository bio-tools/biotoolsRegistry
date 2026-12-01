<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { browserRequest, BrowserRequestError } from './browser-auth';
import FunctionEditor from './FunctionEditor.vue';
import UiIcon from './UiIcon.vue';
import { sectionIcon } from './ui-icons';
import MetadataEditor from './MetadataEditor.vue';
import PermissionEditor from './PermissionEditor.vue';
import GithubImport from './GithubImport.vue';
import { applySuggestions } from './github-import';
import { errorLocation, nestedTarget } from './nested-editor';
import { jsonPath, jsonPosition, jsonSyntaxIssue, jsonValueRange, type JsonIssue } from './json-diagnostics';
import { backendErrorsToEditor, currentEditorPath, editorShapeErrors, editorToResource, editorToSubmission, newEditorItem,
  resourceToEditor, supportedSchema, type EditorError, type EditorPath, type Json, type Resource, type ResourceSchema } from './resource-editor';

type Config = { resource: Resource; revision: string | null; endpoint: string; validateEndpoint?: string; previewEndpoint?: string;
  schema?: ResourceSchema | null; schemaRevision?: string | null; bridgeEndpoint?: string | null; publicationEndpoint?: string | null;
  editUrl: string | null; detailUrl: string | null; toolTypes: string[]; edamEndpoint: string; draftsEndpoint?: string; metadataOptions?: Record<string, string[]>; canManagePermissions?: boolean; no_changes?: boolean };
const props = defineProps<Config>();
const config = ref<Config>({ ...props });
const draft = ref(resourceToEditor(props.resource));
const baseline = ref(JSON.stringify(props.resource));
const raw = ref(JSON.stringify(editorToResource(draft.value), null, 2));
const rawIssues = ref<JsonIssue[]>([]);
const rawError = computed(() => rawIssues.value.length > 0);
const jsonOpen = ref(false);
const jsonInput = ref<HTMLTextAreaElement>();
const jsonSummary = ref<HTMLElement>();
const dirty = computed(() => !!rawError.value || JSON.stringify(editorToResource(draft.value)) !== baseline.value);
const savedDraftSnapshot = ref('');
const unstoredChanges = computed(() => dirty.value && (!!rawError.value || JSON.stringify(editorToResource(draft.value)) !== savedDraftSnapshot.value));
type PrivateDraft = { id: string; name: string; target: string; revision: string; recordRevision: string; updated: string };
const privateDrafts = ref<PrivateDraft[]>([]), privateDraft = ref<PrivateDraft | null>(null);
const privateDraftError = ref(''), privateDraftStatus = ref(''), privateDraftPending = ref(false), moreDrafts = ref(false);
let pendingDraftId = '';
const validationMessage = ref('');
const pending = ref(false);
const saved = ref(false);
const errors = ref<EditorError[]>([]);
const errorSummary = ref<HTMLElement>();
const root = ref<HTMLElement>();
const previewHtml = ref('');
const previewSnapshot = ref('');
const previewPending = ref(false);
const previewError = ref('');
const controller = new AbortController();
const schemaReady = computed(() => supportedSchema(config.value.schema, config.value.schemaRevision));
const unavailable = computed(() => pending.value || !schemaReady.value || !!rawError.value);
const snapshot = computed(() => editorToSubmission(draft.value, config.value.schema?.contract));
const blockerMessage = (reason: string) => reason === 'removed-choice'
  ? 'This value is no longer allowed. Replace it with a supported value.'
  : 'This field is unsupported. Remove it from the JSON to validate or save.';
const wireLocation = (editorPath: EditorPath) => {
  const path = currentEditorPath(draft.value, editorPath);
  return path?.filter((part, index) => part !== 'value' || typeof path[index - 1] !== 'number');
};
const jsonIssues = computed<JsonIssue[]>(() => {
  if (rawError.value) return rawIssues.value;
  return [
    ...snapshot.value.blockers.map(blocker => ({ wirePath: wireLocation(blocker.path), message: blockerMessage(blocker.reason) })),
    ...errors.value.map(error => ({ wirePath: error.path ? wireLocation(error.path) : error.wirePath, message: error.message })),
  ];
});
const fields = computed(() => config.value.schema?.contract.fields || {});
const sections = computed(() => [
  { name: 'basic', target: 'editor-name', icon: 'object' as const, label: 'Basic information' },
  { name: 'labels', target: 'metadata-labels', icon: 'topic' as const, label: 'Labels' },
  ...Object.entries(fields.value).filter(([name, field]) => name !== 'editPermission' && field.writable &&
    (field.kind === 'object' || field.item?.kind === 'object')).map(([name, field]) =>
    ({ name, target: `nested-${name}`, icon: sectionIcon(field.path, field.kind), label: field.label })),
  { name: 'editPermission', target: 'nested-editPermission', icon: 'lock' as const, label: 'Editing permissions' },
]);
const activeSection = ref('basic');
const selectedTypes = computed(() => (draft.value.toolType || []).map(item => item.value));
const types = computed(() => {
  const choices = fields.value.toolType?.choices || [];
  return [...choices, ...selectedTypes.value.filter((value): value is string => typeof value === 'string' &&
    !choices.some(item => item.value === value)).map(value => ({ value, label: value + ' (no longer allowed)', help: '' }))];
});
let applyingJSON = false;
let jsonSequence = 0;
let suggestedId = '';
let idEdited = !!props.resource.biotoolsID;
watch(() => draft.value.name, name => {
  if (config.value.revision || applyingJSON || idEdited || (draft.value.biotoolsID && draft.value.biotoolsID !== suggestedId)) return;
  suggestedId = String(name || '').trim().replace(/[^a-zA-Z0-9_. -]/g, '').replace(/ +/g, '_')
    .slice(0, fields.value.biotoolsID?.maxLength || 100);
  draft.value.biotoolsID = suggestedId;
}, { flush: 'sync' });
watch(draft, () => {
  if (!applyingJSON && !rawError.value) raw.value = JSON.stringify(editorToResource(draft.value), null, 2);
}, { deep: true, flush: 'post' });

function updateJSON(event: Event) {
  raw.value = (event.target as HTMLTextAreaElement).value;
  validationMessage.value = '';
  errors.value = [];
  try {
    const value: unknown = JSON.parse(raw.value);
    rawIssues.value = editorShapeErrors(value, config.value.schema?.contract);
    if (rawError.value) return;
    const record = value as Record<string, Json>;
    if (Object.hasOwn(record, 'biotoolsID')) idEdited = true;
    applyingJSON = true;
    const current = ++jsonSequence;
    applySuggestions(draft.value, record);
    for (const key of Object.keys(draft.value)) if (!Object.hasOwn(record, key)) Reflect.deleteProperty(draft.value, key);
    saved.value = false;
    nextTick(() => { if (current === jsonSequence) applyingJSON = false; });
  } catch (error) {
    ++jsonSequence; applyingJSON = false;
    rawIssues.value = [error instanceof SyntaxError ? jsonSyntaxIssue(raw.value, error)
      : { message: 'The JSON record could not be read.' }];
  }
}
function restoreJSON() {
  ++jsonSequence; applyingJSON = false; rawIssues.value = [];
  raw.value = JSON.stringify(editorToResource(draft.value), null, 2);
}

function issueLocation(issue: JsonIssue) {
  if (issue.offset !== undefined) {
    const { line, column } = jsonPosition(raw.value, issue.offset);
    return `Line ${line}, column ${column}`;
  }
  return issue.wirePath?.length ? jsonPath(issue.wirePath) : '';
}

function focusJsonIssue(issue: JsonIssue) {
  const input = jsonInput.value;
  if (!input) return;
  const range: [number, number] | undefined = issue.offset === undefined
    ? jsonValueRange(raw.value, issue.wirePath ?? [])
    : [issue.offset, Math.min(issue.offset + 1, raw.value.length)];
  if (!range) return;
  input.focus();
  input.setSelectionRange(...range);
  const { line, column } = jsonPosition(raw.value, range[0]);
  const style = getComputedStyle(input);
  input.scrollTop = Math.max(0, line - 3) * parseFloat(style.lineHeight);
  input.scrollLeft = Math.max(0, column - 12) * parseFloat(style.fontSize) * .6;
}

function changeType(type: string, checked: boolean) {
  const values = draft.value.toolType || [];
  draft.value.toolType = checked ? [...values, newEditorItem(type)] : values.filter(item => item.value !== type);
}

function fieldErrors(field: string) { return errors.value.filter(error => error.wirePath[0] === field).map(error => error.message); }
function errorTarget(error: EditorError) {
  const field = error.wirePath[0];
  return typeof field === 'string' && ['name', 'description', 'homepage', 'biotoolsID', 'toolType'].includes(field)
    ? `editor-${field}` : error.path?.length ? nestedTarget(draft.value, error) : null;
}
function sectionForField(field: string | number | undefined) {
  if (typeof field !== 'string' || ['name', 'description', 'homepage', 'biotoolsID', 'toolType'].includes(field)) return 'basic';
  return sections.value.some(section => section.name === field) ? field : 'labels';
}
function sectionFromHash() {
  const target = location.hash.slice(1);
  const section = sections.value.find(section => target === section.target ||
    (section.target.startsWith('nested-') && target.startsWith(section.target + '-')));
  activeSection.value = section?.name ?? (target.startsWith('nested-')
    ? sectionForField(target.slice('nested-'.length).split('-')[0]) : 'basic');
}
async function openSection(event: MouseEvent, section: string, target: string) {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  activeSection.value = section;
  history.replaceState(history.state, '', '#' + target);
  await nextTick();
  const control = document.getElementById(target);
  control?.focus({ preventScroll: true });
  control?.scrollIntoView?.({ block: 'nearest' });
}

function confirmLeave() { return (!unstoredChanges.value && !pending.value && !privateDraftPending.value) || window.confirm('Discard unsaved changes and leave this page?'); }
function beforeUnload(event: BeforeUnloadEvent) {
  if (unstoredChanges.value || pending.value || privateDraftPending.value) { event.preventDefault(); event.returnValue = ''; }
}
function beforeNavigation(event: Event) {
  if (!(event.target instanceof Element)) return;
  if (event.type === 'click') {
    const link = event.target.closest<HTMLAnchorElement>('a[href]');
    if (!link || link.target === '_blank' || link.hasAttribute('download')) return;
    const destination = new URL(link.href, location.href);
    if (destination.pathname === location.pathname && destination.search === location.search && destination.hash) return;
    const mouse = event as MouseEvent;
    if (mouse.button !== 0 || mouse.ctrlKey || mouse.metaKey || mouse.shiftKey || mouse.altKey) return;
  } else if (root.value?.contains(event.target)) return;
  if (!confirmLeave()) { event.preventDefault(); event.stopImmediatePropagation(); }
}
onMounted(() => {
  sectionFromHash();
  window.addEventListener('hashchange', sectionFromHash);
  window.addEventListener('beforeunload', beforeUnload);
  document.addEventListener('click', beforeNavigation, true);
  document.addEventListener('submit', beforeNavigation, true);
  if (config.value.draftsEndpoint) listPrivateDrafts();
});
onBeforeUnmount(() => {
  controller.abort();
  window.removeEventListener('hashchange', sectionFromHash);
  window.removeEventListener('beforeunload', beforeUnload);
  document.removeEventListener('click', beforeNavigation, true);
  document.removeEventListener('submit', beforeNavigation, true);
});

function discard() {
  if (!window.confirm('Discard your unsaved changes?')) return;
  draft.value = resourceToEditor(JSON.parse(baseline.value));
  suggestedId = '';
  idEdited = !!config.value.revision || !!draft.value.biotoolsID;
  errors.value = [];
  saved.value = false;
  restoreJSON();
  validationMessage.value = '';
}
function exportDraft() {
  const url = URL.createObjectURL(new Blob([rawError.value ? raw.value : JSON.stringify(editorToResource(draft.value), null, 2)], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `${draft.value.biotoolsID || 'resource'}-draft.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function privateHeaders(extra: Record<string, string> = {}) {
  return { 'X-Biotools-User': document.querySelector<HTMLMetaElement>('meta[name="session-user"]')?.content || '', ...extra };
}
async function listPrivateDrafts(append = false) {
  if (!config.value.draftsEndpoint) return;
  try {
    const query = new URLSearchParams({ target: config.value.revision ? String(config.value.resource.biotoolsID || '') : '', offset: String(append ? privateDrafts.value.length : 0) });
    const response = await browserRequest(`${config.value.draftsEndpoint}?${query}`, { headers: privateHeaders() });
    const body = await response.json(); privateDrafts.value = append ? [...privateDrafts.value, ...body.items] : body.items; moreDrafts.value = body.more;
  } catch { privateDraftError.value = 'Private drafts could not be loaded.'; }
}
async function savePrivateDraft() {
  if (!config.value.draftsEndpoint || privateDraftPending.value || rawError.value) return;
  privateDraftPending.value = true; privateDraftError.value = ''; privateDraftStatus.value = '';
  const resource = editorToResource(draft.value), snapshot = JSON.stringify(resource);
  const target = config.value.revision ? String(config.value.resource.biotoolsID || '') : '';
  try {
    if (!privateDraft.value && !pendingDraftId) pendingDraftId = crypto.randomUUID();
    const current = privateDraft.value;
    const response = await browserRequest(current ? `${config.value.draftsEndpoint}${current.id}/` : config.value.draftsEndpoint, {
      method: current ? 'PUT' : 'POST', headers: privateHeaders({ 'Content-Type': 'application/json', ...(current ? { 'If-Match': current.revision } : {}) }),
      body: JSON.stringify({ ...(!current ? { id: pendingDraftId } : {}), target, recordRevision: current?.recordRevision || config.value.revision || '', resource }),
    });
    privateDraft.value = await response.json(); pendingDraftId = ''; savedDraftSnapshot.value = snapshot;
    privateDraftStatus.value = JSON.stringify(editorToResource(draft.value)) === snapshot ? 'Private draft saved.' : 'Draft saved; newer changes are not saved.';
    await listPrivateDrafts();
  } catch (error) {
    privateDraftError.value = error instanceof BrowserRequestError && error.body && typeof error.body === 'object' && 'detail' in error.body
      ? String(error.body.detail) : 'Private draft could not be saved. Your work is unchanged.';
  } finally { privateDraftPending.value = false; }
}
async function openPrivateDraft(item: PrivateDraft) {
  if (!config.value.draftsEndpoint || privateDraftPending.value || !confirmLeave()) return;
  privateDraftPending.value = true; privateDraftError.value = '';
  try {
    const response = await browserRequest(`${config.value.draftsEndpoint}${item.id}/`, { headers: privateHeaders() });
    const body = await response.json();
    draft.value = resourceToEditor(body.resource); rawIssues.value = []; raw.value = JSON.stringify(body.resource, null, 2);
    if (body.target) config.value.revision = body.recordRevision;
    privateDraft.value = body; pendingDraftId = ''; savedDraftSnapshot.value = JSON.stringify(editorToResource(draft.value));
    idEdited = !!body.resource.biotoolsID; errors.value = []; previewHtml.value = ''; privateDraftStatus.value = 'Private draft opened.';
  } catch { privateDraftError.value = 'Private draft could not be opened. Your current work is unchanged.'; }
  finally { privateDraftPending.value = false; }
}
async function deletePrivateDraft(item: PrivateDraft) {
  if (!config.value.draftsEndpoint || privateDraftPending.value || !window.confirm(`Delete private draft “${item.name}”?`)) return;
  privateDraftPending.value = true; privateDraftError.value = '';
  try {
    await browserRequest(`${config.value.draftsEndpoint}${item.id}/`, { method: 'DELETE', headers: privateHeaders({ 'If-Match': item.revision }) });
    if (privateDraft.value?.id === item.id) { privateDraft.value = null; savedDraftSnapshot.value = ''; }
    privateDraftStatus.value = 'Private draft deleted; the current form is unchanged.'; await listPrivateDrafts();
  } catch { privateDraftError.value = 'Draft could not be deleted. It may have changed in another tab.'; }
  finally { privateDraftPending.value = false; }
}

async function previewRecord() {
  if (!config.value.previewEndpoint || unavailable.value || previewPending.value) return;
  const resource = editorToResource(draft.value);
  const snapshot = JSON.stringify(resource);
  previewPending.value = true;
  previewError.value = '';
  try {
    const response = await browserRequest(config.value.previewEndpoint, { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ resource, schemaRevision: config.value.schemaRevision }),
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]) });
    previewHtml.value = await response.text();
    previewSnapshot.value = snapshot;
  } catch (error) {
    if (!controller.signal.aborted) previewError.value = error instanceof BrowserRequestError && error.body && typeof error.body === 'object' && 'detail' in error.body
      ? String(error.body.detail) : 'Preview could not be loaded. Your draft is unchanged.';
  } finally { previewPending.value = false; }
}

async function save(validateOnly = false) {
  if (unavailable.value || snapshot.value.blockers.length) return;
  const submission = snapshot.value;
  pending.value = true;
  saved.value = false;
  errors.value = [];
  validationMessage.value = '';
  try {
    const response = await browserRequest(validateOnly ? config.value.validateEndpoint! : config.value.endpoint, { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ resource: submission.payload, revision: config.value.revision, schemaRevision: config.value.schemaRevision }),
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]) });
    if (validateOnly) {
      validationMessage.value = 'Validation passed. Nothing was saved.';
      return;
    }
    const result: Config = await response.json();
    config.value = result;
    draft.value = resourceToEditor(result.resource);
    baseline.value = JSON.stringify(result.resource);
    privateDraft.value = null; savedDraftSnapshot.value = ''; pendingDraftId = '';
    if (config.value.draftsEndpoint) await listPrivateDrafts();
    saved.value = true;
    if (result.editUrl) {
      const target = activeSection.value === 'basic' ? '' : sections.value.find(section => section.name === activeSection.value)?.target;
      history.replaceState(null, '', result.editUrl + (target ? '#' + target : ''));
    }
    document.title = `Edit ${result.resource.name} | bio.tools`;
  } catch (error) {
    if (controller.signal.aborted) return;
    if (error instanceof BrowserRequestError && ['authentication_required', 'csrf_failed'].includes(error.code)) {
      errors.value = [{ path: [], wirePath: [], message: 'Sign in or reconnect above, then save again. Your changes are retained.' }];
    } else if (error instanceof BrowserRequestError && error.body) {
      errors.value = backendErrorsToEditor(error.body, submission);
    }
    if (!errors.value.length) errors.value = [{ path: [], wirePath: [],
      message: validateOnly ? 'Validation could not be completed. Try again.' :
        'Save could not be confirmed. Your draft is retained; check the record before retrying.' }];
    await nextTick();
    (jsonSummary.value || errorSummary.value)?.focus();
  } finally { pending.value = false; }
}
</script>

<template>
  <div ref="root" class="resource-editor">
    <header class="editor-heading panel-card">
      <h1 class="panel-title">{{ config.revision ? 'Edit tool' : 'Register a tool' }}</h1>
      <div class="editor-heading-body">
        <p v-if="config.revision" class="editor-id">biotools:{{ draft.biotoolsID }}</p>
        <p v-else class="editor-intro">Describe your software and its scientific functions.</p>
        <a v-if="config.detailUrl" :href="config.detailUrl">View record</a>
      </div>
      <div v-if="config.previewEndpoint || config.draftsEndpoint" class="editor-heading-actions">
        <button v-if="config.previewEndpoint" type="button" class="secondary" :disabled="unavailable || previewPending" @click="previewRecord">{{ previewPending ? 'Loading preview...' : previewHtml ? 'Refresh preview' : 'Preview record' }}</button>
        <button v-if="previewHtml" type="button" class="secondary" :disabled="previewPending" @click="previewHtml = ''">Close preview</button>
        <button v-if="config.draftsEndpoint" type="button" class="secondary" :disabled="pending || privateDraftPending || rawError" @click="savePrivateDraft">{{ privateDraft ? 'Update private draft' : 'Save private draft' }}</button>
      </div>
      <p v-if="privateDraftStatus" class="editor-heading-feedback" role="status">{{ privateDraftStatus }}</p>
      <p v-if="privateDraftError" class="editor-heading-feedback" role="alert">{{ privateDraftError }}</p>
      <p v-if="previewError" class="editor-heading-feedback" role="alert">{{ previewError }}</p>
      <details v-if="config.draftsEndpoint && privateDrafts.length" class="private-drafts"><summary>Open a private draft</summary>
        <ul><li v-for="item in privateDrafts" :key="item.id"><span>{{ item.name }}</span>
          <button type="button" class="secondary" :disabled="privateDraftPending" @click="openPrivateDraft(item)">Open</button>
          <button type="button" class="secondary" :disabled="privateDraftPending" @click="deletePrivateDraft(item)">Delete</button></li></ul>
        <button v-if="moreDrafts" type="button" class="secondary" @click="listPrivateDrafts(true)">More drafts</button>
      </details>
    </header>
    <section v-if="previewHtml" class="editor-preview" aria-label="Record preview">
      <p v-if="JSON.stringify(editorToResource(draft)) !== previewSnapshot" role="status">Draft changed. Refresh the preview to see the latest changes.</p>
      <p>Preview of your draft. Live publication metrics are omitted. Save changes to publish the record.</p>
      <iframe title="Preview of the tool record" :srcdoc="previewHtml" sandbox="" />
    </section>
    <div v-if="errors.length && !jsonOpen" ref="errorSummary" tabindex="-1" role="alert" class="message error editor-errors">
      <h2>Changes not saved</h2>
      <ul><li v-for="(error, index) in errors" :key="index">
        <a v-if="errorTarget(error)" :href="`#${errorTarget(error)}`"
          @click="openSection($event, sectionForField(error.wirePath[0]), errorTarget(error)!)">{{ error.wirePath.length ? errorLocation(draft, error) + ': ' : '' }}{{ error.message }}</a>
        <span v-else>{{ error.wirePath.length ? errorLocation(draft, error) + ': ' : '' }}{{ error.message }}</span>
      </li></ul>
    </div>
    <div v-if="!jsonOpen && schemaReady && snapshot.blockers.length" role="alert" class="message error editor-errors">
      <h2>This record cannot yet be saved here</h2>
      <ul><li v-for="(blocker, index) in snapshot.blockers" :key="index">{{ blocker.path[0] }}: {{ blocker.reason === 'removed-choice' ? 'A stored choice is no longer allowed. Correct it before saving; it remains in your draft.' : 'An unsupported field must be retained in the exported draft.' }}</li></ul>
    </div>
    <p v-if="!schemaReady" role="alert" class="message error">Schema metadata is unavailable or unsupported. Editing is disabled; your record can still be exported.</p>
    <section v-if="schemaReady" class="editor-import-section panel-card" aria-labelledby="editor-import-title">
      <h2 id="editor-import-title" class="panel-title">Import suggestions</h2>
      <p>Use a repository or publication to suggest metadata for this draft.</p>
    <div class="editor-imports"><GithubImport v-if="schemaReady && config.schema && config.bridgeEndpoint" :endpoint="config.bridgeEndpoint" :schema="config.schema"
      :current="editorToResource(draft)" :identifier="config.revision ? String(draft.biotoolsID) : null" :disabled="unavailable"
      @apply="applySuggestions(draft, $event)" />
    <p v-else-if="schemaReady">GitHub import is unavailable. You can enter metadata manually.</p>
    <GithubImport v-if="schemaReady && config.schema && config.publicationEndpoint" source="publication" :endpoint="config.publicationEndpoint" :schema="config.schema"
      :current="editorToResource(draft)" :identifier="config.revision ? String(draft.biotoolsID) : null" :disabled="unavailable"
      @apply="applySuggestions(draft, $event)" /></div></section>
    <details class="editor-json-panel panel-card" @toggle="jsonOpen = ($event.target as HTMLDetailsElement).open">
      <summary class="panel-title">Tool entry as JSON <span class="editor-help" tabindex="0" role="img" aria-label="The current record in JSON format. Changes in the form and JSON are synchronized; save to publish them." title="The current record in JSON format. Changes in the form and JSON are synchronized; save to publish them.">ⓘ</span></summary>
      <label for="editor-json">Resource JSON</label>
      <textarea id="editor-json" ref="jsonInput" :value="raw" rows="14" wrap="off" :disabled="pending"
        :readonly="!schemaReady" spellcheck="false" :aria-invalid="jsonOpen && jsonIssues.length > 0"
        :aria-describedby="jsonOpen && jsonIssues.length ? 'json-feedback' : undefined" @input="updateJSON" />
      <div v-if="rawError || (validationMessage && jsonOpen)" class="json-actions">
        <button v-if="rawError" type="button" class="secondary" @click="restoreJSON">Restore JSON from form</button>
        <span v-if="validationMessage && jsonOpen" role="status" aria-label="Validation status">{{ validationMessage }}</span>
      </div>
      <div v-if="jsonOpen && jsonIssues.length" id="json-feedback" ref="jsonSummary" role="alert" tabindex="-1" class="json-error">
        <h2>{{ jsonIssues.length === 1 ? '1 issue in the JSON record' : jsonIssues.length + ' issues in the JSON record' }}</h2>
        <ul>
          <li v-for="(issue, index) in jsonIssues" :key="index">
            <button v-if="issueLocation(issue)" type="button" class="json-location" @click="focusJsonIssue(issue)">{{ issueLocation(issue) }}</button>
            {{ issue.message }}
          </li>
        </ul>
        <p v-if="rawError">Correct the JSON to resume form editing and saving.</p>
      </div>
    </details>
    <p v-if="rawError && !jsonOpen" class="message error" role="alert">Open Tool entry as JSON to correct the errors and resume editing.</p>
    <p v-if="validationMessage && !jsonOpen" role="status" aria-label="Validation status">{{ validationMessage }}</p>
    <form novalidate @submit.prevent="save()" :aria-busy="pending">
      <nav class="editor-sections panel-card" aria-label="Editor sections">
        <h2 class="panel-title">Sections</h2>
        <div class="editor-section-links">
          <a v-for="section in sections" :key="section.name" :href="`#${section.target}`"
            :aria-current="activeSection === section.name ? 'location' : undefined"
            @click="openSection($event, section.name, section.target)"><UiIcon :name="section.icon" />{{ section.label }}</a>
        </div>
      </nav>
      <div class="editor-content">
      <section v-show="activeSection === 'basic'" class="editor-card panel-card" aria-labelledby="editor-basic-title">
        <h2 id="editor-basic-title" class="panel-title"><UiIcon name="object" />Basic information</h2>
        <fieldset :disabled="unavailable" class="editor-fields" aria-labelledby="editor-basic-title">
        <div class="editor-pair">
          <div><label for="editor-name">{{ fields.name?.label || 'Name' }}</label><span v-if="fields.name?.required" class="required-label" aria-hidden="true">(required)</span>
            <input id="editor-name" v-model="draft.name" type="text" :required="fields.name?.required" :maxlength="fields.name?.maxLength" :aria-invalid="fieldErrors('name').length > 0" aria-describedby="error-name">
            <p id="error-name" class="editor-field-error">{{ fieldErrors('name').join(' ') }}</p></div>
          <div><label for="editor-biotoolsID">{{ fields.biotoolsID?.label || 'bio.tools ID' }}</label><span v-if="fields.biotoolsID?.required" class="required-label" aria-hidden="true">(required)</span>
            <input id="editor-biotoolsID" v-model="draft.biotoolsID" type="text" :required="fields.biotoolsID?.required" :maxlength="fields.biotoolsID?.maxLength" :readonly="!!config.revision" :aria-invalid="fieldErrors('biotoolsID').length > 0" aria-describedby="error-biotoolsID" @input="idEdited = true">
            <p id="error-biotoolsID" class="editor-field-error">{{ fieldErrors('biotoolsID').join(' ') }}</p></div>
        </div>
        <label for="editor-homepage">{{ fields.homepage?.label || 'Homepage' }}</label><span v-if="fields.homepage?.required" class="required-label" aria-hidden="true">(required)</span>
        <input id="editor-homepage" v-model="draft.homepage" type="text" inputmode="url" :required="fields.homepage?.required" :maxlength="fields.homepage?.maxLength" :aria-invalid="fieldErrors('homepage').length > 0" aria-describedby="error-homepage">
        <p id="error-homepage" class="editor-field-error">{{ fieldErrors('homepage').join(' ') }}</p>
        <label for="editor-description">{{ fields.description?.label || 'Description' }}</label><span v-if="fields.description?.required" class="required-label" aria-hidden="true">(required)</span>
        <textarea id="editor-description" v-model="draft.description" :required="fields.description?.required" :minlength="fields.description?.minLength" :maxlength="fields.description?.maxLength" rows="6" :aria-invalid="fieldErrors('description').length > 0" aria-describedby="error-description" />
        <p id="error-description" class="editor-field-error">{{ fieldErrors('description').join(' ') }}</p>
        <fieldset id="editor-toolType" class="editor-types" tabindex="-1" aria-describedby="error-toolType">
          <legend>{{ fields.toolType?.label || 'Tool type' }}</legend>
          <div v-for="type in types" :key="type.value" class="editor-type-choice" :class="{ selected: selectedTypes.includes(type.value) }">
            <label><input type="checkbox" :value="type.value" :checked="selectedTypes.includes(type.value)" @change="changeType(type.value, ($event.target as HTMLInputElement).checked)">{{ type.label }}</label>
            <details v-if="type.help" class="editor-type-help"><summary :aria-label="`About ${type.label}`">ⓘ</summary><p>{{ type.help }}</p></details>
          </div>
        </fieldset>
        <p id="error-toolType" class="editor-field-error">{{ fieldErrors('toolType').join(' ') }}</p>
      </fieldset></section>
      <FunctionEditor v-show="activeSection === 'function'" v-model="draft.function" :schema="fields.function" :endpoint="config.edamEndpoint" :errors="errors" :disabled="unavailable" />
      <MetadataEditor :active-section="activeSection" :draft="draft" :fields="fields" :endpoint="config.edamEndpoint" :errors="errors" :disabled="unavailable" />
      <PermissionEditor v-show="activeSection === 'editPermission'" v-model="draft.editPermission" :can-manage="config.canManagePermissions === true" :errors="errors" :disabled="unavailable" />
      <div class="editor-actions">
        <button type="submit" :disabled="unavailable || privateDraftPending || !!snapshot.blockers.length">{{ pending ? 'Working...' : config.revision ? 'Save changes' : 'Publish tool' }}</button>
        <button v-if="config.validateEndpoint" type="button" class="secondary" :disabled="unavailable || !!snapshot.blockers.length" @click="save(true)">Validate without saving</button>
        <button type="button" class="secondary" :disabled="pending || !dirty" @click="discard">Discard changes</button>
        <button type="button" class="secondary" @click="exportDraft">Export draft</button>
        <span role="status" aria-label="Save status">{{ pending ? 'Saving changes...' : dirty ? (unstoredChanges ? 'Unsaved changes' : 'Saved privately; not published') : saved ? (config.no_changes ? 'No changes detected.' : 'Changes saved.') : 'No unsaved changes' }}</span>
      </div>
      </div>
    </form>
  </div>
</template>

<style scoped>
.resource-editor { max-width: 1200px; }
.editor-heading { margin-bottom: 24px; }
.editor-heading-body { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; flex-wrap: wrap; }
.editor-heading a { white-space: nowrap; }
.editor-intro { color: #526d79; margin: 0; }
.editor-heading-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.editor-heading-feedback { margin: 8px 0 0; }
.editor-heading-feedback[role="alert"] { color: #842b29; }
.editor-preview { margin-bottom: 16px; }
.editor-preview iframe { width: 100%; height: 75vh; min-height: 500px; border: 1px solid #dce8ed; border-radius: 8px; background: white; }
.editor-id { color: #575757; margin: 0; overflow-wrap: anywhere; }
.private-drafts { margin-top: 12px; }
.private-drafts summary { cursor: pointer; color: var(--brand-dark); }
.private-drafts ul { padding: 0; list-style: none; }
.private-drafts li { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-block: 8px; }
.editor-imports { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.editor-import-section { --panel-title-background: #256052; margin-bottom: 16px; }
.editor-import-section > p { margin: 0 0 12px; color: #526d79; }
.editor-imports :deep(.github-import) { margin: 0; }
.editor-imports :deep(.github-import[open]) { grid-column: 1 / -1; }
.editor-imports > p { margin: 0; align-self: center; }
.editor-json-panel { --panel-title-background: #5e4677; margin-bottom: 20px; }
.editor-json-panel > summary { font-weight: 600; }
.editor-json-panel:not([open]) { padding-bottom: 0; }
.editor-json-panel:not([open]) > summary { margin-bottom: 0; border-radius: 7px; }
.editor-json-panel > summary:focus-visible { outline-offset: -4px; outline-color: #fff; }
.editor-json-panel label { display: block; margin-block: 12px 6px; }
.editor-json-panel textarea { min-height: 240px; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: var(--text-ui); line-height: 1.5; }
.editor-help { margin-left: 4px; cursor: help; }
.json-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; margin-top: 8px; }
.json-error { margin-top: 12px; padding: 12px; border-left: 3px solid #a94442; background: #fff4f2; color: #842b29; }
.json-error h2 { margin: 0; font-size: var(--text-heading); }
.json-error ul { margin: 6px 0; padding-inline-start: 24px; }
.json-error li + li { margin-top: 6px; }
.json-error p { margin: 8px 0 0; }
.json-error .json-location { display: inline; min-height: auto; max-width: 100%; border: 0; padding: 0; margin-inline-end: 4px;
  background: none; color: var(--brand-dark); font: inherit; font-weight: 600; text-align: start; text-decoration: underline; overflow-wrap: anywhere; }
.resource-editor form { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 24px; align-items: start; }
.editor-sections { position: sticky; top: 16px; display: block; margin: 0; font-size: var(--text-ui); }
.editor-section-links { display: flex; flex-direction: column; }
.editor-sections a { display: flex; align-items: center; gap: 8px; padding: 6px 8px; text-decoration: none; border-radius: 4px; }
.editor-sections a:hover { background: #e5f1f5; text-decoration: underline; }
.editor-sections a[aria-current="location"] { color: #fff; background: var(--brand); font-weight: 600; }
.editor-content { min-width: 0; }
.required-label { color: #526d79; font-size: var(--text-caption); font-weight: 400; }
.editor-fields label:has(+ .required-label) { display: inline-block; margin-right: 4px; }
.editor-fields { border: 0; padding: 0; margin: 0; min-width: 0; }
.editor-pair { display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }
.editor-pair > div { min-width: 0; }
textarea { width: 100%; min-height: 160px; resize: vertical; padding: 12px; border: 1px solid #767676; border-radius: 4px; font: inherit; }
input[readonly] { background: #f4f4f4; color: #575757; }
.editor-field-error { color: #a94442; min-height: 8px; margin: 4px 0 20px; overflow-wrap: anywhere; }
.editor-types { border: 0; padding: 0; margin: 0; display: grid; grid-template-columns: 1fr 1fr; gap: 4px 16px; min-width: 0; }
.editor-types legend { font-weight: 600; margin-bottom: 8px; padding: 0; }
.editor-types label { display: flex; align-items: center; gap: 10px; min-height: 36px; font-weight: 400; margin: 0; }
.editor-type-choice { display: flex; align-items: flex-start; gap: 8px; padding: 4px 8px; border: 1px solid var(--line); border-radius: 6px; }
.editor-type-choice.selected { border-color: var(--brand); background: var(--selection); color: var(--brand-dark); }
.editor-type-help { position: relative; }
.editor-type-help summary { color: #286090; list-style: none; min-height: 36px; }
.editor-type-help p { position: absolute; z-index: 2; width: min(320px, 70vw); margin: 0; padding: 12px; border: 1px solid #d6e2e7; border-radius: 6px; background: white; box-shadow: 0 4px 12px #173e4b22; }
.editor-types input { width: 18px; height: 18px; min-height: 18px; flex: 0 0 18px; accent-color: #337ab7; }
.editor-actions { border-top: 1px solid var(--line); padding: 16px; margin-top: 24px; display: flex; align-items: center; flex-wrap: wrap; gap: 12px; background: #fff; border-radius: 8px; }
.editor-actions span { color: #575757; }
.editor-errors { overflow-wrap: anywhere; }
.editor-errors h2 { font-size: 18px; margin-bottom: 8px; }
.editor-errors ul { margin: 0; padding-left: 20px; }
@media (min-width: 761px) {
  .editor-actions { position: sticky; bottom: 0; z-index: 2; box-shadow: 0 -4px 16px #173e4b14; }
}
@media (max-width: 760px) {
  .resource-editor form { grid-template-columns: minmax(0, 1fr); gap: 20px; }
  .editor-sections { position: static; }
  .editor-section-links { flex-direction: row; flex-wrap: wrap; gap: 4px; }
}
@media (max-width: 600px) {
  .editor-imports { grid-template-columns: minmax(0, 1fr); }
  .editor-pair { grid-template-columns: 1fr; gap: 0; }
  .editor-types { grid-template-columns: 1fr; }
}
</style>
