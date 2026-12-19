<script setup lang="ts">
import { Button } from '@fisherrjd/ui/button'
import { Card } from '@fisherrjd/ui/card'
import { PageHeader } from '@fisherrjd/ui/layout'
import { Skeleton } from '@fisherrjd/ui/skeleton'
import { ErrorState } from '@fisherrjd/ui/states'
import { ArrowLeftIcon } from '@lucide/vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { toast } from 'vue-sonner'
import Checklist from '@/components/project/Checklist.vue'
import SaveIndicator from '@/components/project/SaveIndicator.vue'
import { api, ApiError } from '@/lib/api'
import { useLiveReload } from '@/lib/events'
import type { ChecklistData, ChecklistRoom } from '@/types'

const route = useRoute()
const member = computed(() => String(route.params.member ?? ''))

const data = ref<ChecklistData | null>(null)
const members = ref<string[]>([])
const done = ref<Record<string, string[]>>({})
const notFound = ref(false)
const loadError = ref<string | null>(null)
const loading = ref(true)
const saveState = ref<'saved' | 'saving' | 'error'>('saved')

function doneByRoom(rooms: ChecklistRoom[]) {
  return Object.fromEntries(rooms.map((r) => [r.name, r.done]))
}

// suppress the save watcher while load() seeds `done`
let seeding = false
let saveTimer: ReturnType<typeof setTimeout> | null = null
let pendingPayload: { member: string; rooms: Record<string, string[]> } | null = null

async function loadMembers() {
  try {
    const res = await api.members()
    members.value = res.members.map((m) => m.name)
  } catch {
    // non-critical switcher pills
  }
}

async function load(targetMember = member.value, silent = false) {
  if (!silent) {
    loading.value = true
    notFound.value = false
    loadError.value = null
    data.value = null
  }
  try {
    const result = await api.checklist(targetMember)
    if (member.value !== targetMember) return
    data.value = result
    seeding = true
    done.value = doneByRoom(result.rooms)
    await nextTick()
    seeding = false
  } catch (e) {
    if (member.value !== targetMember) return
    if (e instanceof ApiError && e.status === 404) notFound.value = true
    else if (!silent) {
      loadError.value = e instanceof Error ? e.message : 'Failed to load checklist'
      toast.error('Failed to load checklist')
    }
  } finally {
    if (!silent && member.value === targetMember) loading.value = false
  }
}

async function performSave(targetMember: string, roomsPayload: Record<string, string[]>) {
  try {
    const res = await api.updateChecklistRooms(targetMember, roomsPayload)
    if (member.value !== targetMember) return
    saveState.value = 'saved'
    const shown = (data.value?.rooms ?? []).map((r) => r.name).join('\n')
    if (data.value && res.rooms.map((r) => r.name).join('\n') !== shown) {
      // mode was switched elsewhere: show what today's rooms really are
      seeding = true
      data.value = {
        ...data.value,
        full_clean: res.full_clean,
        rooms: res.rooms,
        room_name: res.rooms[0]?.name ?? null,
        tasks: res.rooms[0]?.tasks ?? [],
      }
      done.value = doneByRoom(res.rooms)
      await nextTick()
      seeding = false
      toast("Today's rooms changed")
    }
  } catch {
    if (member.value === targetMember) saveState.value = 'error'
  }
}

