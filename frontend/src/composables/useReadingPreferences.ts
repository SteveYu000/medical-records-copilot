// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { computed, ref } from 'vue'
import { READER_FONT_SIZES, READER_FONT_STORAGE_KEY } from '../app/constants'

function fontIndex(value: string) {
  return (READER_FONT_SIZES as readonly string[]).indexOf(value)
}

export function useReadingPreferences() {
  const stored = sessionStorage.getItem(READER_FONT_STORAGE_KEY)
  const fontSize = ref<string>(stored && fontIndex(stored) >= 0 ? stored : READER_FONT_SIZES[0])
  const canDecrease = computed(() => fontIndex(fontSize.value) > 0)
  const canIncrease = computed(() => fontIndex(fontSize.value) < READER_FONT_SIZES.length - 1)

  function setFont(value: string) {
    if (fontIndex(value) < 0) return
    fontSize.value = value
    sessionStorage.setItem(READER_FONT_STORAGE_KEY, value)
  }

  function adjustFont(direction: number) {
    const current = Math.max(0, fontIndex(fontSize.value))
    const next = Math.min(READER_FONT_SIZES.length - 1, Math.max(0, current + direction))
    setFont(READER_FONT_SIZES[next]!)
  }

  return { fontSize, canDecrease, canIncrease, setFont, adjustFont }
}
