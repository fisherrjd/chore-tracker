<script setup lang="ts">
import { Button } from '@fisherrjd/ui/button'
import { ErrorState } from '@fisherrjd/ui/states'
import { RouterLink } from 'vue-router'
</script>

<template>
  <div class="mx-auto max-w-md py-8">
    <ErrorState
      title="Page not found"
      description="That route doesn't exist in this app."
    >
      <template #action>
        <Button variant="outline" size="sm" as-child>
          <RouterLink to="/">Back to Today</RouterLink>
        </Button>
      </template>
    </ErrorState>
  </div>
</template>
