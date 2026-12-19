import type {
  ChecklistData,
  ChecklistSaved,
  FullCleanResult,
  HistoryData,
  HomeData,
  MembersData,
  Member,
  NotifyResult,
  Room,
  SettingsData,
  ShoppingList,
  TaskCadence,
} from '@/types'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function req<T>(url: string, options?: RequestInit): Promise<T> {
  // FormData bodies need the browser to set the multipart Content-Type itself.
  const isForm = options?.body instanceof FormData
  const r = await fetch(url, {
    ...(isForm ? {} : { headers: { 'Content-Type': 'application/json' } }),
    ...options,
  })
  if (!r.ok) {
    const body = await r.json().catch(() => null)
    const detail = (body as { detail?: string } | null)?.detail
    if (r.status === 413 && !detail) throw new ApiError(413, 'Photo is too big for the server')
    throw new ApiError(r.status, detail ?? r.statusText)
  }
  return r.json() as Promise<T>
}

export const api = {
  home: () => req<HomeData>('/api/home'),
  history: () => req<HistoryData>('/api/history'),

  rooms: () => req<Room[]>('/api/rooms'),
  addRoom: (name: string) =>
    req<Room>('/api/rooms', { method: 'POST', body: JSON.stringify({ name }) }),
  renameRoom: (oldName: string, name: string) =>
    req<Room>(`/api/rooms/${encodeURIComponent(oldName)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    }),
  reorderRooms: (order: string[]) =>
    req<Room[]>('/api/rooms/reorder', { method: 'POST', body: JSON.stringify({ order }) }),
  deleteRoom: (name: string) =>
    req<{ detail: string }>(`/api/rooms/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  addTask: (room: string, task: string) =>
    req<{ task: string }>(`/api/rooms/${encodeURIComponent(room)}/tasks`, {
      method: 'POST',
      body: JSON.stringify({ task }),
    }),
  renameTask: (room: string, task: string, newTask: string) =>
    req<Room>(`/api/rooms/${encodeURIComponent(room)}/tasks`, {
      method: 'PATCH',
      body: JSON.stringify({ task, new_task: newTask }),
    }),
  reorderTasks: (room: string, order: string[]) =>
    req<Room>(`/api/rooms/${encodeURIComponent(room)}/tasks/reorder`, {
      method: 'POST',
      body: JSON.stringify({ order }),
    }),
  setTaskCadence: (room: string, task: string, cadence: TaskCadence) =>
    req<Room>(`/api/rooms/${encodeURIComponent(room)}/tasks/cadence`, {
      method: 'PATCH',
      body: JSON.stringify({ task, cadence }),
    }),
  deleteTask: (room: string, task: string) =>
    req<{ detail: string }>(
      `/api/rooms/${encodeURIComponent(room)}/tasks/${encodeURIComponent(task)}`,
      { method: 'DELETE' },
    ),

  members: () => req<MembersData>('/api/members'),
  addMember: (name: string) =>
    req<Member>('/api/members', { method: 'POST', body: JSON.stringify({ name }) }),
  deleteMember: (name: string) =>
    req<{ detail: string }>(`/api/members/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  testNotifyMember: (name: string) =>
    req<{ sent: boolean; disabled: boolean }>(`/api/members/${encodeURIComponent(name)}/notify`, {
      method: 'POST',
    }),

  settings: () => req<SettingsData>('/api/settings'),
  updateSettings: (
    patch: Partial<Pick<SettingsData, 'timezone' | 'ntfy_base_url' | 'dashboard_url' | 'start_date'>>,
  ) =>
    req<SettingsData>('/api/settings', {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),
  addNotifyTime: (time: string) =>
    req<{ notify_times: string[] }>('/api/settings/notify-times', {
      method: 'POST',
      body: JSON.stringify({ time }),
    }),
  deleteNotifyTime: (time: string) =>
    req<{ notify_times: string[] }>(
      `/api/settings/notify-times/${encodeURIComponent(time)}`,
      { method: 'DELETE' },
    ),

  checklist: (member: string) =>
    req<ChecklistData>(`/api/checklist/${encodeURIComponent(member)}`),

  updateChecklistRooms: (member: string, rooms: Record<string, string[]>) =>
    req<ChecklistSaved>(`/api/checklist/${encodeURIComponent(member)}`, {
      method: 'POST',
      body: JSON.stringify({ rooms }),
    }),

  startFullClean: () => req<FullCleanResult>('/api/full-clean', { method: 'POST' }),
  stopFullClean: () => req<{ active: false }>('/api/full-clean', { method: 'DELETE' }),

  swapToday: (members?: [string, string]) =>
    req<{ active: boolean; assignments: Record<string, string> }>('/api/swap', {
      method: 'POST',
      ...(members ? { body: JSON.stringify({ members }) } : {}),
    }),
  undoSwapToday: () => req<{ active: false }>('/api/swap', { method: 'DELETE' }),

  notifyToday: () => req<NotifyResult>('/api/notify/today', { method: 'POST' }),

  lists: () => req<ShoppingList[]>('/api/lists'),
  addList: (name: string) =>
    req<ShoppingList>('/api/lists', { method: 'POST', body: JSON.stringify({ name }) }),
  deleteList: (name: string) =>
    req<{ detail: string }>(`/api/lists/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  addListItem: (list: string, item: string) =>
    req<ShoppingList>(`/api/lists/${encodeURIComponent(list)}/items`, {
      method: 'POST',
      body: JSON.stringify({ item }),
    }),
  setListItem: (list: string, item: string, done: boolean) =>
    req<ShoppingList>(`/api/lists/${encodeURIComponent(list)}/items`, {
      method: 'PUT',
      body: JSON.stringify({ item, done }),
    }),
  renameListItem: (list: string, item: string, newItem: string) =>
    req<ShoppingList>(`/api/lists/${encodeURIComponent(list)}/items`, {
      method: 'PATCH',
      body: JSON.stringify({ item, new_item: newItem }),
    }),
  reorderListItems: (list: string, order: string[]) =>
    req<ShoppingList>(`/api/lists/${encodeURIComponent(list)}/items/reorder`, {
      method: 'POST',
      body: JSON.stringify({ order }),
    }),
  deleteListItem: (list: string, item: string) =>
    req<ShoppingList>(
      `/api/lists/${encodeURIComponent(list)}/items/${encodeURIComponent(item)}`,
      { method: 'DELETE' },
    ),
  setListPhoto: (list: string, item: string, file: Blob, filename: string) => {
    const form = new FormData()
    form.append('item', item)
    form.append('file', file, filename)
    return req<ShoppingList>(`/api/lists/${encodeURIComponent(list)}/photo`, {
      method: 'PUT',
      body: form,
    })
  },
  removeListPhoto: (list: string, item: string) =>
    req<ShoppingList>(
      `/api/lists/${encodeURIComponent(list)}/photo/${encodeURIComponent(item)}`,
      { method: 'DELETE' },
    ),
  clearBought: (list: string) =>
    req<ShoppingList & { removed: number; cleared: { name: string; done: boolean }[]; staples: string[] }>(
      `/api/lists/${encodeURIComponent(list)}/clear`,
      { method: 'POST' },
    ),
  restoreListItems: (list: string, items: { name: string; done: boolean }[]) =>
    req<ShoppingList>(`/api/lists/${encodeURIComponent(list)}/restore`, {
      method: 'POST',
      body: JSON.stringify({ items }),
    }),
  listStaples: (list: string) =>
    req<{ staples: string[] }>(`/api/lists/${encodeURIComponent(list)}/staples`),
  deleteStaple: (list: string, item: string) =>
    req<{ staples: string[] }>(
      `/api/lists/${encodeURIComponent(list)}/staples/${encodeURIComponent(item)}`,
      { method: 'DELETE' },
    ),
}
