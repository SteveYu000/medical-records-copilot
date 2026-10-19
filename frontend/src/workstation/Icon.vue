<script setup lang="ts">
defineProps<{ name: string }>()
const paths: Record<string, string> = {
  files: 'M7 7h14v14H7z M17 7V3H3v14h4 M11 12h6 M11 16h6',
  layout: 'M3 3h18v18H3z M3 9h18 M9 9v12',
  sliders: 'M4 5h16 M4 12h16 M4 19h16 M8 3v4 M16 10v4 M10 17v4',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18 M12 7v5l3 2',
  check: 'm5 12 4 4L19 6',
  x: 'm6 6 12 12 M6 18 18 6',
  mic: 'M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0z M5 10v2a7 7 0 0 0 14 0v-2 M12 19v3 M8 22h8',
  bookmark: 'm19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z',
  'file-plus': 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z M14 2v6h6 M12 12v6 M9 15h6',
  search: 'M11 3a8 8 0 1 0 0 16 8 8 0 0 0 0-16 M17 17l5 5',
  'chevron-up': 'm6 15 6-6 6 6',
  'chevron-down': 'm6 9 6 6 6-6',
}
</script>
<template><svg viewBox="0 0 24 24" aria-hidden="true"><path :d="paths[name] ?? paths.files" /></svg></template>
