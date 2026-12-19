<script setup lang="ts">
import { Badge } from '@fisherrjd/ui/badge'
import { Button } from '@fisherrjd/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@fisherrjd/ui/card'
import { Input } from '@fisherrjd/ui/input'
import { PageHeader } from '@fisherrjd/ui/layout'
import { Separator } from '@fisherrjd/ui/separator'
import { Skeleton } from '@fisherrjd/ui/skeleton'
import { ConfirmDialog, EmptyState, ErrorState } from '@fisherrjd/ui/states'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CheckIcon,
  PencilIcon,
  PlusIcon,
  XIcon,
} from '@lucide/vue'
import { onMounted, ref } from 'vue'
import { toast } from 'vue-sonner'
import { api, ApiError } from '@/lib/api'
import { useLiveReload } from '@/lib/events'
import type { Room, TaskCadence } from '@/types'

const CADENCES: TaskCadence[] = ['always', 'weekly', 'biweekly', 'monthly', 'once']

const rooms = ref<Room[]>([])
const lastCleanedDays = ref<Record<string, number>>({})
const loading = ref(true)
const loadError = ref<string | null>(null)
const newRoom = ref('')
const adding = ref(false)
const newTaskFor = ref<Record<string, string>>({})

const editingRoom = ref<string | null>(null)
const editingRoomDraft = ref('')
const editingTask = ref<{ room: string; task: string } | null>(null)
const editingTaskDraft = ref('')

async function load(silent = false) {
  if (!silent) {
    loading.value = true
    loadError.value = null
  }
  try {
    const [roomList, history] = await Promise.all([api.rooms(), api.history().catch(() => null)])
    rooms.value = roomList
    if (history) lastCleanedDays.value = history.last_cleaned_days
  } catch (e) {
    if (!silent) {
      loadError.value = e instanceof Error ? e.message : 'Failed to load rooms'
      toast.error('Failed to load rooms')
    }
  } finally {
    if (!silent) loading.value = false
  }
}

function lastCleanedLabel(roomName: string): string | null {
  const days = lastCleanedDays.value[roomName]
  if (days === undefined) return null
  if (days === 0) return 'Cleaned today'
  if (days === 1) return 'Cleaned 1 day ago'
  return `Cleaned ${days} days ago`
}

async function setCadence(roomName: string, task: string, cadence: TaskCadence) {
  try {
    const updated = await api.setTaskCadence(roomName, task, cadence)
    const idx = rooms.value.findIndex((r) => r.name === roomName)
    if (idx >= 0) rooms.value[idx] = updated
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to update cadence')
  }
}

async function addRoom() {
  const name = newRoom.value.trim()
  if (!name) return
  adding.value = true
  try {
    const room = await api.addRoom(name)
    rooms.value.push(room)
    newRoom.value = ''
    toast.success(`Added room '${name}'`)
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to add room')
  } finally {
    adding.value = false
  }
}

function startRenameRoom(name: string) {
  editingRoom.value = name
  editingRoomDraft.value = name
}

async function saveRenameRoom(oldName: string) {
  const next = editingRoomDraft.value.trim()
  if (!next || next === oldName) {
    editingRoom.value = null
    return
  }
  try {
    const updated = await api.renameRoom(oldName, next)
    const idx = rooms.value.findIndex((r) => r.name === oldName)
    if (idx >= 0) rooms.value[idx] = updated
    editingRoom.value = null
    toast.success(`Renamed room to '${updated.name}'`)
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to rename room')
  }
}

async function moveRoom(index: number, delta: -1 | 1) {
  const target = index + delta
  if (target < 0 || target >= rooms.value.length) return
  const nextOrder = rooms.value.map((r) => r.name)
  const [moved] = nextOrder.splice(index, 1)
  nextOrder.splice(target, 0, moved!)
  try {
    rooms.value = await api.reorderRooms(nextOrder)
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to reorder rooms')
  }
}

async function deleteRoom(name: string) {
  try {
    await api.deleteRoom(name)
    rooms.value = rooms.value.filter((r) => r.name !== name)
    toast.success(`Removed room '${name}'`)
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to remove room')
  }
}

async function addTask(roomName: string) {
  const task = (newTaskFor.value[roomName] ?? '').trim()
  if (!task) return
  try {
    await api.addTask(roomName, task)
    const room = rooms.value.find((r) => r.name === roomName)
    if (room) room.tasks.push(task)
    newTaskFor.value[roomName] = ''
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to add task')
  }
}

