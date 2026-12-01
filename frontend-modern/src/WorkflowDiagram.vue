<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import type { Connection, Graph, Term } from './workflow-graph';

const props = defineProps<{ graph: Graph; unreviewedEdges: string[]; needsReview: string[] }>();
const arrowId = `${useId()}-workflow-arrow`;
const diagram = ref<HTMLElement>();
const paths = ref<Record<string, string>>({});
const viewBox = ref<string>();
const stepOrder = computed(() => new Map(props.graph.steps.map((step, index) => [step.id, index])));
const needsRoutingLane = computed(() => props.graph.connections.some(edge =>
  Math.abs(stepOrder.value.get(edge.to.step)! - stepOrder.value.get(edge.from.step)!) > 1));
const termLabel = (term: Term | null) => term?.term || term?.uri || 'Unknown';
const unreviewed = (edge: Connection) => props.unreviewedEdges.includes(edge.id) ||
  props.needsReview.includes(edge.from.step) || props.needsReview.includes(edge.to.step);
let observer: ResizeObserver | undefined;

function drawConnections() {
  const surface = diagram.value;
  if (!surface) return;
  const bounds = surface.getBoundingClientRect();
  viewBox.value = bounds.width && bounds.height ? `0 0 ${bounds.width} ${bounds.height}` : undefined;
  const anchors = new Map(Array.from(surface.querySelectorAll<HTMLElement>('[data-endpoint]'),
    element => [element.dataset.endpoint, element.getBoundingClientRect()]));
  const next: Record<string, string> = {};
  let detours = 0;
  for (const [index, edge] of props.graph.connections.entries()) {
    const start = anchors.get(JSON.stringify(['output', edge.from.step, edge.from.io]));
    const end = anchors.get(JSON.stringify(['input', edge.to.step, edge.to.io]));
    if (!start || !end) continue;
    const distance = stepOrder.value.get(edge.to.step)! - stepOrder.value.get(edge.from.step)!;
    const direction = Math.sign(distance);
    const x1 = (distance > 0 ? start.right : start.left) - bounds.left;
    const x2 = (distance > 0 ? end.left : end.right) - bounds.left - direction * 2;
    const y1 = (start.top + start.bottom) / 2 - bounds.top;
    const y2 = (end.top + end.bottom) / 2 - bounds.top;
    const offset = (index % 5 - 2) * 3;
    if (Math.abs(distance) === 1) {
      const middle = (x1 + x2) / 2 + offset;
      next[edge.id] = `M ${x1} ${y1} H ${middle} V ${y2} H ${x2}`;
    } else {
      // Route past intervening steps along the lower edge of the figure.
      const rail = bounds.height - 6 - (detours++ % 5) * 5;
      const gutter = direction * (14 + offset);
      next[edge.id] = `M ${x1} ${y1} H ${x1 + gutter} V ${rail} H ${x2 - gutter} V ${y2} H ${x2}`;
    }
  }
  paths.value = next;
}

function describe(edge: Connection) {
  const endpoint = (side: 'from' | 'to', direction: 'input' | 'output') => {
    const step = props.graph.steps.find(step => step.id === edge[side].step);
    const io = step?.function[direction].find(io => io.id === edge[side].io);
    return `${step?.resource.name} ${direction} (${termLabel(io?.data ?? null)}, ${io?.formats.map(termLabel).join(', ') || 'unknown format'})`;
  };
  return `${endpoint('from', 'output')} to ${endpoint('to', 'input')} · ${unreviewed(edge) ? 'Unreviewed' : edge.evidence}${edge.reason ? ` — ${edge.reason}` : ''}`;
}

function observeLayout() {
  observer?.disconnect();
  if (!diagram.value) return;
  observer?.observe(diagram.value);
  diagram.value.querySelectorAll('[data-endpoint]').forEach(element => observer?.observe(element));
  drawConnections();
}

onMounted(() => {
  if (typeof ResizeObserver !== 'undefined') observer = new ResizeObserver(drawConnections);
  observeLayout();
});
watch(() => props.graph, observeLayout, { deep: true, flush: 'post' });
onBeforeUnmount(() => observer?.disconnect());
</script>

