<script setup lang="ts">
import { Badge } from '@fisherrjd/ui/badge'
import { Button } from '@fisherrjd/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@fisherrjd/ui/card'
import { Checkbox } from '@fisherrjd/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@fisherrjd/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@fisherrjd/ui/dropdown-menu'
import { Input } from '@fisherrjd/ui/input'
import { PageHeader } from '@fisherrjd/ui/layout'
import { Separator } from '@fisherrjd/ui/separator'
import { Skeleton } from '@fisherrjd/ui/skeleton'
import { ConfirmDialog, EmptyState, ErrorState } from '@fisherrjd/ui/states'
import { swatch } from '@fisherrjd/ui/theme'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CameraIcon,
  CheckIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  EllipsisVerticalIcon,
  HistoryIcon,
  PencilIcon,
  PlusIcon,
  XIcon,
} from '@lucide/vue'
import { computed, onBeforeUnmount, onMounted, ref, useId, type VNode } from 'vue'
import { toast } from 'vue-sonner'
import { api, ApiError } from '@/lib/api'
import { useLiveReload } from '@/lib/events'
import { enqueueMutation, getQueueCount, replayQueue } from '@/lib/offlineQueue'
import { uploadPhoto } from '@/lib/photo'
import type { ListItem, ShoppingList } from '@/types'

const idPrefix = useId()
const lists = ref<ShoppingList[]>([])
const isOnline = ref(typeof navigator === 'undefined' ? true : navigator.onLine)
const pendingCount = ref(0)
const syncing = ref(false)
const staplesByList = ref<Record<string, string[]>>({})
const boughtOpen = ref<Record<string, boolean>>({})
const staplesOpen = ref<Record<string, boolean>>({})
const loading = ref(true)
const loadError = ref<string | null>(null)
const newList = ref('')
const adding = ref(false)
const newItemFor = ref<Record<string, string>>({})
const addingItemFor = ref<Record<string, boolean>>({})
const uploadingPhotoFor = ref<Record<string, boolean>>({})

const editingItem = ref<{ list: string; item: string } | null>(null)
const editingItemDraft = ref('')

const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback)

function replace(updated: ShoppingList) {
  const i = lists.value.findIndex((l) => l.name === updated.name)
  if (i >= 0) lists.value[i] = updated
}

function unboughtItems(list: ShoppingList) {
  return list.items.filter((i) => !i.done)
}

function boughtItems(list: ShoppingList) {
  return list.items.filter((i) => i.done)
}

function availableStaples(list: ShoppingList) {
  const onList = new Set(list.items.filter((i) => !i.done).map((i) => i.name))
  return (staplesByList.value[list.name] ?? []).filter((s) => !onList.has(s))
}

async function loadStaples(listName: string) {
  try {
    const res = await api.listStaples(listName)
    staplesByList.value[listName] = res.staples
  } catch {
    // non-critical drawer
  }
}

async function load(silent = false) {
  if (!silent) {
    loading.value = true
    loadError.value = null
  }
  try {
    lists.value = await api.lists()
    await Promise.all(lists.value.map((l) => loadStaples(l.name)))
  } catch (e) {
    if (!silent) {
      loadError.value = message(e, 'Failed to load lists')
      toast.error('Failed to load lists')
    }
  } finally {
    if (!silent) loading.value = false
  }
}

async function addList() {
  const name = newList.value.trim()
  if (!name) return
  adding.value = true
  try {
    lists.value.push(await api.addList(name))
    staplesByList.value[name] = []
    newList.value = ''
    toast.success(`Added list '${name}'`)
  } catch (e) {
    toast.error(message(e, 'Failed to add list'))
  } finally {
    adding.value = false
  }
}

async function deleteList(name: string) {
  try {
    await api.deleteList(name)
    clearAttached(name)
    delete staplesByList.value[name]
    lists.value = lists.value.filter((l) => l.name !== name)
    toast.success(`Removed list '${name}'`)
  } catch (e) {
    toast.error(message(e, 'Failed to remove list'))
  }
}