function startRenameTask(room: string, task: string) {
  editingTask.value = { room, task }
  editingTaskDraft.value = task
}

async function saveRenameTask(roomName: string, oldTask: string) {
  const next = editingTaskDraft.value.trim()
  if (!next || next === oldTask) {
    editingTask.value = null
    return
  }
  try {
    const updated = await api.renameTask(roomName, oldTask, next)
    const idx = rooms.value.findIndex((r) => r.name === roomName)
    if (idx >= 0) rooms.value[idx] = updated
    editingTask.value = null
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to rename task')
  }
}

async function moveTask(roomName: string, index: number, delta: -1 | 1) {
  const room = rooms.value.find((r) => r.name === roomName)
  if (!room) return
  const target = index + delta
  if (target < 0 || target >= room.tasks.length) return
  const nextOrder = [...room.tasks]
  const [moved] = nextOrder.splice(index, 1)
  nextOrder.splice(target, 0, moved!)
  try {
    const updated = await api.reorderTasks(roomName, nextOrder)
    const idx = rooms.value.findIndex((r) => r.name === roomName)
    if (idx >= 0) rooms.value[idx] = updated
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to reorder tasks')
  }
}

async function deleteTask(roomName: string, task: string) {
  try {
    await api.deleteTask(roomName, task)
    const room = rooms.value.find((r) => r.name === roomName)
    if (room) room.tasks = room.tasks.filter((t) => t !== task)
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to remove task')
  }
}

useLiveReload(['config.changed'], () => {
  if (editingRoom.value || editingTask.value) return
  void load(true)
})
onMounted(load)
</script>

