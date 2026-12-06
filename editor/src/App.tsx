/*
 * The editor shell and visual dashboard editor (DESIGN.md §10).
 * Session and connection state stay here beside #32's draft, preview and
 * publication lifecycle so a reconnect cannot silently publish stale work.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import {
  ApiError,
  DeviceClient,
  type Config,
  type DeviceInfo,
  type DeviceStatus,
  type ResourceCatalog,
} from './lib/api'
import { deviceAnswersAt, mdnsOrigin, servedByDevice } from './lib/discovery'
import { DeviceSocket, type ConnectionState, type LogFrame, type StatusFrame } from './lib/socket'
import { DevicePanel } from './ui/DevicePanel'
import { IntegrationsDialog } from './ui/IntegrationsDialog'
import { LogPanel, type LogLine } from './ui/LogPanel'
import { SettingsDialog } from './ui/SettingsDialog'
import { TopBar } from './ui/TopBar'
import { UpdatePanel } from './ui/UpdatePanel'
import { Unlock } from './ui/Unlock'
import { Unreachable } from './ui/Unreachable'
import { Workspace } from './ui/Workspace'

/** §11.3 keeps an 8 KB ring on the device; this is the browser's share of it. */
const LOG_LIMIT = 400

/** `GET /status` carries what the 15 s heartbeat does not: uptime, reset reason, storage. */
const STATUS_POLL_MS = 30000

type Phase = 'starting' | 'unlock' | 'ready' | 'unreachable'