// photo picked in the add form, kept per list (with an object URL for the chip preview)
const attached = ref<Record<string, { file: File; url: string }>>({})
const attachInput = ref<HTMLInputElement | null>(null)
const attachTarget = ref('')

function pickAttach(list: string) {
  attachTarget.value = list
  attachInput.value?.click()
}

function onAttachPicked(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !attachTarget.value) return
  clearAttached(attachTarget.value)
  attached.value[attachTarget.value] = { file, url: URL.createObjectURL(file) }
}

function clearAttached(list: string) {
  const a = attached.value[list]
  if (!a) return
  URL.revokeObjectURL(a.url)
  delete attached.value[list]
}

function photoKey(list: string, item: string) {
  return `${list}\0${item}`
}

async function refreshQueueCount() {
  pendingCount.value = await getQueueCount()
}

async function flushOfflineQueue() {
  if (!isOnline.value || syncing.value) return
  const count = await getQueueCount()
  if (!count) {
    pendingCount.value = 0
    return
  }
  syncing.value = true
  try {
    const res = await replayQueue(async (m) => {
      if (m.type === 'add') await api.addListItem(m.list, m.item)
      else await api.setListItem(m.list, m.item, m.done ?? false)
    })
    pendingCount.value = res.remaining
    if (res.replayed > 0) {
      toast.success(`Synced ${res.replayed} offline change${res.replayed === 1 ? '' : 's'}`)
      await load(true)
    }
  } finally {
    syncing.value = false
  }
}

function isNetworkFailure(e: unknown): boolean {
  return !navigator.onLine || (e instanceof TypeError && !(e instanceof ApiError))
}

function onOnline() {
  isOnline.value = true
  void flushOfflineQueue()
}

function onOffline() {
  isOnline.value = false
}

function applyOptimisticAdd(listName: string, itemName: string) {
  const sl = lists.value.find((l) => l.name === listName)
  if (!sl) return
  const existing = sl.items.find((i) => i.name === itemName)
  if (existing) {
    if (existing.done) {
      existing.done = false
      sl.remaining += 1
      sl.bought = Math.max(0, sl.bought - 1)
    }
  } else {
    sl.items.push({ name: itemName, done: false, image_url: null })
    sl.remaining += 1
  }
}

function applyOptimisticToggle(listName: string, itemName: string, done: boolean) {
  const sl = lists.value.find((l) => l.name === listName)
  const entry = sl?.items.find((i) => i.name === itemName)
  if (!sl || !entry || entry.done === done) return
  entry.done = done
  if (done) {
    sl.remaining = Math.max(0, sl.remaining - 1)
    sl.bought += 1
  } else {
    sl.remaining += 1
    sl.bought = Math.max(0, sl.bought - 1)
  }
}

async function addItem(list: string, explicit?: string) {
  const item = (explicit ?? newItemFor.value[list] ?? '').trim()
  if (!item || addingItemFor.value[list]) return
  const photo = explicit ? undefined : attached.value[list]?.file
  addingItemFor.value[list] = true
  try {
    if (!isOnline.value) {
      const ok = await enqueueMutation({ type: 'add', list, item, createdAt: Date.now() })
      if (ok) {
        applyOptimisticAdd(list, item)
        if (!explicit) newItemFor.value[list] = ''
        await refreshQueueCount()
        toast('Saved offline — will sync when back online')
      } else {
        toast.error('Offline and local storage is unavailable')
      }
      return
    }
    try {
      replace(await api.addListItem(list, item))
      if (!explicit) newItemFor.value[list] = ''
    } catch (e) {
      if (isNetworkFailure(e)) {
        const ok = await enqueueMutation({ type: 'add', list, item, createdAt: Date.now() })
        if (ok) {
          applyOptimisticAdd(list, item)
          if (!explicit) newItemFor.value[list] = ''
          await refreshQueueCount()
          toast('Saved offline — will sync when back online')
          return
        }
      }
      toast.error(message(e, 'Failed to add item'))
      return
    }
    if (!photo) return
    uploadingPhotoFor.value[photoKey(list, item)] = true
    try {
      replace(await uploadPhoto(list, item, photo))
    } catch (e) {
      toast.error(message(e, 'Failed to save photo'))
    } finally {
      delete uploadingPhotoFor.value[photoKey(list, item)]
    }
    clearAttached(list)
  } finally {
    addingItemFor.value[list] = false
  }
}

