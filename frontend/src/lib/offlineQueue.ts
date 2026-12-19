export interface QueuedListMutation {
  id?: number
  type: 'add' | 'toggle'
  list: string
  item: string
  done?: boolean
  createdAt: number
}

const DB_NAME = 'chore-tracker-offline'
const STORE_NAME = 'list-queue'
const DB_VERSION = 1

function openDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null)
  return new Promise((resolve) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        db.createObjectStore(STORE_NAME, { keyPath: 'id', autoIncrement: true })
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => resolve(null)
  })
}

export async function enqueueMutation(mutation: Omit<QueuedListMutation, 'id'>): Promise<boolean> {
  const db = await openDb()
  if (!db) return false
  return new Promise((resolve) => {
    const tx = db.transaction(STORE_NAME, 'readwrite')
    tx.objectStore(STORE_NAME).add(mutation)
    tx.oncomplete = () => resolve(true)
    tx.onerror = () => resolve(false)
  })
}

export async function listQueuedMutations(): Promise<QueuedListMutation[]> {
  const db = await openDb()
  if (!db) return []
  return new Promise((resolve) => {
    const tx = db.transaction(STORE_NAME, 'readonly')
    const req = tx.objectStore(STORE_NAME).getAll()
    req.onsuccess = () => resolve((req.result as QueuedListMutation[]) ?? [])
    req.onerror = () => resolve([])
  })
}

export async function deleteQueuedMutation(id: number): Promise<void> {
  const db = await openDb()
  if (!db) return
  return new Promise((resolve) => {
    const tx = db.transaction(STORE_NAME, 'readwrite')
    tx.objectStore(STORE_NAME).delete(id)
    tx.oncomplete = () => resolve()
    tx.onerror = () => resolve()
  })
}

export async function getQueueCount(): Promise<number> {
  const items = await listQueuedMutations()
  return items.length
}

export async function replayQueue(
  handler: (mutation: QueuedListMutation) => Promise<void>,
): Promise<{ replayed: number; remaining: number }> {
  const items = await listQueuedMutations()
  let replayed = 0
  for (const item of items) {
    try {
      await handler(item)
      if (item.id !== undefined) await deleteQueuedMutation(item.id)
      replayed += 1
    } catch {
      // Stop on network failure so order is preserved.
      break
    }
  }
  return { replayed, remaining: items.length - replayed }
}
