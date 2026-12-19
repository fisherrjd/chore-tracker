import { onBeforeUnmount, onMounted } from 'vue'

export type LiveEventName = 'lists.changed' | 'checklist.changed' | 'config.changed'

let source: EventSource | null = null
let refs = 0
const listeners = new Map<LiveEventName, Set<() => void>>()

function ensureSource() {
  if (typeof EventSource === 'undefined' || source) return
  source = new EventSource('/api/events')
  for (const name of ['lists.changed', 'checklist.changed', 'config.changed'] as LiveEventName[]) {
    source.addEventListener(name, () => {
      listeners.get(name)?.forEach((fn) => fn())
    })
  }
}

function releaseSource() {
  if (refs > 0 || !source) return
  source.close()
  source = null
}

/**
 * Subscribe a view to backend SSE invalidation events plus tab-visibility refetch.
 */
export function useLiveReload(events: LiveEventName[], reload: () => void | Promise<void>) {
  const onVisible = () => {
    if (document.visibilityState === 'visible') void reload()
  }

  onMounted(() => {
    refs += 1
    ensureSource()
    for (const ev of events) {
      let set = listeners.get(ev)
      if (!set) {
        set = new Set()
        listeners.set(ev, set)
      }
      set.add(reload)
    }
    document.addEventListener('visibilitychange', onVisible)
  })

  onBeforeUnmount(() => {
    document.removeEventListener('visibilitychange', onVisible)
    for (const ev of events) {
      listeners.get(ev)?.delete(reload)
    }
    refs = Math.max(0, refs - 1)
    releaseSource()
  })
}