async function setItem(list: string, item: string, done: boolean) {
  if (!isOnline.value) {
    const ok = await enqueueMutation({ type: 'toggle', list, item, done, createdAt: Date.now() })
    if (ok) {
      applyOptimisticToggle(list, item, done)
      await refreshQueueCount()
      toast('Saved offline — will sync when back online')
    }
    return
  }
  try {
    replace(await api.setListItem(list, item, done))
    if (done) void loadStaples(list)
  } catch (e) {
    if (isNetworkFailure(e)) {
      const ok = await enqueueMutation({ type: 'toggle', list, item, done, createdAt: Date.now() })
      if (ok) {
        applyOptimisticToggle(list, item, done)
        await refreshQueueCount()
        toast('Saved offline — will sync when back online')
        return
      }
    }
    toast.error(message(e, 'Failed to update item'))
  }
}

// `autofocus` only works on page load, not on inputs added later
function focusInput(vnode: VNode) {
  ;(vnode.el as HTMLInputElement | null)?.focus()
}

function startRenameItem(list: string, item: string) {
  editingItem.value = { list, item }
  editingItemDraft.value = item
}

async function saveRenameItem(list: string, oldItem: string) {
  const next = editingItemDraft.value.trim()
  if (!next || next === oldItem) {
    editingItem.value = null
    return
  }
  try {
    replace(await api.renameListItem(list, oldItem, next))
    editingItem.value = null
  } catch (e) {
    toast.error(message(e, 'Failed to rename item'))
  }
}

async function moveItem(list: ShoppingList, groupItems: ListItem[], index: number, delta: -1 | 1) {
  const target = index + delta
  if (target < 0 || target >= groupItems.length) return
  const groupOrder = groupItems.map((i) => i.name)
  const [moved] = groupOrder.splice(index, 1)
  groupOrder.splice(target, 0, moved!)
  const other = list.items.filter((i) => i.done !== groupItems[0]!.done).map((i) => i.name)
  const nextOrder = groupItems[0]!.done ? [...other, ...groupOrder] : [...groupOrder, ...other]
  try {
    replace(await api.reorderListItems(list.name, nextOrder))
  } catch (e) {
    toast.error(message(e, 'Failed to reorder items'))
  }
}

async function deleteItem(list: string, item: string) {
  try {
    replace(await api.deleteListItem(list, item))
  } catch (e) {
    toast.error(message(e, 'Failed to remove item'))
  }
}

async function deleteStaple(list: string, item: string) {
  try {
    const res = await api.deleteStaple(list, item)
    staplesByList.value[list] = res.staples
  } catch (e) {
    toast.error(message(e, 'Failed to remove staple'))
  }
}

async function clearBought(list: string) {
  try {
    const { removed, cleared, staples, ...updated } = await api.clearBought(list)
    replace(updated)
    staplesByList.value[list] = staples
    toast.success(`Cleared ${removed} bought item${removed === 1 ? '' : 's'} from ${list}`, {
      action: cleared.length
        ? {
            label: 'Undo',
            onClick: () => {
              void api
                .restoreListItems(list, cleared)
                .then((restored) => {
                  replace(restored)
                  toast.success(`Restored ${cleared.length} item${cleared.length === 1 ? '' : 's'}`)
                })
                .catch((err) => toast.error(message(err, 'Failed to undo clear')))
            },
          }
        : undefined,
    })
  } catch (e) {
    toast.error(message(e, 'Failed to clear bought items'))
  }
}