function flushSave(useKeepalive = false) {
  if (saveTimer !== null) {
    clearTimeout(saveTimer)
    saveTimer = null
  }
  const payload = pendingPayload
  if (!payload) return
  pendingPayload = null
  if (useKeepalive) {
    void fetch(`/api/checklist/${encodeURIComponent(payload.member)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rooms: payload.rooms }),
      keepalive: true,
    })
    return
  }
  void performSave(payload.member, payload.rooms)
}

function scheduleSave() {
  const snapshot: Record<string, string[]> = Object.fromEntries(
    Object.entries(done.value).map(([room, tasks]) => [room, [...tasks]]),
  )
  pendingPayload = { member: member.value, rooms: snapshot }
  if (saveTimer !== null) clearTimeout(saveTimer)
  saveTimer = setTimeout(() => {
    saveTimer = null
    const payload = pendingPayload
    pendingPayload = null
    if (payload) void performSave(payload.member, payload.rooms)
  }, 400)
}

watch(
  done,
  () => {
    if (seeding || !data.value) return
    saveState.value = 'saving'
    scheduleSave()
  },
  { deep: true },
)

watch(member, (next, prev) => {
  if (next === prev) return
  flushSave()
  saveState.value = 'saved'
  void load(next)
})

function onPageHide() {
  flushSave(true)
}

const items = (tasks: string[]) => tasks.map((t) => ({ id: t, label: t }))

const totals = computed(() => {
  const rooms = data.value?.rooms ?? []
  return {
    done: rooms.reduce((n, r) => n + r.tasks.filter((t) => done.value[r.name]?.includes(t)).length, 0),
    total: rooms.reduce((n, r) => n + r.tasks.length, 0),
  }
})

function pluralizeRooms(count: number) {
  return `${count} room${count === 1 ? '' : 's'}`
}

useLiveReload(['checklist.changed', 'config.changed'], () => {
  if (saveState.value === 'saving' || pendingPayload) return
  void load(member.value, true)
  void loadMembers()
})

onMounted(() => {
  window.addEventListener('pagehide', onPageHide)
  void loadMembers()
  void load()
})

onBeforeUnmount(() => {
  window.removeEventListener('pagehide', onPageHide)
  flushSave(true)
})
</script>

<template>
  <div class="mx-auto max-w-md space-y-6">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <RouterLink
        to="/"
        class="inline-flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeftIcon class="size-4" />
        Today
      </RouterLink>
      <div v-if="members.length > 1" class="flex flex-wrap gap-1.5" role="navigation" aria-label="Switch member">
        <RouterLink
          v-for="name in members"
          :key="name"
          :to="`/checklist/${encodeURIComponent(name)}`"
          class="rounded-full border px-3 py-1 text-xs font-medium transition-colors"
          :class="
            name === member
              ? 'border-primary bg-primary text-primary-foreground'
              : 'border-border bg-background text-muted-foreground hover:text-foreground'
          "
        >
          {{ name }}
        </RouterLink>
      </div>
    </div>

    <ErrorState
      v-if="notFound"
      title="Member not found"
      :description="`Nobody here is called ${member}.`"
    >
      <template #action>
        <Button variant="outline" size="sm" as-child>
          <RouterLink to="/">Back to Today</RouterLink>
        </Button>
      </template>
    </ErrorState>

    <ErrorState
      v-else-if="loadError"
      title="Couldn't load checklist"
      :description="loadError"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="load()">Retry</Button>
      </template>
    </ErrorState>

    <div v-else-if="loading || !data" class="space-y-4">
      <Skeleton class="h-9 w-56" />
      <Skeleton class="h-48 w-full" />
    </div>

    <template v-else>
      <PageHeader
        :title="`${member}'s checklist`"
        :description="
          data.full_clean
            ? `Full house clean · ${pluralizeRooms(data.rooms.length)}`
            : `Today's room: ${data.room_name ?? 'none assigned'}`
        "
      >
        <template #actions>
          <SaveIndicator :state="saveState" />
        </template>
      </PageHeader>

      <template v-if="data.full_clean">
        <p class="text-sm text-muted-foreground tabular-nums">
          {{ totals.done }}/{{ totals.total }} done across all rooms
        </p>
        <Card v-for="room in data.rooms" :key="room.name" class="space-y-3 p-5">
          <h2 class="font-semibold">{{ room.name }}</h2>
          <Checklist
            v-if="room.tasks.length"
            v-model:done="done[room.name]"
            :items="items(room.tasks)"
          />
          <p v-else class="text-sm text-muted-foreground">No tasks for this room.</p>
        </Card>
      </template>

      <Card v-else class="p-5">
        <Checklist
          v-if="data.rooms.length && data.rooms[0].tasks.length"
          v-model:done="done[data.rooms[0].name]"
          :items="items(data.rooms[0].tasks)"
        />
        <p v-else class="text-sm text-muted-foreground">No tasks for this room.</p>
      </Card>
    </template>
  </div>
</template>
