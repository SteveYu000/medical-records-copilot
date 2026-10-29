<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only AND MIT
Feather-derived icon paths: Copyright (c) 2013-2023 Cole Bemis, MIT.
See frontend/scripts/third-party/Feather.txt for the original terms.
-->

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
  'chevron-left': 'm15 6-6 6 6 6',
  'chevron-right': 'm9 6 6 6-6 6',
  'maximize': 'M8 3H3v5 M16 3h5v5 M21 16v5h-5 M3 16v5h5',
  'minimize': 'M8 3v5H3 M16 3v5h5 M21 16h-5v5 M3 16h5v5',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M4 21a8 8 0 0 1 16 0',
  clipboard: 'M9 4h6v3H9z M7 5H5v16h14V5h-2 M9 11h6 M9 15h6',
  'arrow-right': 'M5 12h14 M13 5l7 7-7 7',
  sparkles: 'M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8z M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z',
  'log-out': 'M9 21H5V3h4 M16 17l5-5-5-5 M21 12H9',
  plus: 'M12 5v14 M5 12h14',
  alert: 'M12 3l9 17H3z M12 9v5 M12 17h.01',
}
</script>
<template><svg viewBox="0 0 24 24" aria-hidden="true"><path :d="paths[name] ?? paths.files" /></svg></template>