const fileInput = ref<HTMLInputElement | null>(null)
const pickTarget = ref<{ list: string; item: string; replacing: boolean } | null>(null)
const viewing = ref<{ list: string; item: string } | null>(null)

const viewedItem = computed(
  () => lists.value.find((l) => l.name === viewing.value?.list)?.items.find((i) => i.name === viewing.value?.item) ?? null,
)
const viewerOpen = computed({
  get: () => viewedItem.value !== null,
  set: (v) => {
    if (!v) viewing.value = null
  },
})

function pickPhoto(list: string, item: string, replacing: boolean) {
  pickTarget.value = { list, item, replacing }
  fileInput.value?.click()
}

async function onPicked(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  const target = pickTarget.value
  input.value = ''
  if (!file || !target) return
  const key = photoKey(target.list, target.item)
  if (uploadingPhotoFor.value[key]) return
  uploadingPhotoFor.value[key] = true
  try {
    replace(await uploadPhoto(target.list, target.item, file))
    toast.success(target.replacing ? `Photo replaced on ${target.item}` : `Photo added to ${target.item}`)
  } catch (err) {
    toast.error(message(err, 'Failed to save photo'))
  } finally {
    delete uploadingPhotoFor.value[key]
  }
}

async function removePhoto(list: string, item: string) {
  try {
    replace(await api.removeListPhoto(list, item))
    viewing.value = null
    toast.success(`Photo removed from ${item}`)
  } catch (e) {
    toast.error(message(e, 'Failed to remove photo'))
  }
}

useLiveReload(['lists.changed'], () => {
  if (editingItem.value) return
  void load(true)
})

onBeforeUnmount(() => {
  window.removeEventListener('online', onOnline)
  window.removeEventListener('offline', onOffline)
  for (const list of Object.keys(attached.value)) clearAttached(list)
})

onMounted(() => {
  window.addEventListener('online', onOnline)
  window.addEventListener('offline', onOffline)
  void refreshQueueCount()
  void flushOfflineQueue()
  void load()
})
</script>