export function App() {
  const [token, setToken] = useState<string | null>(null)
  const [phase, setPhase] = useState<Phase>('starting')
  const [unlockError, setUnlockError] = useState<string | null>(null)
  const [info, setInfo] = useState<DeviceInfo | null>(null)
  const [status, setStatus] = useState<DeviceStatus | null>(null)
  const [heartbeat, setHeartbeat] = useState<StatusFrame | null>(null)
  const [draft, setDraft] = useState<Config | null>(null)
  const [persistedConfig, setPersistedConfig] = useState<Config | null>(null)
  const [activePageId, setActivePageId] = useState<string | null>(null)
  const [dirty, setDirty] = useState(false)
  const [previewState, setPreviewState] = useState<
    'idle' | 'waiting' | 'sending' | 'live' | 'error'
  >('idle')
  const [previewMessage, setPreviewMessage] = useState<string | null>(null)
  const [publishing, setPublishing] = useState(false)
  const [connection, setConnection] = useState<ConnectionState>('connecting')
  const [mode, setMode] = useState<'normal' | 'edit'>('normal')
  const [logs, setLogs] = useState<LogLine[]>([])
  const [movingTo, setMovingTo] = useState<string | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [integrationsOpen, setIntegrationsOpen] = useState(false)

  const socketRef = useRef<DeviceSocket | null>(null)
  const logSequence = useRef(0)
  const modeRef = useRef<'normal' | 'edit'>('normal')
  const dirtyRef = useRef(false)
  const previewSequence = useRef(0)

  const client = useCallback((withToken: string | null) => new DeviceClient({ token: withToken }), [])

  const acceptDeviceConfig = useCallback((fetched: Config | null) => {
    previewSequence.current += 1
    setDraft(fetched)
    setPersistedConfig(fetched)
    setDirty(false)
    dirtyRef.current = false
    setPreviewState('idle')
    setPreviewMessage(null)
    setActivePageId((current) => {
      if (fetched?.pages.some((page) => page.id === current)) {
        return current
      }
      return fetched?.home_page ?? fetched?.pages[0]?.id ?? null
    })
  }, [])

  /* --- Browser session -------------------------------------------------- */

  /*
   * `GET /info` answers before a session exists, so it is both the
   * reachability check and what the PIN view has to show.
   */
  const loadInfo = useCallback(async (): Promise<DeviceInfo | null> => {
    try {
      const fetched = await client(null).info()
      setInfo(fetched)
      return fetched
    } catch {
      setPhase('unreachable')
      return null
    }
  }, [client])

  /*
   * The API still uses a high-entropy device token internally, but it is never
   * shown, put in a URL or persisted by the browser. A new page load exchanges
   * the optional administrator PIN for an in-memory session credential.
   */
  const startSession = useCallback(
    async (pin?: string): Promise<boolean> => {
      setUnlockError(null)
      try {
        const session = await client(null).session(pin)
        setStatus(await client(session.token).status())
        setToken(session.token)
        setPhase('ready')
        return true
      } catch (error) {
        if (error instanceof ApiError && error.isUnauthorized) {
          setUnlockError('That PIN is not correct.')
          setPhase('unlock')
          return false
        }
        if (error instanceof ApiError && error.status === 429) {
          setUnlockError('Too many attempts. Wait 30 seconds and try again.')
          setPhase('unlock')
          return false
        }
        setPhase('unreachable')
        return false
      }
    },
    [client],
  )

  const lock = useCallback(() => {
    if (dirtyRef.current && !window.confirm('Discard unpublished changes and lock the editor?')) {
      return
    }
    previewSequence.current += 1
    socketRef.current?.setMode('normal')
    socketRef.current?.stop()
    socketRef.current = null
    setToken(null)
    setStatus(null)
    setHeartbeat(null)
    setDraft(null)
    setPersistedConfig(null)
    setDirty(false)
    dirtyRef.current = false
    setPreviewState('idle')
    setPreviewMessage(null)
    setMode('normal')
    modeRef.current = 'normal'
    setLogs([])
    setUnlockError(null)
    setSettingsOpen(false)
    setIntegrationsOpen(false)
    setPhase('unlock')
  }, [])

  /**
   * Reach the panel and decide which view this session starts in.
   *
   * Shared by start-up and by the "try again" button, so that a panel which
   * came back answers the same way whichever of the two asked.
   */
  const open = useCallback(async () => {
    const fetched = await loadInfo()
    if (fetched === null) {
      return
    }
    if (fetched.authentication === 'pin') {
      setPhase('unlock')
      return
    }
    await startSession()
  }, [loadInfo, startSession])

  useEffect(() => {
    void open()
    /* Deliberately once, at start-up. The retry button calls open() directly. */
  }, [])

  /* --- The live connection (§4.2) --------------------------------------- */

  useEffect(() => {
    if (phase !== 'ready' || token === null) {
      return
    }

    const socket = new DeviceSocket('', token, {
      onState: (state) => {
        setConnection(state)
        if (state === 'unauthorized') {
          setToken(null)
          setUnlockError('The session ended. Enter the administrator PIN again.')
          setPhase(info?.authentication === 'pin' ? 'unlock' : 'starting')
          if (info?.authentication !== 'pin') void open()
        }
        if (state !== 'online') {
          /* The panel returns to normal 60 s after the pings stop (§4.2), so
           * the badge must not keep claiming edit mode through an outage. */
          setMode('normal')
          modeRef.current = 'normal'
          /* setMode also updates DeviceSocket.desiredMode, preventing a later
           * reconnect from silently restoring edit mode behind the UI. */
          socketRef.current?.setMode('normal')
          if (dirtyRef.current) {
            setPreviewState('waiting')
            setPreviewMessage('Connection lost; the draft remains in this browser.')
          }
        }
      },
      onStatus: setHeartbeat,
      onLog: (log: LogFrame) => {
        setLogs((previous) => {
          const line: LogLine = { id: logSequence.current++, level: log.level, msg: log.msg }
          const next = previous.length >= LOG_LIMIT ? previous.slice(1) : previous.slice()
          next.push(line)
          return next
        })
      },
      onReloaded: () => {
        /* §4.1 publishes this after every activated replacement, including one
         * somebody else made. A local transient replacement is already the
         * draft on screen; fetching it back would race the next drag sample. */
        if (dirtyRef.current) {
          return
        }
        void client(token)
          .config()
          .then(acceptDeviceConfig)
          .catch(() => undefined)
      },
    })

    socketRef.current = socket
    socket.start()

    const leave = () => socket.setMode('normal')
    window.addEventListener('pagehide', leave)

    return () => {
      window.removeEventListener('pagehide', leave)
      leave()
      socket.stop()
      socketRef.current = null
    }
  }, [phase, token, client, acceptDeviceConfig, info, open])

  /* --- What the heartbeat does not carry -------------------------------- */

  useEffect(() => {
    if (phase !== 'ready' || token === null) {
      return
    }

    let cancelled = false
    const poll = () => {
      client(token)
        .status()
        .then((fetched) => {
          if (!cancelled) {
            setStatus(fetched)
          }
        })
        .catch(() => undefined)
    }

    const timer = window.setInterval(poll, STATUS_POLL_MS)
    poll()
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [phase, token, client])

  useEffect(() => {
    if (phase !== 'ready' || token === null) {
      return
    }
    client(token)
      .config()
      .then(acceptDeviceConfig)
      .catch(() => undefined)
  }, [phase, token, client, acceptDeviceConfig])

  /* --- Fallback to the mDNS name ---------------------------------------- */

  /*
   * The address in the bookmark stopped answering. The panel advertises
   * `slate-<mac6>.local` for exactly this, so the editor asks that name whether
   * the same panel is there and moves the page. The new origin starts its own
   * session, asking for the PIN again when one is configured.
   *
   * `fallbackName` is the one statement of when that is possible; the
   * "not answering" page reads it too, so it says the page is trying only
   * while it is.
   */
  const fallbackName =
    info?.name !== undefined &&
    !dirty &&
    servedByDevice() &&
    window.location.origin !== mdnsOrigin(info.name)
      ? info.name
      : null

  useEffect(() => {
    if (fallbackName === null || movingTo !== null) {
      return
    }
    const offline = phase === 'unreachable' || (phase === 'ready' && connection === 'offline')
    if (!offline) {
      return
    }

    const origin = mdnsOrigin(fallbackName)
    let cancelled = false
    let timer = 0
    const probe = () => {
      void deviceAnswersAt(origin, fallbackName).then((answered) => {
        if (cancelled) return
        if (answered) {
          setMovingTo(origin)
          window.location.assign(origin)
        } else {
          /* Keep asking for as long as the page is offline, so the page that
           * says it is trying is still trying. */
          timer = window.setTimeout(probe, 10000)
        }
      })
    }
    /* Not immediately: §9.4's first reconnect attempt is a second away, and
     * a page that jumps origin during a two-second router hiccup is worse
     * than one that waits for the hiccup to end. */
    timer = window.setTimeout(probe, 5000)

    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [phase, connection, fallbackName, movingTo])

  /* --- Edit mode (§6.5) -------------------------------------------------- */

  const toggleMode = useCallback(() => {
    const next = mode === 'edit' ? 'normal' : 'edit'
    if (next === 'normal') {
      previewSequence.current += 1
    }
    socketRef.current?.setMode(next)
    modeRef.current = next
    setMode(next)
    if (dirtyRef.current) {
      setPreviewState('waiting')
      setPreviewMessage(next === 'edit' ? 'Waiting to update the panel.' : 'Preview is paused.')
    }
  }, [mode])

  const identifyPanel = useCallback(async () => {
    if (token === null) {
      throw new Error('no session')
    }
    await client(token).identify()
  }, [client, token])

  /* §11.4. The panel owns the decision to install; these read what it offers and
   * carry one accept. The fourth is the schedule itself (#155) — the one thing
   * here the editor sets rather than reports, because on a browser-flashed panel
   * this page is the only place it can be set from. */
  const fetchUpdate = useCallback(() => {
    if (token === null) {
      return Promise.reject(new Error('no session'))
    }
    return client(token).update()
  }, [client, token])

  const checkForUpdate = useCallback(async () => {
    if (token === null) {
      throw new Error('no session')
    }
    await client(token).checkForUpdate()
  }, [client, token])

  const installUpdate = useCallback(
    async (version: string) => {
      if (token === null) {
        throw new Error('no session')
      }
      await client(token).installUpdate(version)
    },
    [client, token],
  )

  const setUpdateSchedule = useCallback(
    async (scheduled: boolean) => {
      if (token === null) {
        throw new Error('no session')
      }
      await client(token).setUpdateSchedule(scheduled)
    },
    [client, token],
  )

  const factoryReset = useCallback(async () => {
    if (token === null) {
      throw new Error('no session')
    }
    await client(token).factoryReset()

    previewSequence.current += 1
    socketRef.current?.stop()
    socketRef.current = null
    setToken(null)
    setInfo(null)
    setStatus(null)
    setHeartbeat(null)
    setDraft(null)
    setPersistedConfig(null)
    setDirty(false)
    dirtyRef.current = false
    setMode('normal')
    modeRef.current = 'normal'
    setLogs([])
    setUnlockError(null)
    setSettingsOpen(false)
    setIntegrationsOpen(false)
    setPhase('unreachable')
  }, [client, token])

  const changeDraft = useCallback((next: Config) => {
    setDraft(next)
    setDirty(true)
    dirtyRef.current = true
    setPreviewState(modeRef.current === 'edit' ? 'sending' : 'waiting')
    setPreviewMessage(
      modeRef.current === 'edit' ? null : 'Preview is paused. Enter preview mode to update the panel.',
    )
  }, [])

  useEffect(() => {
    if (!dirty || draft === null) {
      return
    }
    if (mode !== 'edit' || connection !== 'online' || token === null) {
      previewSequence.current += 1
      setPreviewState('waiting')
      setPreviewMessage(
        mode !== 'edit'
          ? 'Preview is paused. Enter preview mode to update the panel.'
          : 'The panel is offline; the draft remains in this browser.',
      )
      return
    }

    const sequence = ++previewSequence.current
    setPreviewState('sending')
    const timer = window.setTimeout(() => {
      const document = JSON.stringify(draft)
      void client(token)
        .previewConfig(document)
        .then(() => {
          if (previewSequence.current === sequence) {
            setPreviewState('live')
            setPreviewMessage(null)
          }
        })
        .catch((error: unknown) => {
          if (previewSequence.current === sequence) {
            setPreviewState('error')
            setPreviewMessage(previewError(error))
          }
        })
    }, 300)
    return () => window.clearTimeout(timer)
  }, [client, connection, dirty, draft, mode, token])

  useEffect(() => {
    if (!dirty) {
      return
    }
    const protectDraft = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', protectDraft)
    return () => window.removeEventListener('beforeunload', protectDraft)
  }, [dirty])

  /* --- Configuration files (§10) --------------------------------------- */

  const validateImportedConfig = useCallback(
    async (document: string) => {
      if (token === null) {
        throw new ApiError(401, 'unauthorized')
      }
      await client(token).validateConfig(document)
    },
    [client, token],
  )

  const publishImportedConfig = useCallback(
    async (document: string, imported: Config) => {
      if (token === null) {
        throw new ApiError(401, 'unauthorized')
      }
      await client(token).publishConfig(document)
      acceptDeviceConfig(imported)
    },
    [acceptDeviceConfig, client, token],
  )

  const publishDraft = useCallback(async () => {
    if (token === null || draft === null || publishing) {
      return
    }
    setPublishing(true)
    setPreviewMessage(null)
    try {
      await client(token).publishConfig(JSON.stringify(draft))
      acceptDeviceConfig(draft)
    } catch (error) {
      setPreviewState('error')
      setPreviewMessage(previewError(error))
    } finally {
      setPublishing(false)
    }
  }, [acceptDeviceConfig, client, draft, publishing, token])

  const discardDraft = useCallback(() => {
    if (!dirtyRef.current || !window.confirm('Discard all unpublished changes?')) {
      return
    }
    previewSequence.current += 1
    socketRef.current?.setMode('normal')
    modeRef.current = 'normal'
    setMode('normal')
    acceptDeviceConfig(persistedConfig)
  }, [acceptDeviceConfig, persistedConfig])

  const loadResources = useCallback(
    async (provider: string): Promise<ResourceCatalog> => {
      if (token === null) {
        throw new ApiError(401, 'unauthorized')
      }
      return client(token).resources(provider)
    },
    [client, token],
  )

  const createDashboard = useCallback(() => {
    const firstTheme = info?.themes[0] ?? 'midnight'
    const next: Config = {
      schema: 1,
      theme: firstTheme,
      home_page: 'home',
      pages: [{ id: 'home', title: 'Home', tiles: [] }],
    }
    setActivePageId('home')
    changeDraft(next)
  }, [changeDraft, info])

  const addPage = useCallback(() => {
    if (draft === null) {
      createDashboard()
      return
    }
    const used = new Set(draft.pages.map((page) => page.id))
    let suffix = draft.pages.length + 1
    while (used.has(`page-${suffix}`)) suffix += 1
    const id = `page-${suffix}`
    changeDraft({
      ...draft,
      home_page: draft.home_page ?? draft.pages[0]?.id ?? id,
      pages: [...draft.pages, { id, title: `Page ${suffix}`, tiles: [] }],
    })
    setActivePageId(id)
  }, [changeDraft, createDashboard, draft])

  useEffect(() => {
    if (draft === null || draft.pages.length === 0) {
      setActivePageId(null)
      return
    }
    if (!draft.pages.some((page) => page.id === activePageId)) {
      setActivePageId(draft.home_page ?? draft.pages[0]?.id ?? null)
    }
  }, [activePageId, draft])

  const retry = useCallback(() => {
    setPhase('starting')
    void open()
  }, [open])

  const providers =
    heartbeat !== null
      ? Object.entries(heartbeat.providers).map(([id, providerStatus]) => ({
          id,
          status: providerStatus,
          reason: heartbeat.provider_reasons?.[id],
        }))
      : (status?.providers.map((providerStatus) => ({
          id: providerStatus.id,
          status: providerStatus.status,
          reason: providerStatus.reason,
        })) ?? [])
  const integrationClient = useMemo(
    () => (token === null ? null : client(token)),
    [client, token],
  )

  const integrationChanged = useCallback(() => {
    if (token === null) return
    /* The heartbeat may still contain the provider state from before the
     * integration changed. Fall back to a fresh status response immediately. */
    setHeartbeat(null)
    void client(token)
      .status()
      .then(setStatus)
      .catch(() => undefined)
  }, [client, token])

  /* --- Views ------------------------------------------------------------- */

  if (movingTo !== null) {
    return <Unreachable movingTo={movingTo} searching={null} onRetry={retry} />
  }

  if (phase === 'starting') {
    return (
      <div className="boot">
        <span className="boot__mark">Slate</span>
        <span className="boot__note">Reaching the panel…</span>
      </div>
    )
  }

  if (phase === 'unreachable') {
    const searching = fallbackName === null ? null : mdnsOrigin(fallbackName)
    return <Unreachable movingTo={null} searching={searching} onRetry={retry} />
  }

  if (phase === 'unlock') {
    return <Unlock info={info} error={unlockError} onSubmit={startSession} />
  }

  return (
    <div className="shell">
      <TopBar
        info={info}
        config={draft}
        providers={providers}
        connection={connection}
        mode={mode}
        activePageId={activePageId}
        dirty={dirty}
        publishing={publishing}
        onSelectPage={setActivePageId}
        onAddPage={addPage}
        onThemeChange={(theme) => {
          if (draft !== null) changeDraft({ ...draft, theme })
        }}
        onPublish={() => void publishDraft()}
        onDiscard={discardDraft}
        onToggleMode={toggleMode}
        onOpenSettings={() => setSettingsOpen(true)}
        onOpenIntegrations={() => setIntegrationsOpen(true)}
        onLock={info?.authentication === 'pin' ? lock : undefined}
      />
      <div className="shell__body">
        <Workspace
          config={draft}
          activePageId={activePageId}
          providers={providers}
          previewState={previewState}
          previewMessage={previewMessage}
          dirty={dirty}
          deviceName={info?.name ?? 'slate'}
          onCreate={createDashboard}
          onChange={changeDraft}
          onLoadResources={loadResources}
          onValidateConfig={validateImportedConfig}
          onPublishConfig={publishImportedConfig}
        />
        <aside className="sidebar">
          <DevicePanel
            info={info}
            status={status}
            heartbeat={heartbeat}
            onIdentify={identifyPanel}
            onFactoryReset={factoryReset}
          />
          <UpdatePanel
            onFetch={fetchUpdate}
            onCheck={checkForUpdate}
            onInstall={installUpdate}
            onSchedule={setUpdateSchedule}
          />
          <LogPanel lines={logs} connection={connection} />
        </aside>
      </div>
      {settingsOpen && draft !== null ? (
        <SettingsDialog
          config={draft}
          onChange={changeDraft}
          onClose={() => setSettingsOpen(false)}
        />
      ) : null}
      {integrationsOpen && integrationClient !== null ? (
        <IntegrationsDialog
          client={integrationClient}
          providers={providers}
          onChanged={integrationChanged}
          onClose={() => setIntegrationsOpen(false)}
        />
      ) : null}
    </div>
  )
}

function previewError(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return 'The panel could not apply the preview.'
  }
  if (error.code === 'unreachable') {
    return 'The panel did not answer; the draft remains in this browser.'
  }
  if (error.code === 'edit_mode_required') {
    return 'Enter preview mode before sending live changes.'
  }
  if (error.code === 'invalid_config' && typeof error.body === 'object' && error.body !== null) {
    const body = error.body as {
      config_errors?: { code?: string }[]
      tile_errors?: Record<string, { code?: string }[]>
    }
    const first = body.config_errors?.[0]?.code
    if (first !== undefined) return `The draft is not valid yet (${first}).`
    const tileEntry = Object.entries(body.tile_errors ?? {})[0]
    if (tileEntry !== undefined) {
      const [tileId, errors] = tileEntry
      const code = errors[0]?.code
      return code === undefined
        ? `Tile ${tileId} is not valid yet.`
        : `Tile ${tileId} is not valid yet (${code}).`
    }
  }
  return `The panel rejected the preview (${error.code}).`
}