<template>
  <figure class="workflow-figure">
    <figcaption>EDAM workflow figure</figcaption>
    <div class="diagram-scroll" role="region" aria-label="Workflow functions" tabindex="0">
      <div ref="diagram" class="diagram" :class="{ 'routing-lane': needsRoutingLane }">
        <ol class="diagram-steps">
          <li v-for="step in graph.steps" :key="step.id" class="diagram-step">
            <h3 class="tool-name"><a v-if="step.resource.id" :href="'/' + encodeURIComponent(step.resource.id)">{{ step.resource.name }}</a><template v-else>{{ step.resource.name }}</template></h3>
            <template v-for="(stage, index) in (['input', 'operation', 'output'] as const)" :key="stage">
              <div v-if="index" class="stage-arrow" aria-hidden="true"></div>
              <div class="function-stage">
                <h4>{{ stage }}</h4>
                <template v-if="stage === 'operation'">
                  <span v-for="(term, index) in step.function.operations" :key="index" class="edam-chip" data-edam-scope="operation">{{ termLabel(term) }}</span>
                  <span v-if="!step.function.operations.length">Not annotated</span>
                </template>
                <template v-else>
                  <div v-for="io in step.function[stage]" :key="io.id" class="io-row" :data-endpoint="JSON.stringify([stage, step.id, io.id])">
                    <span class="edam-chip" data-edam-scope="data">{{ termLabel(io.data) }}</span>
                    <span v-for="(format, index) in io.formats" :key="index" class="edam-chip" data-edam-scope="format">{{ termLabel(format) }}</span>
                    <span v-if="!io.formats.length" class="unknown-format">Unknown format</span>
                  </div>
                  <span v-if="!step.function[stage].length">Not annotated</span>
                </template>
              </div>
            </template>
            <p v-if="step.note" class="step-note">{{ step.note }}</p>
          </li>
        </ol>
        <svg class="connection-arrows" :viewBox="viewBox" role="img" aria-label="Connections between workflow steps" :aria-describedby="graph.connections.length ? arrowId + '-description' : undefined">
          <desc v-if="graph.connections.length" :id="arrowId + '-description'">{{ graph.connections.map(describe).join('. ') }}</desc>
          <defs><marker :id="arrowId" markerWidth="5" markerHeight="5" refX="5" refY="2.5" orient="auto"><path d="M0 0 L5 2.5 L0 5 Z" fill="currentColor" /></marker></defs>
          <path v-for="edge in graph.connections" :key="edge.id" :d="paths[edge.id]"
            fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"
            :stroke-dasharray="edge.evidence === 'exact' && !unreviewed(edge) ? undefined : '6 4'" :marker-end="`url(#${arrowId})`">
            <title>{{ describe(edge) }}</title>
          </path>
        </svg>
      </div>
    </div>
  </figure>
</template>

<style scoped>
.workflow-figure { container-type: inline-size; margin: 0 0 14px; padding: clamp(8px, 2vw, 16px); border-radius: 8px; background: #f4f8fa; }
figcaption { font-weight: 600; color: var(--brand-dark); margin-bottom: 12px; }
.diagram-scroll { overflow-x: auto; padding: 4px; }
.diagram { position: relative; width: max-content; }
.diagram.routing-lane { padding-bottom: 36px; }
.diagram-steps { display: flex; align-items: flex-start; gap: clamp(1.75rem, 11cqi, 2.75rem); list-style: none; padding: 0; margin: 0; }
.diagram-step { flex: 0 0 auto; width: clamp(7rem, 39cqi, 10rem); border: 1px solid var(--line); border-radius: 8px; background: #fff; }
.tool-name { font-size: 1rem; line-height: 1.25; margin: 0; padding: 9px; overflow-wrap: anywhere; }
.tool-name a { color: var(--brand-dark); text-decoration: underline; }
.function-stage { padding-inline: 8px; overflow-wrap: anywhere; font-size: .875rem; }
.function-stage:last-of-type { margin-bottom: 8px; }
.function-stage h4 { margin: 0 0 4px; text-transform: capitalize; color: var(--brand-dark); font-size: inherit; }
.io-row { display: flex; flex-wrap: wrap; align-items: center; gap: 3px; margin-inline: -8px; padding: 3px 8px; }
.function-stage .edam-chip { max-width: 100%; padding: 2px 5px; }
.step-note { font-size: .875rem; margin: 0; padding: 0 9px 9px; overflow-wrap: anywhere; white-space: pre-wrap; }
.stage-arrow { position: relative; height: 14px; width: 2px; background: #6a8794; margin: 4px auto 7px; }
.stage-arrow::after { content: ''; position: absolute; bottom: 0; left: -3px; border: 4px solid transparent; border-top-color: #6a8794; transform: translateY(45%); }
.connection-arrows { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; color: #315565; }
.connection-arrows path[marker-end] { pointer-events: stroke; }
</style>