<template>
  <div class="space-y-6">
    <PageHeader
      title="Lists"
      description="One list per store or purpose. Shared with the whole household and kept until you remove it."
    />

    <Card v-if="!isOnline || syncing || pendingCount > 0" class="border-warning/40 bg-warning/10 py-3">
      <CardContent class="flex flex-wrap items-center justify-between gap-2 px-4 text-sm">
        <span v-if="!isOnline">
          Offline — showing cached lists.
          <template v-if="pendingCount"> {{ pendingCount }} change{{ pendingCount === 1 ? '' : 's' }} queued to sync.</template>
        </span>
        <span v-else-if="syncing">
          Syncing {{ pendingCount }} offline change{{ pendingCount === 1 ? '' : 's' }}…
        </span>
        <span v-else>
          {{ pendingCount }} offline change{{ pendingCount === 1 ? '' : 's' }} waiting to sync.
        </span>
        <Button v-if="isOnline && pendingCount > 0 && !syncing" variant="outline" size="xs" @click="flushOfflineQueue">
          Sync now
        </Button>
      </CardContent>
    </Card>

    <form class="flex gap-2" @submit.prevent="addList">
      <Input v-model="newList" placeholder="List name (e.g. Costco)" class="max-w-xs" />
      <Button type="submit" :disabled="adding || !newList.trim()">
        <PlusIcon />
        Add list
      </Button>
    </form>

    <div v-if="loading" class="grid gap-4 sm:grid-cols-2">
      <Skeleton v-for="i in 2" :key="i" class="h-48" />
    </div>

    <ErrorState
      v-else-if="loadError"
      title="Couldn't load lists"
      :description="loadError"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="load()">Retry</Button>
      </template>
    </ErrorState>

    <EmptyState v-else-if="!lists.length" title="No lists yet" description="Add one above." />

    <div v-else class="grid items-start gap-4 sm:grid-cols-2">
      <Card
        v-for="(list, i) in lists"
        :key="list.name"
        class="rise-in gap-0 overflow-hidden p-0"
        :style="[{ animationDelay: `${Math.min(i, 8) * 40}ms` }, swatch(i, { primary: true })]"
      >
        <CardHeader class="bg-swatch px-5 py-3 text-swatch-foreground">
          <div class="flex items-center justify-between gap-2">
            <CardTitle class="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-lg">
              <span class="min-w-0 wrap-anywhere">{{ list.name }}</span>
              <Badge v-if="list.items.length" variant="outline" class="border-current bg-background/25 text-swatch-foreground">
                {{ list.remaining ? `${list.remaining} to buy` : 'all bought' }}
              </Badge>
            </CardTitle>
            <ConfirmDialog
              destructive
              :title="`Remove the ${list.name} list?`"
              description="Everything on it goes too."
              confirm-label="Remove list"
              @confirm="deleteList(list.name)"
            >
              <Button variant="ghost" size="xs" class="text-swatch-foreground hover:bg-background/25">Remove</Button>
            </ConfirmDialog>
          </div>
        </CardHeader>
        <CardContent class="@container space-y-3 px-5 py-4">
          <div v-if="unboughtItems(list).length" class="space-y-1">
            <div
              v-for="(item, j) in unboughtItems(list)"
              :key="item.name"
              class="group -mx-2 flex items-center gap-2 rounded-md px-2 py-1 transition-colors hover:bg-muted/50"
            >
              <template v-if="editingItem?.list === list.name && editingItem?.item === item.name">
                <form class="flex flex-1 items-center gap-1" @submit.prevent="saveRenameItem(list.name, item.name)">
                  <Input v-model="editingItemDraft" class="h-8 text-sm" autofocus @vue:mounted="focusInput" />
                  <Button type="submit" size="icon-xs" variant="secondary" aria-label="Save item">
                    <CheckIcon class="size-3.5" />
                  </Button>
                  <Button type="button" size="icon-xs" variant="ghost" aria-label="Cancel" @click="editingItem = null">
                    <XIcon class="size-3.5" />
                  </Button>
                </form>
              </template>
              <template v-else>
                <Checkbox
                  :id="`${idPrefix}-${i}-todo-${j}`"
                  :model-value="item.done"
                  @update:model-value="(v) => setItem(list.name, item.name, v === true)"
                />
                <label
                  :for="`${idPrefix}-${i}-todo-${j}`"
                  class="min-w-0 flex-1 cursor-pointer py-1 text-sm wrap-anywhere"
                >
                  {{ item.name }}
                </label>
                <button
                  type="button"
                  class="hidden size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground/60 hover:text-foreground disabled:opacity-30 @sm:flex"
                  :aria-label="`Move ${item.name} up`"
                  :disabled="j === 0"
                  @click="moveItem(list, unboughtItems(list), j, -1)"
                >
                  <ArrowUpIcon class="size-3.5" />
                </button>
                <button
                  type="button"
                  class="hidden size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground/60 hover:text-foreground disabled:opacity-30 @sm:flex"
                  :aria-label="`Move ${item.name} down`"
                  :disabled="j === unboughtItems(list).length - 1"
                  @click="moveItem(list, unboughtItems(list), j, 1)"
                >
                  <ArrowDownIcon class="size-3.5" />
                </button>
                <button
                  type="button"
                  class="hidden size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground/60 hover:text-foreground @sm:flex"
                  :aria-label="`Rename ${item.name}`"
                  @click="startRenameItem(list.name, item.name)"
                >
                  <PencilIcon class="size-3.5" />
                </button>
                <button
                  v-if="item.image_url"
                  type="button"
                  class="size-10 shrink-0 overflow-hidden rounded-md border"
                  :aria-label="`View photo of ${item.name}`"
                  :disabled="uploadingPhotoFor[photoKey(list.name, item.name)]"
                  @click="viewing = { list: list.name, item: item.name }"
                >
                  <img :src="item.image_url" :alt="item.name" class="size-full object-cover" />
                </button>
                <button
                  v-else
                  type="button"
                  class="hidden size-10 shrink-0 items-center justify-center rounded-md border border-dashed text-muted-foreground transition-colors hover:text-foreground disabled:opacity-50 @sm:flex"
                  :aria-label="`Add photo to ${item.name}`"
                  :disabled="uploadingPhotoFor[photoKey(list.name, item.name)]"
                  @click="pickPhoto(list.name, item.name, false)"
                >
                  <CameraIcon class="size-4" />
                </button>
                <button
                  type="button"
                  class="hidden min-h-10 min-w-10 shrink-0 items-center justify-center rounded-md text-muted-foreground/60 transition-colors hover:text-destructive @sm:flex"
                  :aria-label="`Remove ${item.name}`"
                  @click="deleteItem(list.name, item.name)"
                >
                  <XIcon class="size-4" />
                </button>
                <!-- narrow cards: the same actions behind one button, so the name gets the room -->
                <DropdownMenu>
                  <DropdownMenuTrigger as-child>
                    <button
                      type="button"
                      class="-mr-2 flex size-10 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:text-foreground @sm:hidden"
                      :aria-label="`Actions for ${item.name}`"
                    >
                      <EllipsisVerticalIcon class="size-4" />
                    </button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem class="min-h-10" @select="startRenameItem(list.name, item.name)">
                      <PencilIcon />
                      Rename
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      v-if="!item.image_url"
                      class="min-h-10"
                      :disabled="uploadingPhotoFor[photoKey(list.name, item.name)]"
                      @select="pickPhoto(list.name, item.name, false)"
                    >
                      <CameraIcon />
                      Add photo
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      class="min-h-10"
                      :disabled="j === 0"
                      @select="moveItem(list, unboughtItems(list), j, -1)"
                    >
                      <ArrowUpIcon />
                      Move up
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      class="min-h-10"
                      :disabled="j === unboughtItems(list).length - 1"
                      @select="moveItem(list, unboughtItems(list), j, 1)"
                    >
                      <ArrowDownIcon />
                      Move down
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem class="min-h-10" variant="destructive" @select="deleteItem(list.name, item.name)">
                      <XIcon />
                      Remove
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </template>
            </div>
          </div>
          <p v-else-if="!boughtItems(list).length" class="text-xs text-muted-foreground">Nothing on the list.</p>

          <div v-if="boughtItems(list).length" class="space-y-2 rounded-md border border-border/70 bg-muted/20 p-2">
            <div class="flex items-center justify-between gap-2">
              <button
                type="button"
                class="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground"
                @click="boughtOpen[list.name] = !(boughtOpen[list.name] ?? false)"
              >
                <ChevronDownIcon v-if="boughtOpen[list.name]" class="size-3.5" />
                <ChevronRightIcon v-else class="size-3.5" />
                Bought ({{ boughtItems(list).length }})
              </button>
              <Button type="button" variant="outline" size="xs" @click="clearBought(list.name)">
                Clear {{ list.bought }} bought
              </Button>
            </div>
            <div v-if="boughtOpen[list.name]" class="space-y-1 pt-1">
              <div
                v-for="(item, j) in boughtItems(list)"
                :key="item.name"
                class="flex items-center gap-2 rounded-md px-1 py-0.5 hover:bg-muted/50"
              >
                <Checkbox
                  :id="`${idPrefix}-${i}-done-${j}`"
                  :model-value="item.done"
                  @update:model-value="(v) => setItem(list.name, item.name, v === true)"
                />
                <label
                  :for="`${idPrefix}-${i}-done-${j}`"
                  class="min-w-0 flex-1 cursor-pointer py-1 text-sm wrap-anywhere text-muted-foreground line-through"
                >
                  {{ item.name }}
                </label>
                <button
                  v-if="item.image_url"
                  type="button"
                  class="size-8 shrink-0 overflow-hidden rounded-md border"
                  :aria-label="`View photo of ${item.name}`"
                  @click="viewing = { list: list.name, item: item.name }"
                >
                  <img :src="item.image_url" :alt="item.name" class="size-full object-cover" />
                </button>
                <button
                  type="button"
                  class="flex min-h-9 min-w-9 shrink-0 items-center justify-center rounded-md text-muted-foreground/60 hover:text-destructive"
                  :aria-label="`Remove ${item.name}`"
                  @click="deleteItem(list.name, item.name)"
                >
                  <XIcon class="size-3.5" />
                </button>
              </div>
            </div>
          </div>

          <Separator />

          <form class="flex gap-2" @submit.prevent="addItem(list.name)">
            <Input v-model="newItemFor[list.name]" placeholder="Add an item…" class="h-8 text-sm" />
            <Button
              type="button"
              size="sm"
              variant="outline"
              aria-label="Attach a photo"
              @click="pickAttach(list.name)"
            >
              <CameraIcon />
            </Button>
            <Button
              type="submit"
              size="sm"
              variant="secondary"
              :disabled="addingItemFor[list.name] || !newItemFor[list.name]?.trim()"
            >
              {{ addingItemFor[list.name] ? 'Adding…' : 'Add' }}
            </Button>
          </form>
          <div v-if="attached[list.name]" class="flex items-center gap-2 text-xs text-muted-foreground">
            <img :src="attached[list.name].url" alt="" class="size-8 rounded-md border object-cover" />
            <span class="flex-1">Photo attached</span>
            <button
              type="button"
              class="flex min-h-9 min-w-9 items-center justify-center rounded-md transition-colors hover:text-destructive"
              aria-label="Remove attached photo"
              @click="clearAttached(list.name)"
            >
              <XIcon class="size-4" />
            </button>
          </div>

          <div v-if="availableStaples(list).length" class="space-y-1.5 pt-1">
            <button
              type="button"
              class="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground"
              @click="staplesOpen[list.name] = !(staplesOpen[list.name] ?? false)"
            >
              <HistoryIcon class="size-3.5" />
              Staples ({{ availableStaples(list).length }})
              <ChevronDownIcon v-if="staplesOpen[list.name]" class="size-3.5" />
              <ChevronRightIcon v-else class="size-3.5" />
            </button>
            <div v-if="staplesOpen[list.name]" class="flex flex-wrap gap-1.5">
              <Badge
                v-for="staple in availableStaples(list)"
                :key="staple"
                variant="secondary"
                class="max-w-full gap-1 pr-1 whitespace-normal"
              >
                <button
                  type="button"
                  class="min-w-0 text-left wrap-anywhere hover:text-primary"
                  @click="addItem(list.name, staple)"
                >
                  + {{ staple }}
                </button>
                <button
                  type="button"
                  class="shrink-0 rounded-full p-0.5 text-muted-foreground hover:text-destructive"
                  :aria-label="`Forget staple ${staple}`"
                  @click="deleteStaple(list.name, staple)"
                >
                  <XIcon class="size-3" />
                </button>
              </Badge>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>

    <input ref="fileInput" type="file" accept="image/*" class="hidden" @change="onPicked" />
    <input ref="attachInput" type="file" accept="image/*" class="hidden" @change="onAttachPicked" />

    <Dialog v-model:open="viewerOpen">
      <DialogContent v-if="viewedItem && viewing">
        <DialogTitle>{{ viewedItem.name }}</DialogTitle>
        <DialogDescription>On {{ viewing.list }}</DialogDescription>
        <img
          v-if="viewedItem.image_url"
          :src="viewedItem.image_url"
          :alt="viewedItem.name"
          class="max-h-[60vh] w-full object-contain"
        />
        <DialogFooter>
          <Button type="button" variant="outline" @click="pickPhoto(viewing.list, viewing.item, true)">
            Replace photo
          </Button>
          <Button type="button" variant="destructive" @click="removePhoto(viewing.list, viewing.item)">
            Remove photo
          </Button>
          <Button type="button" variant="secondary" @click="viewing = null">Close</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
