<script setup lang="ts">
import { Button } from '@fisherrjd/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@fisherrjd/ui/card'
import { UserAvatar } from '@fisherrjd/ui/dashboard'
import { Input } from '@fisherrjd/ui/input'
import { PageHeader } from '@fisherrjd/ui/layout'
import { Skeleton } from '@fisherrjd/ui/skeleton'
import { ConfirmDialog, EmptyState, ErrorState } from '@fisherrjd/ui/states'
import { ExternalLinkIcon, PlusIcon, SendIcon } from '@lucide/vue'
import { onMounted, ref } from 'vue'
import { toast } from 'vue-sonner'
import { api, ApiError } from '@/lib/api'
import { useLiveReload } from '@/lib/events'
import type { Member } from '@/types'

const members = ref<Member[]>([])
const ntfyBase = ref('')
const loading = ref(true)
const loadError = ref<string | null>(null)
const newName = ref('')
const adding = ref(false)
const testing = ref<Record<string, boolean>>({})

async function load() {
  loading.value = true
  loadError.value = null
  try {
    const data = await api.members()
    members.value = data.members
    ntfyBase.value = data.ntfy_base_url
  } catch (e) {
    loadError.value = e instanceof Error ? e.message : 'Failed to load members'
    toast.error('Failed to load members')
  } finally {
    loading.value = false
  }
}

async function addMember() {
  const name = newName.value.trim()
  if (!name) return
  adding.value = true
  try {
    const member = await api.addMember(name)
    members.value.push(member)
    newName.value = ''
    toast.success(`Added '${name}'`)
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to add member')
  } finally {
    adding.value = false
  }
}

async function deleteMember(name: string) {
  try {
    await api.deleteMember(name)
    members.value = members.value.filter((m) => m.name !== name)
    toast.success(`Removed '${name}'`)
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to remove member')
  }
}

async function testNotify(name: string) {
  if (testing.value[name]) return
  testing.value[name] = true
  try {
    const res = await api.testNotifyMember(name)
    if (res.disabled) toast.warning('Notifications are disabled (CHORE_NOTIFY=off)')
    else if (res.sent) toast.success(`Test notification sent to ${name}`)
    else toast.error(`Failed to notify ${name}`)
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to send test notification')
  } finally {
    delete testing.value[name]
  }
}

useLiveReload(['config.changed'], () => load())
onMounted(load)
</script>

<template>
  <div class="space-y-6">
    <PageHeader
      title="Members"
      :description="ntfyBase ? `Notifications go out via ${ntfyBase}` : 'Who shares the chores.'"
    />

    <form class="flex gap-2" @submit.prevent="addMember">
      <Input v-model="newName" placeholder="Name" class="max-w-xs" />
      <Button type="submit" :disabled="adding || !newName.trim()">
        <PlusIcon />
        Add member
      </Button>
    </form>

    <div v-if="loading" class="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      <Skeleton v-for="i in 3" :key="i" class="h-32" />
    </div>

    <ErrorState
      v-else-if="loadError"
      title="Couldn't load members"
      :description="loadError"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="load">Retry</Button>
      </template>
    </ErrorState>

    <EmptyState
      v-else-if="!members.length"
      title="No members yet"
      description="Add whoever shares the chores — each gets a notification topic."
    />

    <div v-else class="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      <Card
        v-for="(member, i) in members"
        :key="member.name"
        class="rise-in gap-3 py-5"
        :style="{ animationDelay: `${Math.min(i, 8) * 40}ms` }"
      >
        <CardHeader class="pb-0">
          <div class="flex items-center gap-3">
            <UserAvatar :name="member.name" size="lg" />
            <CardTitle class="min-w-0 flex-1 truncate text-base">{{ member.name }}</CardTitle>
            <ConfirmDialog
              destructive
              :title="`Remove ${member.name}?`"
              description="They drop out of the rotation immediately."
              confirm-label="Remove"
              @confirm="deleteMember(member.name)"
            >
              <Button variant="ghost" size="xs" class="text-destructive">Remove</Button>
            </ConfirmDialog>
          </div>
        </CardHeader>
        <CardContent class="flex items-center justify-between gap-2">
          <a
            :href="member.ntfy_url"
            target="_blank"
            rel="noopener"
            class="inline-flex items-center gap-1 font-mono text-xs text-muted-foreground transition-colors hover:text-primary"
          >
            {{ member.topic }}
            <ExternalLinkIcon class="size-3" />
          </a>
          <Button
            type="button"
            variant="outline"
            size="xs"
            :disabled="testing[member.name]"
            @click="testNotify(member.name)"
          >
            <SendIcon class="size-3" />
            {{ testing[member.name] ? 'Sending…' : 'Test' }}
          </Button>
        </CardContent>
      </Card>
    </div>
  </div>
</template>
