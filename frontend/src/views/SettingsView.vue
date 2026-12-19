<script setup lang="ts">
import { Button } from '@fisherrjd/ui/button'
import { Input } from '@fisherrjd/ui/input'
import { PageHeader } from '@fisherrjd/ui/layout'
import { Skeleton } from '@fisherrjd/ui/skeleton'
import { ErrorState } from '@fisherrjd/ui/states'
import { SendIcon } from '@lucide/vue'
import { onMounted, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import FormField from '@/components/forms/FormField.vue'
import SettingsSection from '@/components/forms/SettingsSection.vue'
import TagInput from '@/components/forms/TagInput.vue'
import { api, ApiError } from '@/lib/api'
import { useLiveReload } from '@/lib/events'
import type { Member } from '@/types'

const times = ref<string[]>([])
const timezone = ref('')
const ntfyBaseUrl = ref('')
const dashboardUrl = ref('')
const startDate = ref('')
const members = ref<Member[]>([])
const loading = ref(true)
const saving = ref(false)
const testing = ref<Record<string, boolean>>({})
const loadError = ref<string | null>(null)

// the API mutates one time per call, TagInput edits the whole array —
// diff against the server's copy and serialize saves to prevent watcher races.
let server: string[] = []
let seeding = false
let saveChain: Promise<void> = Promise.resolve()

async function load() {
  loading.value = true
  loadError.value = null
  try {
    const [data, membersData] = await Promise.all([api.settings(), api.members()])
    seeding = true
    server = data.notify_times
    times.value = [...server]
    timezone.value = data.timezone
    ntfyBaseUrl.value = data.ntfy_base_url
    dashboardUrl.value = data.dashboard_url
    startDate.value = data.start_date
    members.value = membersData.members
  } catch (e) {
    loadError.value = e instanceof Error ? e.message : 'Failed to load settings'
    toast.error('Failed to load settings')
  } finally {
    seeding = false
    loading.value = false
  }
}

async function saveGeneral() {
  if (saving.value) return
  saving.value = true
  try {
    const updated = await api.updateSettings({
      timezone: timezone.value,
      ntfy_base_url: ntfyBaseUrl.value,
      dashboard_url: dashboardUrl.value,
      start_date: startDate.value,
    })
    timezone.value = updated.timezone
    ntfyBaseUrl.value = updated.ntfy_base_url
    dashboardUrl.value = updated.dashboard_url
    startDate.value = updated.start_date
    toast.success('Settings saved')
  } catch (e) {
    toast.error(e instanceof ApiError ? e.message : 'Failed to save settings')
  } finally {
    saving.value = false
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

watch(times, (next) => {
  if (seeding) return
  const snapshot = [...next]
  saveChain = saveChain.then(async () => {
    const added = snapshot.filter((t) => !server.includes(t))
    const removed = server.filter((t) => !snapshot.includes(t))
    if (!added.length && !removed.length) return
    try {
      let latest = server
      for (const t of added) latest = (await api.addNotifyTime(t)).notify_times
      for (const t of removed) latest = (await api.deleteNotifyTime(t)).notify_times
      server = latest
      if (JSON.stringify(latest) !== JSON.stringify(times.value)) {
        seeding = true
        times.value = [...latest]
        seeding = false
      }
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : 'Failed to update times')
      seeding = true
      times.value = [...server]
      seeding = false
    }
  })
})

useLiveReload(['config.changed'], () => {
  if (!saving.value) void load()
})
onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-2xl space-y-6">
    <PageHeader title="Settings" description="Notification schedule, timezone, and endpoints." />

    <div v-if="loading" class="space-y-4">
      <Skeleton class="h-32 w-full" />
      <Skeleton class="h-48 w-full" />
    </div>

    <ErrorState
      v-else-if="loadError"
      title="Couldn't load settings"
      :description="loadError"
    >
      <template #action>
        <Button variant="outline" size="sm" @click="load">Retry</Button>
      </template>
    </ErrorState>

    <template v-else>
      <SettingsSection
        title="Notification times"
        :description="`Daily notifications fire at these times${timezone ? ` in ${timezone}` : ''}.`"
      >
        <FormField
          v-slot="{ id }"
          label="Times"
          hint="Changes save immediately — completed checklists are skipped on scheduled reminders."
        >
          <TagInput :id="id" v-model="times" type="time" mono />
        </FormField>
      </SettingsSection>

      <SettingsSection
        title="Household &amp; notifications"
        description="Configure timezone, rotation start date, and ntfy URLs."
      >
        <form class="space-y-4" @submit.prevent="saveGeneral">
          <FormField v-slot="{ id }" label="Timezone" hint="IANA timezone (e.g. America/Denver).">
            <Input :id="id" v-model="timezone" class="font-mono" placeholder="America/Denver" />
          </FormField>
          <FormField v-slot="{ id }" label="ntfy base URL" hint="Base server URL for member topics.">
            <Input :id="id" v-model="ntfyBaseUrl" class="font-mono" placeholder="https://ntfy.sh" />
          </FormField>
          <FormField
            v-slot="{ id }"
            label="Dashboard URL"
            hint="Used for notification deep-links and Mark All Done actions."
          >
            <Input :id="id" v-model="dashboardUrl" class="font-mono" placeholder="https://chores.example.com" />
          </FormField>
          <FormField v-slot="{ id }" label="Rotation start date" hint="Day 0 of the rotation cycle.">
            <Input :id="id" v-model="startDate" type="date" class="max-w-xs font-mono" />
          </FormField>
          <Button type="submit" :disabled="saving">
            {{ saving ? 'Saving…' : 'Save settings' }}
          </Button>
        </form>
      </SettingsSection>

      <SettingsSection
        v-if="members.length"
        title="Test notifications"
        description="Send a one-off test push to any member."
      >
        <div class="flex flex-wrap gap-2">
          <Button
            v-for="m in members"
            :key="m.name"
            type="button"
            variant="outline"
            size="sm"
            :disabled="testing[m.name]"
            @click="testNotify(m.name)"
          >
            <SendIcon class="size-3.5" />
            {{ testing[m.name] ? `Sending to ${m.name}…` : `Test ${m.name}` }}
          </Button>
        </div>
      </SettingsSection>
    </template>
  </div>
</template>
