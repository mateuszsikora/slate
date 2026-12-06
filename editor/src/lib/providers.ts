/** The name a person sees; the panel's badges use the same ones (`provider_display_name()` in slate_ui). */
export function providerLabel(id: string): string {
  if (id === 'direct') return 'External API'
  if (id === 'ha') return 'Home Assistant'
  if (id === 'shelly') return 'Shelly'
  if (id === 'onkyo') return 'Onkyo'
  if (id === 'tuya') return 'Tuya'
  return id
}

/**
 * Whether the provider is connected from a card in Integrations
 * (`IntegrationsDialog.tsx`). The others are set up by binding a tile, so a
 * card added there belongs here too.
 */
export function connectsInIntegrations(id: string): boolean {
  return id === 'ha' || id === 'tuya'
}

export function providerReason(reason: string | undefined): string | null {
  if (reason === undefined || reason === '') return null
  if (reason === 'auth') return 'Tuya rejected the stored credentials. Reconnect with a valid Access ID and Secret.'
  if (reason === 'quota') return 'The Tuya cloud subscription or quota is unavailable. Check the project at iot.tuya.com.'
  return `Tuya reported ${reason}. Reconnect the integration if the problem continues.`
}

/**
 * How long the picker keeps asking while a catalog says it is still loading.
 * The panel builds a Tuya catalog with one cloud call per device on the
 * account, each over its own TLS handshake, so a first build for a house of
 * devices takes tens of seconds, not the few a local provider needs.
 */
export const CATALOG_LOADING_LIMIT_MS = 60_000

/**
 * The wait before asking again after `attempt` answers that said "loading",
 * `elapsedMs` into the wait, or null once the limit is spent. Quick at first,
 * so a warm cache shows at once, then a steady two seconds.
 */
export function catalogPollDelay(attempt: number, elapsedMs: number): number | null {
  const remaining = CATALOG_LOADING_LIMIT_MS - elapsedMs
  if (remaining <= 0) return null
  const wait = attempt === 0 ? 500 : attempt === 1 ? 1000 : 2000
  return Math.min(wait, remaining)
}