<template>
  <div class="space-y-6">
    <PageHeader title="Rooms" description="Each room's task list becomes someone's checklist." />

    <form class="flex gap-2" @submit.prevent="addRoom">
      <Input v-model="newRoom" placeholder="New room name" class="max-w-xs" />
      <Button type="submit" :disabled="adding || !newRoom.trim()">
        <PlusIcon />
        Add room
      </Button>
    </form>

    <div v-if="loading" class="grid gap-4 sm:grid-cols-2">
      <Skeleton v-for="i in 2" :key="i" class="h-48" />
    </div>

    <ErrorState
      v-else-if="loadError"
      title="Couldn't load rooms"
      :description="loadError"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="load()">Retry</Button>
      </template>
    </ErrorState>

    <EmptyState
      v-else-if="!rooms.length"
      title="No rooms yet"
      description="Add the first room above — tasks come next."
    />

    <div v-else class="grid gap-4 sm:grid-cols-2">
      <Card
        v-for="(room, i) in rooms"
        :key="room.name"
        class="rise-in gap-4 py-5"
        :style="{ animationDelay: `${Math.min(i, 8) * 40}ms` }"
      >
        <CardHeader class="pb-0">
          <div class="flex items-center justify-between gap-2">
            <form
              v-if="editingRoom === room.name"
              class="flex flex-1 items-center gap-1"
              @submit.prevent="saveRenameRoom(room.name)"
            >
              <Input v-model="editingRoomDraft" class="h-8 text-sm" autofocus />
              <Button type="submit" size="icon-xs" variant="secondary" aria-label="Save room name">
                <CheckIcon class="size-3.5" />
              </Button>
              <Button type="button" size="icon-xs" variant="ghost" aria-label="Cancel rename" @click="editingRoom = null">
                <XIcon class="size-3.5" />
              </Button>
            </form>
            <div v-else class="flex min-w-0 flex-1 flex-wrap items-center gap-2">
              <CardTitle class="truncate text-base">{{ room.name }}</CardTitle>
              <Badge v-if="lastCleanedLabel(room.name)" variant="secondary" class="text-[11px]">
                {{ lastCleanedLabel(room.name) }}
              </Badge>
            </div>

            <div class="flex shrink-0 items-center gap-0.5">
              <button
                type="button"
                class="flex size-8 items-center justify-center rounded-md text-muted-foreground hover:text-foreground disabled:opacity-30"
                :aria-label="`Move ${room.name} up`"
                :disabled="i === 0"
                @click="moveRoom(i, -1)"
              >
                <ArrowUpIcon class="size-3.5" />
              </button>
              <button
                type="button"
                class="flex size-8 items-center justify-center rounded-md text-muted-foreground hover:text-foreground disabled:opacity-30"
                :aria-label="`Move ${room.name} down`"
                :disabled="i === rooms.length - 1"
                @click="moveRoom(i, 1)"
              >
                <ArrowDownIcon class="size-3.5" />
              </button>
              <button
                v-if="editingRoom !== room.name"
                type="button"
                class="flex size-8 items-center justify-center rounded-md text-muted-foreground hover:text-foreground"
                :aria-label="`Rename ${room.name}`"
                @click="startRenameRoom(room.name)"
              >
                <PencilIcon class="size-3.5" />
              </button>
              <ConfirmDialog
                destructive
                :title="`Delete ${room.name}?`"
                description="Its tasks go with it, and the rotation reshuffles."
                confirm-label="Delete room"
                @confirm="deleteRoom(room.name)"
              >
                <Button variant="ghost" size="xs" class="text-destructive">Remove</Button>
              </ConfirmDialog>
            </div>
          </div>
        </CardHeader>
        <CardContent class="space-y-3">
          <div v-if="room.tasks.length" class="space-y-1">
            <div
              v-for="(task, ti) in room.tasks"
              :key="task"
              class="group -mx-2 flex items-center justify-between gap-1 rounded-md px-2 py-1 text-sm transition-colors hover:bg-muted/50"
            >
              <form
                v-if="editingTask?.room === room.name && editingTask?.task === task"
                class="flex flex-1 items-center gap-1"
                @submit.prevent="saveRenameTask(room.name, task)"
              >
                <Input v-model="editingTaskDraft" class="h-8 text-sm" autofocus />
                <Button type="submit" size="icon-xs" variant="secondary" aria-label="Save task">
                  <CheckIcon class="size-3.5" />
                </Button>
                <Button type="button" size="icon-xs" variant="ghost" aria-label="Cancel" @click="editingTask = null">
                  <XIcon class="size-3.5" />
                </Button>
              </form>
              <template v-else>
                <span class="min-w-0 flex-1 truncate">{{ task }}</span>
                <div class="flex shrink-0 items-center gap-0.5">
                  <select
                    class="h-7 rounded-md border border-input bg-background px-1.5 text-xs text-muted-foreground"
                    :aria-label="`Cadence for ${task}`"
                    :value="room.task_cadences?.[task] ?? 'always'"
                    @change="(e) => setCadence(room.name, task, (e.target as HTMLSelectElement).value as TaskCadence)"
                  >
                    <option v-for="c in CADENCES" :key="c" :value="c">{{ c }}</option>
                  </select>
                  <button
                    type="button"
                    class="flex size-8 items-center justify-center rounded-md text-muted-foreground/60 hover:text-foreground disabled:opacity-30"
                    :aria-label="`Move ${task} up`"
                    :disabled="ti === 0"
                    @click="moveTask(room.name, ti, -1)"
                  >
                    <ArrowUpIcon class="size-3.5" />
                  </button>
                  <button
                    type="button"
                    class="flex size-8 items-center justify-center rounded-md text-muted-foreground/60 hover:text-foreground disabled:opacity-30"
                    :aria-label="`Move ${task} down`"
                    :disabled="ti === room.tasks.length - 1"
                    @click="moveTask(room.name, ti, 1)"
                  >
                    <ArrowDownIcon class="size-3.5" />
                  </button>
                  <button
                    type="button"
                    class="flex size-8 items-center justify-center rounded-md text-muted-foreground/60 hover:text-foreground"
                    :aria-label="`Rename ${task}`"
                    @click="startRenameTask(room.name, task)"
                  >
                    <PencilIcon class="size-3.5" />
                  </button>
                  <button
                    type="button"
                    class="flex min-h-10 min-w-10 shrink-0 items-center justify-center rounded-md text-muted-foreground/60 transition-colors hover:text-destructive"
                    :aria-label="`Remove ${task}`"
                    @click="deleteTask(room.name, task)"
                  >
                    <XIcon class="size-4" />
                  </button>
                </div>
              </template>
            </div>
          </div>
          <p v-else class="text-xs text-muted-foreground">No tasks yet.</p>

          <Separator />

          <form class="flex gap-2" @submit.prevent="addTask(room.name)">
            <Input v-model="newTaskFor[room.name]" placeholder="Add task" class="h-8 text-sm" />
            <Button
              type="submit"
              size="sm"
              variant="secondary"
              :disabled="!newTaskFor[room.name]?.trim()"
            >
              Add
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  </div>
</template>
