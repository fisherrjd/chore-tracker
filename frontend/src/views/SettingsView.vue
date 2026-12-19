<script setup lang="ts">
import { Button } from '@fisherrjd/ui/button'
import { PageHeader } from '@fisherrjd/ui/layout'
import { Skeleton } from '@fisherrjd/ui/skeleton'
import { ErrorState } from '@fisherrjd/ui/states'
import { onMounted, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import FormField from '@/components/forms/FormField.vue'
import SettingsSection from '@/components/forms/SettingsSection.vue'
import TagInput from '@/components/forms/TagInput.vue'
import { api, ApiError } from '@/lib/api'

const times = ref<string[]>([])
const timezone = ref('')
const loading = ref(true)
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
    const data = await api.settings()
    seeding = true
    server = data.notify_times
    times.value = [...server]
    timezone.value = data.timezone
  } catch (e) {
    loadError.value = e instanceof Error ? e.message : 'Failed to load settings'
    toast.error('Failed to load settings')
  } finally {
    seeding = false
    loading.value = false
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

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-2xl space-y-6">
    <PageHeader title="Settings" description="Notification schedule and timezone." />

    <div v-if="loading" class="space-y-4">
      <Skeleton class="h-32 w-full" />
      <Skeleton class="h-24 w-full" />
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
          hint="Changes save immediately — no button to forget."
        >
          <TagInput :id="id" v-model="times" type="time" mono />
        </FormField>
      </SettingsSection>

      <SettingsSection title="Timezone" description="&quot;Today&quot; is decided in this timezone.">
        <p class="font-mono text-sm">{{ timezone || '—' }}</p>
        <p class="text-xs text-muted-foreground">
          Edit <code class="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">config.yaml</code> to
          change it.
        </p>
      </SettingsSection>
    </template>
  </div>
</template>
