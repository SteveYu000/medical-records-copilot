// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { Extension } from '@tiptap/vue-3'
import { Plugin, PluginKey } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'

export const ghostKey = new PluginKey<{ position: number; text: string } | null>('medical-ghost')
export const GhostExtension = Extension.create({
  name: 'medicalGhost',
  addProseMirrorPlugins() {
    return [new Plugin({
      key: ghostKey,
      state: {
        init: () => null,
        apply(transaction, previous) {
          const ghost = transaction.getMeta(ghostKey)
          if (ghost !== undefined) return ghost
          return transaction.docChanged || transaction.selectionSet ? null : previous
        },
      },
      props: {
        decorations(state) {
          const ghost = ghostKey.getState(state)
          if (!ghost) return null
          return DecorationSet.create(state.doc, [Decoration.widget(ghost.position, () => {
            const span = document.createElement('span')
            span.className = 'completion-ghost'; span.textContent = ghost.text
            span.contentEditable = 'false'; span.setAttribute('aria-hidden', 'true')
            return span
          }, { side: 1, ignoreSelection: true })])
        },
      },
    })]
  },
})

