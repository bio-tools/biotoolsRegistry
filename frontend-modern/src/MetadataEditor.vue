<script setup lang="ts">
import { computed } from 'vue';
import SchemaFields from './SchemaFields.vue';
import type { EditorError, Field, ResourceEditor } from './resource-editor';
const props = defineProps<{ draft: ResourceEditor; fields: Record<string, Field>; endpoint: string; errors: EditorError[]; disabled: boolean; activeSection?: string }>();
const visible = computed(() => Object.entries(props.fields).filter(([name, field]) => field.writable &&
  !['name', 'description', 'homepage', 'toolType', 'function', 'editPermission'].includes(name)));
const basicFields = computed(() => Object.fromEntries(visible.value.filter(([, field]) =>
  field.kind !== 'object' && field.item?.kind !== 'object')));
const recordFields = computed(() => Object.fromEntries(visible.value.filter(([, field]) =>
  field.kind === 'object' || field.item?.kind === 'object')));
</script>
<template>
  <div class="metadata-editor">
    <section v-if="Object.keys(basicFields).length" v-show="!activeSection || activeSection === 'labels'"
      id="metadata-labels" tabindex="-1" class="metadata-section panel-card" aria-labelledby="metadata-labels-title">
      <h2 id="metadata-labels-title" class="panel-title">Labels</h2>
      <SchemaFields :record="draft" :fields="basicFields" :path="[]" :endpoint="endpoint" :errors="errors" :disabled="disabled" />
    </section>
    <SchemaFields v-for="(field, name) in recordFields" v-show="!activeSection || activeSection === name" :key="name"
      :record="draft" :fields="{ [name]: field }" :path="[]" :endpoint="endpoint" :errors="errors" :disabled="disabled" />
  </div>
</template>
<style>
.metadata-section { margin-top: 24px; }
.metadata-section h3 { font-size: 16px; margin: 0; }
.metadata-record { border: 1px solid var(--line); border-radius: 8px; padding: 16px; margin-block: 12px; background: var(--surface); }
.metadata-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px 24px; margin-block: 16px; }
.metadata-field, .metadata-strings { min-width: 0; }
.metadata-strings { border: 0; padding: 0; margin: 0; }
.metadata-strings legend { font-weight: 600; padding: 0; margin-bottom: 8px; }
.metadata-string { display: grid; grid-template-columns: minmax(0, 1fr) 32px; gap: 8px; align-items: center; margin-bottom: 8px; }
.metadata-string .nested-error { grid-column: 1 / -1; margin: 0; }
.metadata-editor select, .metadata-editor textarea { width: 100%; max-width: 100%; min-height: 44px; padding: 10px; font-family: inherit; color: #333; background: white; border: 1px solid #767676; border-radius: 4px; }
.metadata-editor textarea { min-height: 80px; resize: vertical; }
.visually-hidden { position: absolute; width: 1px; height: 1px; padding: 0; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
@media (max-width: 600px) { .metadata-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
