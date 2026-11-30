<script setup lang="ts">
import { computed } from "vue";
import DOMPurify from "dompurify";
import { marked } from "marked";

const props = defineProps<{
  source: string;
}>();

const renderedHtml = computed(() => {
  const raw = marked.parse(props.source || "", {
    gfm: true,
    breaks: true,
  }) as string;
  return DOMPurify.sanitize(raw);
});
</script>

<template>
  <!-- eslint-disable-next-line vue/no-v-html -->
  <div class="md-body" v-html="renderedHtml" />
</template>

<style scoped>
.md-body {
  font-size: 13.5px;
  line-height: 1.65;
  color: #0f172a;
  word-break: break-word;
}

.md-body :deep(h1),
.md-body :deep(h2),
.md-body :deep(h3),
.md-body :deep(h4) {
  margin: 14px 0 8px;
  font-weight: 700;
  color: #0f172a;
  line-height: 1.35;
}

.md-body :deep(h1) {
  font-size: 17px;
  padding-bottom: 6px;
  border-bottom: 1px solid rgba(37, 99, 235, 0.14);
}

.md-body :deep(h2) {
  font-size: 15px;
  color: #1e3a8a;
}

.md-body :deep(h3) {
  font-size: 14px;
  color: #1d4ed8;
}

.md-body :deep(> :first-child) {
  margin-top: 0;
}

.md-body :deep(> :last-child) {
  margin-bottom: 0;
}

.md-body :deep(p) {
  margin: 8px 0;
}

.md-body :deep(ul),
.md-body :deep(ol) {
  margin: 8px 0;
  padding-left: 20px;
}

.md-body :deep(li) {
  margin: 4px 0;
}

.md-body :deep(strong) {
  font-weight: 700;
  color: #0f172a;
}

.md-body :deep(code) {
  font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  padding: 1.5px 6px;
  border-radius: 6px;
  background: rgba(37, 99, 235, 0.08);
  color: #1d4ed8;
  border: 1px solid rgba(37, 99, 235, 0.14);
}

.md-body :deep(pre) {
  margin: 10px 0;
  padding: 12px 14px;
  border-radius: 12px;
  background: #f1f5fb;
  border: 1px solid rgba(37, 99, 235, 0.15);
  overflow-x: auto;
}

.md-body :deep(pre code) {
  padding: 0;
  border: none;
  background: transparent;
  color: #0f172a;
  font-size: 12px;
  line-height: 1.55;
}

.md-body :deep(blockquote) {
  margin: 10px 0;
  padding: 8px 14px;
  border-left: 3px solid #1a73e8;
  background: #eff6ff;
  border-radius: 0 10px 10px 0;
  color: #334155;
}

.md-body :deep(table) {
  width: 100%;
  border-collapse: collapse;
  margin: 10px 0;
  font-size: 12.5px;
  background: #ffffff;
  border-radius: 10px;
  overflow: hidden;
  border: 1px solid rgba(37, 99, 235, 0.16);
}

.md-body :deep(th),
.md-body :deep(td) {
  padding: 8px 11px;
  text-align: left;
  border-bottom: 1px solid rgba(37, 99, 235, 0.1);
  border-right: 1px solid rgba(37, 99, 235, 0.08);
}

.md-body :deep(th) {
  background: #eff6ff;
  font-weight: 700;
  color: #1e3a8a;
}

.md-body :deep(tr:last-child td) {
  border-bottom: none;
}

.md-body :deep(hr) {
  border: none;
  border-top: 1px solid rgba(37, 99, 235, 0.14);
  margin: 14px 0;
}
</style>
