import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import './App.css'
import { DatePickerField } from './components/DatePickerField'
import {
  api,
  type MyPhotosResponse,
  type NudgeItem,
  type ProfilePhotoItem,
  type TripDetailResponse,
  type TripPhoto,
  type TripSummary,
} from './lib/api'
import { isFirebaseConfigured } from './lib/firebase'
import {
  clusterPhotosByTrip,
  isSupportedImageFile,
  preparePhotoForUpload,
  type TripCluster,
} from './lib/photoProcessor'

type Screen = 'home' | 'find' | 'create' | 'join' | 'album' | 'profile'
type CaptionLang = 'en' | 'roman_ur' | 'ur_script'

function thumbSrc(b64?: string | null): string | undefined {
  if (!b64) return undefined
  return b64.startsWith('data:') ? b64 : `data:image/jpeg;base64,${b64}`
}

function formatDateRange(start?: string | null, end?: string | null): string {
  if (!start && !end) return 'Dates flexible'
  if (start && end && start !== end) return `${start} → ${end}`
  return start || end || ''
}

function initialUrlParams() {
  const params = new URLSearchParams(window.location.search)
  return {
    code: params.get('code')?.toUpperCase() || '',
    trip: params.get('trip') || '',
  }
}

function App() {
  const initParams = useMemo(() => initialUrlParams(), [])
  const [screen, setScreen] = useState<Screen>(() => {
    if (initParams.code) return 'join'
    if (initParams.trip) return 'album'
    return 'home'
  })
  const [displayName, setDisplayName] = useState(
    () => localStorage.getItem('yaadein_name') || '',
  )

  // Home / trip list
  const [trips, setTrips] = useState<TripSummary[]>([])
  const [loadingTrips, setLoadingTrips] = useState(false)
  const [globalError, setGlobalError] = useState('')

  // Create / Join forms
  const [tripName, setTripName] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [joinTripId, setJoinTripId] = useState(() => (initParams.code ? initParams.trip : ''))
  const [tripCode, setTripCode] = useState(() => initParams.code)
  const [submitting, setSubmitting] = useState(false)

  // Find my trip clusters
  const [clusters, setClusters] = useState<TripCluster[]>([])
  const [scanningClusters, setScanningClusters] = useState(false)
  const [clusterNames, setClusterNames] = useState<Record<string, string>>({})

  // Active album workspace
  const [activeTripId, setActiveTripId] = useState<string | null>(() =>
    !initParams.code && initParams.trip ? initParams.trip : null,
  )
  const [detail, setDetail] = useState<TripDetailResponse | null>(null)
  const [captionLang, setCaptionLang] = useState<CaptionLang>('en')
  const [showQr, setShowQr] = useState(true)
  const [copiedInvite, setCopiedInvite] = useState(false)

  // Upload & processing progress
  const [uploadProgress, setUploadProgress] = useState<{
    done: number
    total: number
    label: string
  } | null>(null)
  const [uploadNotice, setUploadNotice] = useState('')
  const [isDraggingOver, setIsDraggingOver] = useState(false)
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  // Profile & My uploaded files
  const [profileData, setProfileData] = useState<MyPhotosResponse | null>(null)
  const [loadingProfile, setLoadingProfile] = useState(false)
  const [profileNameDraft, setProfileNameDraft] = useState(
    () => localStorage.getItem('yaadein_name') || '',
  )
  const [profileNotice, setProfileNotice] = useState('')
  const [deletingPhotoId, setDeletingPhotoId] = useState<string | null>(null)
  const [revealedIds, setRevealedIds] = useState<Record<string, boolean>>({})

  // Librarian (Ask your album)
  const [askInput, setAskInput] = useState('')
  const [asking, setAsking] = useState(false)
  const [askResult, setAskResult] = useState<{
    answer: string
    photoIds: string[]
  } | null>(null)

  // Chaser nudges
  const [nudges, setNudges] = useState<NudgeItem[] | null>(null)
  const [loadingNudges, setLoadingNudges] = useState(false)

  // Lightbox & Accessibility audio
  const [selectedPhoto, setSelectedPhoto] = useState<TripPhoto | null>(null)
  const [isSpeaking, setIsSpeaking] = useState(false)

  const saveDisplayName = (name: string) => {
    const clean = name.trim()
    setDisplayName(clean)
    if (clean) localStorage.setItem('yaadein_name', clean)
  }

  const loadTrips = useCallback(async () => {
    setLoadingTrips(true)
    setGlobalError('')
    try {
      const res = await api.listTrips()
      setTrips(res.trips)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not reach backend API')
    } finally {
      setLoadingTrips(false)
    }
  }, [])

  const loadTripDetail = useCallback(async (tripId: string) => {
    try {
      const res = await api.getTripDetail(tripId)
      setDetail(res)
      setGlobalError('')
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Failed to load trip')
    }
  }, [])

  const loadProfile = useCallback(async () => {
    setLoadingProfile(true)
    setGlobalError('')
    try {
      const res = await api.getMyPhotos()
      setProfileData(res)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Failed to load profile files')
    } finally {
      setLoadingProfile(false)
    }
  }, [])

  const openProfile = () => {
    setProfileNameDraft(displayName)
    setProfileNotice('')
    setScreen('profile')
    loadProfile()
  }

  // Initial data load on mount
  useEffect(() => {
    let cancelled = false
    api.listTrips()
      .then((res) => {
        if (!cancelled) setTrips(res.trips)
      })
      .catch((err) => {
        if (!cancelled) {
          setGlobalError(err instanceof Error ? err.message : 'Could not reach backend API')
        }
      })

    if (!initParams.code && initParams.trip) {
      api.getTripDetail(initParams.trip)
        .then((res) => {
          if (!cancelled) setDetail(res)
        })
        .catch((err) => {
          if (!cancelled) {
            setGlobalError(err instanceof Error ? err.message : 'Failed to load trip')
          }
        })
    }
    return () => {
      cancelled = true
    }
  }, [initParams.code, initParams.trip])

  // Live polling while Trip Concierge pipeline is processing
  useEffect(() => {
    if (screen !== 'album' || !activeTripId) return
    if (detail?.trip.status !== 'processing') return
    const timer = window.setInterval(() => {
      loadTripDetail(activeTripId)
    }, 2500)
    return () => window.clearInterval(timer)
  }, [screen, activeTripId, detail?.trip.status, loadTripDetail])

  // Stop speech synthesis on unmount or screen change
  useEffect(() => {
    return () => {
      if ('speechSynthesis' in window) window.speechSynthesis.cancel()
    }
  }, [screen])

  const openTrip = (tripId: string) => {
    setActiveTripId(tripId)
    setAskResult(null)
    setNudges(null)
    setUploadNotice('')
    setDetail(null)
    setScreen('album')
    loadTripDetail(tripId)
  }

  async function uploadAndProcessFiles(tripId: string, files: File[]) {
    if (!files.length) return
    const supported = files.filter(isSupportedImageFile)
    const unsupportedCount = files.length - supported.length
    if (!supported.length) {
      setGlobalError('No supported image files found. Please choose JPG, PNG, or WebP photos.')
      return
    }

    const capped = supported.slice(0, 200)
    setUploadProgress({
      done: 0,
      total: capped.length,
      label: `Preparing ${capped.length} photo(s) (EXIF + 768px thumbnails)...`,
    })
    setUploadNotice('')
    setGlobalError('')

    let completed = 0
    let uploadedCount = 0
    let preHeldCount = 0
    let limitReached = false
    const skippedFiles: string[] = []
    if (unsupportedCount > 0) {
      skippedFiles.push(`${unsupportedCount} unsupported file(s)`)
    }
    if (supported.length > 200) {
      skippedFiles.push(`${supported.length - 200} over the 200-photo trip cap`)
    }

    let cursor = 0
    const workerCount = Math.min(3, capped.length)

    const uploadWithRetry = async (file: File) => {
      const prepared = await preparePhotoForUpload(file)
      const payload = {
        photoId: prepared.photoId,
        thumbB64: prepared.thumbB64,
        takenAt: prepared.takenAt,
        lat: prepared.lat,
        lng: prepared.lng,
        hash: prepared.hash,
        fileName: prepared.fileName,
      }
      try {
        return await api.registerPhoto(tripId, payload)
      } catch (err) {
        const msg = err instanceof Error ? err.message : ''
        if (msg.includes('limit') || msg.includes('429')) throw err
        // Single transient retry for shaky mobile connections
        await new Promise((r) => window.setTimeout(r, 450))
        return api.registerPhoto(tripId, payload)
      }
    }

    try {
      await Promise.all(
        Array.from({ length: workerCount }, async () => {
          while (cursor < capped.length && !limitReached) {
            const idx = cursor++
            const file = capped[idx]
            try {
              const res = await uploadWithRetry(file)
              uploadedCount += 1
              if (res.heldForReview) preHeldCount += 1
            } catch (err) {
              const msg = err instanceof Error ? err.message : 'Upload failed'
              if (msg.toLowerCase().includes('limit')) {
                limitReached = true
                skippedFiles.push(msg)
              } else {
                skippedFiles.push(`${file.name} (${msg})`)
              }
            } finally {
              completed += 1
              setUploadProgress({
                done: completed,
                total: capped.length,
                label: `Uploaded ${uploadedCount} of ${capped.length} · ${file.name}`,
              })
            }
          }
        }),
      )

      if (uploadedCount > 0) {
        setUploadProgress({
          done: capped.length,
          total: capped.length,
          label: 'Starting Trip Concierge AI pipeline (checking receipts/IDs, duplicates & chapters)...',
        })
        await api.processTrip(tripId)
        await loadTripDetail(tripId)
        await loadTrips()

        const parts = [`Uploaded ${uploadedCount} photo(s) — AI agents are scanning & organizing your album.`]
        if (preHeldCount > 0) {
          parts.push(`${preHeldCount} item(s) flagged for human review.`)
        }
        if (skippedFiles.length > 0) {
          parts.push(`Skipped: ${skippedFiles.slice(0, 3).join(', ')}${skippedFiles.length > 3 ? '...' : ''}.`)
        }
        setUploadNotice(parts.join(' '))
      } else if (skippedFiles.length > 0) {
        setGlobalError(`Could not upload photos: ${skippedFiles.slice(0, 3).join(', ')}`)
      }
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Photo upload failed')
    } finally {
      setUploadProgress(null)
    }
  }

  async function handleCreate(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!displayName.trim() || !tripName.trim()) return
    setSubmitting(true)
    setGlobalError('')
    try {
      saveDisplayName(displayName)
      const res = await api.createTrip({
        name: tripName.trim(),
        ownerName: displayName.trim(),
        startDate: startDate || undefined,
        endDate: endDate || undefined,
      })
      setTripName('')
      setStartDate('')
      setEndDate('')
      await loadTrips()
      openTrip(res.tripId)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Failed to create trip')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleJoin(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!displayName.trim() || !tripCode.trim()) return
    setSubmitting(true)
    setGlobalError('')
    try {
      saveDisplayName(displayName)
      const code = tripCode.trim().toUpperCase()
      const res = joinTripId
        ? await api.joinTripById(joinTripId, { name: displayName.trim(), joinCode: code })
        : await api.joinTripByCode({ name: displayName.trim(), joinCode: code })
      setTripCode('')
      setJoinTripId('')
      window.history.replaceState({}, '', '/')
      await loadTrips()
      openTrip(res.tripId)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not join trip')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleScanMixedPhotos(e: React.ChangeEvent<HTMLInputElement>) {
    const rawFiles = Array.from(e.target.files || [])
    e.target.value = ''
    const files = rawFiles.filter(isSupportedImageFile)
    if (!files.length) {
      if (rawFiles.length) setGlobalError('Please select JPG, PNG, or WebP photos.')
      return
    }
    setScanningClusters(true)
    setGlobalError('')
    try {
      const found = await clusterPhotosByTrip(files)
      setClusters(found)
      const defaults: Record<string, string> = {}
      for (const c of found) defaults[c.id] = c.suggestedName
      setClusterNames(defaults)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not read photo metadata')
    } finally {
      setScanningClusters(false)
    }
  }

  async function handleConfirmCluster(cluster: TripCluster) {
    const owner = displayName.trim() || window.prompt('Your name for the trip album?')?.trim() || ''
    if (!owner) return
    saveDisplayName(owner)
    setSubmitting(true)
    setGlobalError('')
    try {
      const chosenName = (clusterNames[cluster.id] || cluster.suggestedName).trim()
      const created = await api.createTrip({
        name: chosenName,
        ownerName: owner,
        startDate: cluster.startDate,
        endDate: cluster.endDate,
      })
      openTrip(created.tripId)
      await uploadAndProcessFiles(created.tripId, cluster.files)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Failed creating clustered trip')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleRunPipeline(force = false) {
    if (!activeTripId) return
    setGlobalError('')
    try {
      await api.processTrip(activeTripId, false, force)
      await loadTripDetail(activeTripId)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not start agent pipeline')
    }
  }

  async function handleReview(photoId: string, action: 'approve' | 'restore' | 'hide') {
    if (!activeTripId) return
    try {
      await api.reviewPhoto(activeTripId, photoId, action)
      await loadTripDetail(activeTripId)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Review action failed')
    }
  }

  function toggleReveal(photoId: string) {
    setRevealedIds((prev) => ({ ...prev, [photoId]: !prev[photoId] }))
  }

  async function handleDeletePhotoFromAlbum(photo: TripPhoto) {
    if (!activeTripId) return
    const label = photo.fileName || 'this file'
    if (!window.confirm(`Remove "${label}" permanently from this trip?`)) return
    setDeletingPhotoId(photo.id)
    setGlobalError('')
    try {
      await api.deletePhoto(activeTripId, photo.id)
      if (selectedPhoto?.id === photo.id) setSelectedPhoto(null)
      await Promise.all([loadTripDetail(activeTripId), loadTrips()])
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not remove file')
    } finally {
      setDeletingPhotoId(null)
    }
  }

  async function handleDeleteProfilePhoto(photo: ProfilePhotoItem) {
    const label = photo.fileName || 'this file'
    if (!window.confirm(`Remove "${label}" from "${photo.tripName}" and your profile?`)) return
    setDeletingPhotoId(photo.id)
    setGlobalError('')
    setProfileNotice('')
    try {
      await api.deletePhoto(photo.tripId, photo.id)
      setProfileData((prev) => {
        if (!prev) return prev
        const nextPhotos = prev.photos.filter((p) => !(p.id === photo.id && p.tripId === photo.tripId))
        const nextHeld = nextPhotos.filter(
          (p) => p.flags?.sensitive && p.reviewStatus === 'pending',
        ).length
        return {
          ...prev,
          totalPhotos: nextPhotos.length,
          heldCount: nextHeld,
          photos: nextPhotos,
        }
      })
      setProfileNotice(`Removed "${label}" from ${photo.tripName}.`)
      await loadTrips()
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not remove file')
    } finally {
      setDeletingPhotoId(null)
    }
  }

  async function handleAsk(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!activeTripId || !askInput.trim()) return
    setAsking(true)
    setGlobalError('')
    try {
      const res = await api.askAlbum(activeTripId, askInput.trim())
      setAskResult(res)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Librarian search failed')
    } finally {
      setAsking(false)
    }
  }

  async function handleLoadNudges() {
    if (!activeTripId || !detail) return
    setLoadingNudges(true)
    setGlobalError('')
    try {
      const joinUrl = `${window.location.origin}/?trip=${activeTripId}&code=${detail.trip.joinCode}`
      const res = await api.generateNudges(activeTripId, joinUrl)
      setNudges(res.nudges)
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not draft nudges')
    } finally {
      setLoadingNudges(false)
    }
  }

  function handleReadAlbumAloud() {
    if (!('speechSynthesis' in window) || !detail) return
    if (isSpeaking) {
      window.speechSynthesis.cancel()
      setIsSpeaking(false)
      return
    }

    const visible = detail.photos.filter((p) => !p.flags?.hidden)
    const lines = [
      `Album: ${detail.trip.name}.`,
      detail.trip.summary || '',
      ...visible.slice(0, 15).map((p, i) => `Photo ${i + 1}: ${p.altText || p.captionEn || 'Trip memory'}`),
    ].filter(Boolean)

    const utter = new SpeechSynthesisUtterance(lines.join(' '))
    utter.rate = 0.98
    utter.onend = () => setIsSpeaking(false)
    utter.onerror = () => setIsSpeaking(false)
    setIsSpeaking(true)
    window.speechSynthesis.speak(utter)
  }

  const memberNames = useMemo(() => {
    const map: Record<string, string> = {}
    for (const m of detail?.members || []) map[m.id] = m.name
    return map
  }, [detail?.members])

  const photosById = useMemo(() => {
    const map: Record<string, TripPhoto> = {}
    for (const p of detail?.photos || []) map[p.id] = p
    return map
  }, [detail?.photos])

  const visiblePhotos = useMemo(() => {
    const list = (detail?.photos || []).filter((p) => !p.flags?.hidden)
    if (askResult && askResult.photoIds.length > 0) {
      const set = new Set(askResult.photoIds)
      return list.filter((p) => set.has(p.id))
    }
    return list
  }, [detail?.photos, askResult])

  const reviewQueue = useMemo(
    () =>
      (detail?.photos || []).filter(
        (p) => p.reviewStatus === 'pending' && (p.flags?.sensitive || Boolean(p.flags?.duplicateOf)),
      ),
    [detail?.photos],
  )

  const inviteUrl = detail
    ? `${window.location.origin}/?trip=${detail.trip.tripId}&code=${detail.trip.joinCode}`
    : ''

  const renderCaption = (photo: TripPhoto) => {
    if (captionLang === 'roman_ur') {
      return photo.captionUr || photo.captionEn || 'Awaiting AI caption...'
    }
    if (captionLang === 'ur_script') {
      return photo.captionUrScript || photo.captionUr || photo.captionEn || 'تصویر کا کیپشن تیار ہو رہا ہے...'
    }
    return photo.captionEn || 'Awaiting AI caption...'
  }

  const avatarInitial = (displayName || 'Y').slice(0, 1).toUpperCase()

  return (
    <main className="app">
      <nav className="navbar">
        <button className="logo" onClick={() => setScreen('home')}>
          yaadein<span>✳</span>
        </button>
        <div className="nav-links">
          <button onClick={() => { setScreen('home'); loadTrips() }}>My memories</button>
          <button onClick={() => setScreen('find')}>Find my trip</button>
          <button onClick={() => setScreen('create')}>Create album</button>
          <button onClick={openProfile}>My profile</button>
        </div>
        <button
          className="avatar"
          title={displayName ? `${displayName} · Open profile` : 'Open your profile'}
          onClick={openProfile}
        >
          {avatarInitial}
        </button>
      </nav>

      {!isFirebaseConfigured && (
        <div className="status-banner">
          <span>
            Local Dev Mode (set <code>VITE_FIREBASE_API_KEY</code> in <code>web/.env</code> for Firebase Anonymous Auth).
          </span>
        </div>
      )}

      {globalError && (
        <div className="error-banner" role="alert">
          <span>{globalError}</span>
          <button onClick={() => setGlobalError('')}>Dismiss</button>
        </div>
      )}

      {screen === 'home' && (
        <>
          <section className="hero">
            <div className="hero-copy">
              <span className="eyebrow">MULTI-AGENT TRIP MEMORY ALBUM</span>
              <h1>
                Life happens.
                <br />
                <em>Keep the moments.</em>
              </h1>
              <p>
                Google Drive stores photos. Yaadein does the work nobody wants to do after a trip —
                curating, deduplicating across friends, holding CNICs/receipts for your approval,
                and telling your trip&apos;s story in English &amp; Urdu.
              </p>
              <div className="hero-actions">
                <button className="primary-btn" onClick={() => setScreen('create')}>
                  Start a memory album <span>↗</span>
                </button>
                <button className="light-btn" onClick={() => setScreen('find')}>
                  Find my trip from gallery ✨
                </button>
                <button className="text-btn" onClick={() => setScreen('join')}>
                  I have an invite code →
                </button>
              </div>
              <div className="tiny-note">
                Originals preserved · Human-in-the-loop privacy · Accessible alt-text &amp; Urdu RTL
              </div>
            </div>

            <div className="photo-collage">
              <div className="photo photo-one">
                <img
                  src="https://images.unsplash.com/photo-1470770841072-f978cf4d019e?w=900"
                  alt="Mountain lake in golden hour light"
                />
              </div>
              <div className="photo photo-two">
                <img
                  src="https://images.unsplash.com/photo-1500530855697-b586d89ba3ee?w=600"
                  alt="Winding mountain road during a road trip"
                />
              </div>
              <div className="photo-note">the good days ♡</div>
              <span className="collage-sticker">✳</span>
            </div>
          </section>

          <section className="trips-section">
            <div className="section-top">
              <div>
                <span className="eyebrow">THE MEMORY BOX</span>
                <h2>Your trips, collected.</h2>
              </div>
              <button className="view-all" onClick={loadTrips}>
                {loadingTrips ? 'Refreshing...' : 'Refresh albums ↻'}
              </button>
            </div>

            {trips.length === 0 ? (
              <div className="empty-box">
                <p>No trip albums yet on this device. Start a new trip, scan your gallery with Find My Trip, or join a friend&apos;s album with an invite code.</p>
                <div className="empty-actions">
                  <button className="primary-btn" onClick={() => setScreen('create')}>
                    Create your first album ↗
                  </button>
                  <button className="light-btn" onClick={() => setScreen('join')}>
                    Join with code →
                  </button>
                </div>
              </div>
            ) : (
              <div className="trip-grid">
                {trips.map((trip, index) => (
                  <button className="trip-card" key={trip.tripId} onClick={() => openTrip(trip.tripId)}>
                    <div className="trip-image">
                      {trip.coverThumbB64 ? (
                        <img src={thumbSrc(trip.coverThumbB64)} alt={trip.name} />
                      ) : (
                        <div className="trip-placeholder">No photos yet</div>
                      )}
                      <span className="trip-number">0{index + 1}</span>
                      <span className={`trip-status-pill status-${trip.status}`}>{trip.status}</span>
                    </div>
                    <div className="trip-info">
                      <div>
                        <h3>{trip.name}</h3>
                        <p>
                          Code {trip.joinCode} · {formatDateRange(trip.startDate, trip.endDate)}
                        </p>
                      </div>
                      <span className="photo-count">{trip.photoCount ?? 0} photos</span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </section>

          <section className="invite-strip">
            <div>
              <span className="eyebrow">BETTER WHEN SHARED</span>
              <h2>Your friends took photos too.</h2>
              <p>Share one QR code — friends join with just their name, no app install needed.</p>
            </div>
            <button className="light-btn" onClick={() => setScreen('join')}>
              Join a trip →
            </button>
          </section>
        </>
      )}

      {screen === 'find' && (
        <section className="form-page">
          <button className="back-btn" onClick={() => setScreen('home')}>
            ← Back to memories
          </button>
          <div className="find-card">
            <span className="eyebrow">SMART TRIP DISCOVERY</span>
            <h1>
              Find your trip
              <br />
              <em>from mixed photos.</em>
            </h1>
            <p>
              Select photos from your phone gallery. Yaadein reads EXIF dates and GPS locally on
              your device to group them into trip proposals before anything is uploaded.
            </p>

            <div className="find-controls">
              <label className="field-inline">
                <span>Your name</span>
                <input
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="e.g. Ali"
                />
              </label>
              <label className="primary-btn file-btn">
                {scanningClusters ? 'Scanning EXIF metadata...' : 'Pick photos from gallery ↗'}
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  hidden
                  onChange={handleScanMixedPhotos}
                />
              </label>
            </div>

            {clusters.length > 0 && (
              <div className="cluster-list">
                {clusters.map((cluster) => (
                  <div className="cluster-card" key={cluster.id}>
                    <div className="cluster-thumbs">
                      {cluster.previews.map((src, i) => (
                        <img key={i} src={src} alt="Cluster preview" />
                      ))}
                    </div>
                    <div className="cluster-body">
                      <span className="eyebrow">
                        {cluster.files.length} PHOTOS · {formatDateRange(cluster.startDate, cluster.endDate)}
                        {cluster.hasGps ? ' · GPS detected' : ''}
                      </span>
                      <input
                        value={clusterNames[cluster.id] ?? cluster.suggestedName}
                        onChange={(e) =>
                          setClusterNames((prev) => ({ ...prev, [cluster.id]: e.target.value }))
                        }
                      />
                      <button
                        className="primary-btn"
                        disabled={submitting}
                        onClick={() => handleConfirmCluster(cluster)}
                      >
                        {submitting ? 'Creating & uploading...' : 'Create album & upload cluster ↗'}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      )}

      {(screen === 'create' || screen === 'join') && (
        <section className="form-page">
          <button className="back-btn" onClick={() => setScreen('home')}>
            ← Back to memories
          </button>
          <div className="form-card">
            <span className="eyebrow">
              {screen === 'create' ? 'A NEW ADVENTURE' : 'YOU HAVE AN INVITATION'}
            </span>
            <h1>
              {screen === 'create' ? (
                <>
                  Let&apos;s make
                  <br />
                  <em>some memories.</em>
                </>
              ) : (
                <>
                  Come on in.
                  <br />
                  <em>You&apos;re invited.</em>
                </>
              )}
            </h1>
            <p>
              {screen === 'create'
                ? 'Give your trip a name. You will get a QR code and invite code right away.'
                : 'No signup needed — enter your name and the invite code shared by your group.'}
            </p>

            {screen === 'create' ? (
              <form onSubmit={handleCreate}>
                <label htmlFor="ownerName">Your name</label>
                <input
                  id="ownerName"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="e.g. Ali"
                  required
                />

                <label htmlFor="tripName">What should we call this trip?</label>
                <input
                  id="tripName"
                  value={tripName}
                  onChange={(e) => setTripName(e.target.value)}
                  placeholder="e.g. Hunza Valley Trip"
                  required
                />

                <div className="date-row">
                  <DatePickerField
                    id="startDate"
                    label="Start date (optional)"
                    value={startDate}
                    placeholder="YYYY-MM-DD"
                    onChange={(next) => {
                      setStartDate(next)
                      if (endDate && next && endDate < next) setEndDate(next)
                    }}
                  />
                  <DatePickerField
                    id="endDate"
                    label="End date (optional)"
                    value={endDate}
                    placeholder="YYYY-MM-DD"
                    minDate={startDate || undefined}
                    onChange={setEndDate}
                  />
                </div>

                <button className="primary-btn full-btn" type="submit" disabled={submitting}>
                  {submitting ? 'Creating album...' : 'Create my album ↗'}
                </button>
              </form>
            ) : (
              <form onSubmit={handleJoin}>
                <label htmlFor="joinName">Your name</label>
                <input
                  id="joinName"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="e.g. Sara"
                  required
                />

                <label htmlFor="tripCode">Invitation code</label>
                <input
                  id="tripCode"
                  value={tripCode}
                  onChange={(e) => setTripCode(e.target.value.toUpperCase())}
                  placeholder="e.g. H7K9P2"
                  required
                />

                <button className="primary-btn full-btn" type="submit" disabled={submitting}>
                  {submitting ? 'Joining album...' : 'Join the album ↗'}
                </button>
              </form>
            )}
          </div>
        </section>
      )}

      {screen === 'album' && (
        <section className="album-workspace">
          <div className="album-topbar">
            <button className="back-btn" onClick={() => { setScreen('home'); loadTrips() }}>
              ← Back to memories
            </button>
            <div className="album-actions-bar">
              <div className="lang-toggle" role="group" aria-label="Caption language">
                <button
                  className={captionLang === 'en' ? 'active' : ''}
                  onClick={() => setCaptionLang('en')}
                >
                  EN
                </button>
                <button
                  className={captionLang === 'roman_ur' ? 'active' : ''}
                  onClick={() => setCaptionLang('roman_ur')}
                >
                  Roman Urdu
                </button>
                <button
                  className={captionLang === 'ur_script' ? 'active' : ''}
                  onClick={() => setCaptionLang('ur_script')}
                >
                  اردو
                </button>
              </div>
              <button className="light-btn compact-btn" onClick={handleReadAlbumAloud} disabled={!detail}>
                {isSpeaking ? '⏹ Stop audio' : '🔊 Read me the album'}
              </button>
              {detail && (
                <button
                  className="light-btn compact-btn"
                  onClick={() => api.downloadExport(detail.trip.tripId, detail.trip.name)}
                >
                  Download ZIP ↓
                </button>
              )}
              {detail?.isOwner && (
                <button
                  className="danger-btn compact-btn"
                  onClick={async () => {
                    if (!window.confirm(`Delete "${detail.trip.name}" and all its photos?`)) return
                    await api.deleteTrip(detail.trip.tripId)
                    await loadTrips()
                    setScreen('home')
                  }}
                >
                  Delete trip
                </button>
              )}
            </div>
          </div>

          {uploadProgress && (
            <div className="progress-banner" role="status">
              <div className="progress-label">{uploadProgress.label}</div>
              <div className="progress-track">
                <div
                  className="progress-fill"
                  style={{
                    width: `${Math.round((uploadProgress.done / Math.max(uploadProgress.total, 1)) * 100)}%`,
                  }}
                />
              </div>
            </div>
          )}

          {uploadNotice && (
            <div className="status-banner">
              <span>{uploadNotice}</span>
              <button className="text-btn" onClick={() => setUploadNotice('')}>Dismiss</button>
            </div>
          )}

          {!detail ? (
            <div className="empty-box">Loading shared trip album...</div>
          ) : (
            <>
              {/* Hero summary + Invite QR */}
              <div className="album-header-grid">
                <div
                  className={`album-header-card ${isDraggingOver ? 'drop-active' : ''}`}
                  onDragOver={(e) => {
                    e.preventDefault()
                    if (!isDraggingOver) setIsDraggingOver(true)
                  }}
                  onDragLeave={(e) => {
                    if (e.currentTarget === e.target) setIsDraggingOver(false)
                  }}
                  onDrop={(e) => {
                    e.preventDefault()
                    setIsDraggingOver(false)
                    const dropped = Array.from(e.dataTransfer.files || [])
                    if (dropped.length && activeTripId && !uploadProgress) {
                      uploadAndProcessFiles(activeTripId, dropped)
                    }
                  }}
                >
                  <div className="album-title-row">
                    <span className="eyebrow">
                      {formatDateRange(detail.trip.startDate, detail.trip.endDate)} · CODE {detail.trip.joinCode}
                    </span>
                    <span className={`trip-status-pill status-${detail.trip.status}`}>
                      {detail.trip.status === 'processing' ? 'Agents working...' : detail.trip.status}
                    </span>
                  </div>
                  <h1>{detail.trip.name}</h1>
                  <p className="album-story" dir={captionLang === 'ur_script' ? 'rtl' : 'ltr'}>
                    {captionLang === 'roman_ur'
                      ? detail.trip.summaryUr || detail.trip.summary || 'Upload photos and run the AI agents to craft your trip story.'
                      : detail.trip.summary || 'Upload photos from your group and let Trip Concierge, Curator, Dedup & Storyteller organize your memories.'}
                  </p>

                  <div className="contributor-row">
                    {detail.members.map((m) => (
                      <span className="member-pill" key={m.id}>
                        {m.name} · <strong>{m.photoCount}</strong>
                      </span>
                    ))}
                  </div>

                  <div className="upload-controls">
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept="image/*"
                      multiple
                      hidden
                      onChange={(e) => {
                        const list = Array.from(e.target.files || [])
                        if (list.length && activeTripId) uploadAndProcessFiles(activeTripId, list)
                        e.target.value = ''
                      }}
                    />
                    <button
                      className="primary-btn"
                      disabled={Boolean(uploadProgress)}
                      onClick={() => fileInputRef.current?.click()}
                    >
                      {uploadProgress ? 'Uploading...' : '+ Add trip photos ↗'}
                    </button>
                    <button
                      className="light-btn"
                      disabled={detail.trip.status === 'processing' || detail.photos.length === 0}
                      onClick={() => handleRunPipeline(false)}
                    >
                      {detail.trip.status === 'processing' ? 'Pipeline running...' : 'Run AI Agents ✳'}
                    </button>
                    <button
                      className="text-btn"
                      disabled={detail.trip.status === 'processing' || detail.photos.length === 0}
                      onClick={() => handleRunPipeline(true)}
                    >
                      Re-scan all photos ↻
                    </button>
                  </div>
                  <p className="drop-hint">
                    Tip: drag &amp; drop photos here anytime. Receipts, CNICs &amp; ID cards are automatically held for human review.
                  </p>
                </div>

                <div className="qr-card">
                  <div className="qr-card-top">
                    <span className="eyebrow">INVITE FRIENDS</span>
                    <button className="text-btn" onClick={() => setShowQr((v) => !v)}>
                      {showQr ? 'Hide QR' : 'Show QR'}
                    </button>
                  </div>
                  {showQr && (
                    <div className="qr-box">
                      <QRCodeSVG value={inviteUrl} size={136} bgColor="#fbf9f2" fgColor="#3d4538" />
                    </div>
                  )}
                  <div className="invite-code-big">{detail.trip.joinCode}</div>
                  <button
                    className="light-btn full-btn"
                    onClick={() => {
                      navigator.clipboard?.writeText(inviteUrl)
                      setCopiedInvite(true)
                      setTimeout(() => setCopiedInvite(false), 2000)
                    }}
                  >
                    {copiedInvite ? 'Invite link copied ✓' : 'Copy invite link'}
                  </button>
                </div>
              </div>

              {/* Agent Activity Feed + Chaser Nudges */}
              <div className="agent-grid">
                <div className="panel-card">
                  <div className="panel-head">
                    <span className="eyebrow">LIVE AGENT ACTIVITY FEED</span>
                    <button className="text-btn" onClick={() => activeTripId && loadTripDetail(activeTripId)}>
                      Refresh ↻
                    </button>
                  </div>
                  <div className="activity-feed">
                    {detail.agentLog.length === 0 ? (
                      <p className="muted">Waiting for photos...</p>
                    ) : (
                      detail.agentLog
                        .slice()
                        .reverse()
                        .map((entry) => (
                          <div className="activity-item" key={entry.id}>
                            <span className="agent-badge">{entry.agent}</span>
                            <span className="agent-msg">{entry.message}</span>
                          </div>
                        ))
                    )}
                  </div>
                </div>

                <div className="panel-card">
                  <div className="panel-head">
                    <span className="eyebrow">CHASER AGENT · MISSING PHOTOS</span>
                    <button className="text-btn" onClick={handleLoadNudges} disabled={loadingNudges}>
                      {loadingNudges ? 'Drafting...' : 'Draft WhatsApp nudges ↗'}
                    </button>
                  </div>
                  {nudges === null ? (
                    <p className="muted">
                      Spot who hasn&apos;t uploaded yet and generate a friendly Roman Urdu / English WhatsApp nudge.
                    </p>
                  ) : nudges.length === 0 ? (
                    <p className="muted">Everyone in this trip has already contributed photos!</p>
                  ) : (
                    <div className="nudge-list">
                      {nudges.map((n) => (
                        <div className="nudge-item" key={n.uid}>
                          <div>
                            <strong>{n.name}</strong> ({n.photoCount} photos)
                            <p>{n.messageRomanUr}</p>
                          </div>
                          <a
                            className="light-btn compact-btn"
                            href={n.whatsappUrlRomanUr}
                            target="_blank"
                            rel="noreferrer"
                          >
                            WhatsApp ↗
                          </a>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Human-in-the-loop Review Queue */}
              {reviewQueue.length > 0 && (
                <section className="review-section">
                  <div className="section-top">
                    <div>
                      <span className="eyebrow">HUMAN IN THE LOOP · NEEDS YOUR APPROVAL</span>
                      <h2>Held for review ({reviewQueue.length})</h2>
                    </div>
                  </div>
                  <div className="review-grid">
                    {reviewQueue.map((photo) => {
                      const isSensitive = Boolean(photo.flags?.sensitive)
                      const isRevealed = Boolean(revealedIds[photo.id])
                      const canDelete = detail.isOwner || photo.uploaderUid === detail.viewerUid
                      const reason = isSensitive
                        ? `Privacy hold: detected ${photo.flags.sensitiveType || 'sensitive document'}`
                        : `Near-duplicate: ${photo.flags.duplicateReason || 'kept sharper shot'}`
                      return (
                        <div className="review-card" key={photo.id}>
                          <div className="review-thumb-wrap">
                            {photo.thumbB64 ? (
                              <img
                                src={thumbSrc(photo.thumbB64)}
                                alt={photo.altText || 'Photo pending review'}
                                className={isSensitive && !isRevealed ? 'blurred-sensitive' : ''}
                              />
                            ) : (
                              <div className="trip-placeholder">Hidden for privacy</div>
                            )}
                            <span className="review-badge">
                              {isSensitive ? `🔒 ${photo.flags.sensitiveType || 'sensitive'}` : '♊ Duplicate'}
                            </span>
                            {isSensitive && photo.thumbB64 && (
                              <button
                                type="button"
                                className="reveal-chip"
                                onClick={() => toggleReveal(photo.id)}
                              >
                                {isRevealed ? 'Blur preview' : 'Reveal to review'}
                              </button>
                            )}
                          </div>
                          <div className="review-body">
                            <p>{reason}</p>
                            <div className="review-actions">
                              {detail.isOwner ? (
                                <>
                                  <button
                                    className="primary-btn compact-btn"
                                    onClick={() => handleReview(photo.id, 'approve')}
                                  >
                                    Approve hide
                                  </button>
                                  <button
                                    className="light-btn compact-btn"
                                    onClick={() => handleReview(photo.id, 'restore')}
                                  >
                                    Restore
                                  </button>
                                </>
                              ) : (
                                <span className="muted">Waiting for trip owner approval</span>
                              )}
                              {canDelete && (
                                <button
                                  className="danger-btn compact-btn"
                                  disabled={deletingPhotoId === photo.id}
                                  onClick={() => handleDeletePhotoFromAlbum(photo)}
                                >
                                  {deletingPhotoId === photo.id ? 'Removing...' : 'Remove'}
                                </button>
                              )}
                            </div>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </section>
              )}

              {/* Librarian: Ask your album */}
              <section className="ask-section">
                <form className="ask-bar" onSubmit={handleAsk}>
                  <input
                    value={askInput}
                    onChange={(e) => setAskInput(e.target.value)}
                    placeholder="Ask Librarian: e.g. 'show me everyone laughing at dinner' or 'mountain sunset'"
                  />
                  <button className="primary-btn" type="submit" disabled={asking}>
                    {asking ? 'Searching...' : 'Ask album ✳'}
                  </button>
                  {askResult && (
                    <button
                      type="button"
                      className="light-btn"
                      onClick={() => {
                        setAskResult(null)
                        setAskInput('')
                      }}
                    >
                      Clear filter
                    </button>
                  )}
                </form>
                {askResult && (
                  <div className="ask-answer">
                    <strong>Librarian:</strong> {askResult.answer} ({askResult.photoIds.length} matching photo(s))
                  </div>
                )}
              </section>

              {/* Chapters & Photo Gallery */}
              {visiblePhotos.length === 0 ? (
                <div className="empty-box">
                  <p>No visible photos match right now. Upload photos above to begin!</p>
                </div>
              ) : detail.chapters.length > 0 && !askResult ? (
                <div className="chapters-wrap">
                  {detail.chapters.map((chapter) => {
                    const chPhotos = chapter.photoIds
                      .map((id) => photosById[id])
                      .filter((p): p is TripPhoto => Boolean(p) && !p.flags?.hidden)
                    if (!chPhotos.length) return null
                    return (
                      <section className="chapter-block" key={chapter.id}>
                        <div className="chapter-header">
                          <span className="eyebrow">CHAPTER 0{chapter.order}</span>
                          <h2>
                            {captionLang === 'roman_ur' && chapter.titleUr ? chapter.titleUr : chapter.title}
                          </h2>
                          {chapter.summary && <p>{chapter.summary}</p>}
                        </div>
                        <div className="photo-grid">
                          {chPhotos.map((photo) => (
                            <button
                              className="gallery-card"
                              key={photo.id}
                              onClick={() => setSelectedPhoto(photo)}
                            >
                              {photo.thumbB64 && (
                                <img
                                  src={thumbSrc(photo.thumbB64)}
                                  alt={photo.altText || photo.captionEn || 'Trip memory'}
                                />
                              )}
                              <div className="gallery-meta">
                                <p dir={captionLang === 'ur_script' ? 'rtl' : 'ltr'}>
                                  {renderCaption(photo)}
                                </p>
                                <div className="gallery-foot">
                                  <span>By {memberNames[photo.uploaderUid] || 'Friend'}</span>
                                  {detail.trip.coverPhotoId === photo.id && (
                                    <span className="cover-tag">★ Cover</span>
                                  )}
                                </div>
                              </div>
                            </button>
                          ))}
                        </div>
                      </section>
                    )
                  })}
                </div>
              ) : (
                <section className="chapter-block">
                  <div className="chapter-header">
                    <span className="eyebrow">{askResult ? 'SEARCH RESULTS' : 'UPLOADED PHOTOS'}</span>
                    <h2>{askResult ? 'Matching memories' : 'All trip photos'}</h2>
                  </div>
                  <div className="photo-grid">
                    {visiblePhotos.map((photo) => (
                      <button
                        className="gallery-card"
                        key={photo.id}
                        onClick={() => setSelectedPhoto(photo)}
                      >
                        {photo.thumbB64 && (
                          <img
                            src={thumbSrc(photo.thumbB64)}
                            alt={photo.altText || photo.captionEn || 'Trip memory'}
                          />
                        )}
                        <div className="gallery-meta">
                          <p dir={captionLang === 'ur_script' ? 'rtl' : 'ltr'}>
                            {renderCaption(photo)}
                          </p>
                          <div className="gallery-foot">
                            <span>By {memberNames[photo.uploaderUid] || 'Friend'}</span>
                          </div>
                        </div>
                      </button>
                    ))}
                  </div>
                </section>
              )}
            </>
          )}
        </section>
      )}

      {screen === 'profile' && (
        <section className="profile-page">
          <div className="album-topbar">
            <button className="back-btn" onClick={() => { setScreen('home'); loadTrips() }}>
              ← Back to memories
            </button>
            <button className="light-btn compact-btn" onClick={loadProfile} disabled={loadingProfile}>
              {loadingProfile ? 'Refreshing...' : 'Refresh files ↻'}
            </button>
          </div>

          <div className="profile-header-card">
            <div className="profile-identity">
              <div className="profile-avatar-lg">{avatarInitial}</div>
              <div>
                <span className="eyebrow">YOUR PROFILE · UPLOADED FILES</span>
                <h1>{displayName || 'Yaadein Explorer'}</h1>
                <p className="muted">
                  Manage your display name and remove any photo, receipt, or ID file you uploaded across your trips.
                </p>
              </div>
            </div>

            <form
              className="profile-name-form"
              onSubmit={(e) => {
                e.preventDefault()
                if (!profileNameDraft.trim()) return
                saveDisplayName(profileNameDraft)
                setProfileNotice('Display name updated.')
              }}
            >
              <input
                value={profileNameDraft}
                onChange={(e) => setProfileNameDraft(e.target.value)}
                placeholder="Your display name"
              />
              <button className="primary-btn compact-btn" type="submit">
                Save name
              </button>
            </form>

            {profileData && (
              <div className="profile-stats">
                <span className="member-pill">
                  Trips joined · <strong>{profileData.tripsCount}</strong>
                </span>
                <span className="member-pill">
                  Files uploaded · <strong>{profileData.totalPhotos}</strong>
                </span>
                <span className="member-pill">
                  Held for review · <strong>{profileData.heldCount}</strong>
                </span>
              </div>
            )}
          </div>

          {profileNotice && (
            <div className="status-banner">
              <span>{profileNotice}</span>
              <button className="text-btn" onClick={() => setProfileNotice('')}>Dismiss</button>
            </div>
          )}

          {loadingProfile && !profileData ? (
            <div className="empty-box">Loading your uploaded files...</div>
          ) : !profileData || profileData.photos.length === 0 ? (
            <div className="empty-box">
              <p>You haven&apos;t uploaded any files yet. Join or create a trip album to add photos!</p>
              <div className="empty-actions">
                <button className="primary-btn" onClick={() => setScreen('create')}>
                  Create an album ↗
                </button>
                <button className="light-btn" onClick={() => setScreen('find')}>
                  Find my trip ✨
                </button>
              </div>
            </div>
          ) : (
            <div className="profile-files-grid">
              {profileData.photos.map((photo) => {
                const isSensitive = Boolean(photo.flags?.sensitive)
                const isRevealed = Boolean(revealedIds[photo.id])
                const statusLabel = isSensitive
                  ? `🔒 Held (${photo.flags.sensitiveType || 'sensitive'})`
                  : photo.flags?.duplicateOf
                    ? '♊ Duplicate hidden'
                    : photo.flags?.hidden
                      ? 'Hidden'
                      : '✓ Visible in album'
                return (
                  <div className="profile-file-card" key={`${photo.tripId}_${photo.id}`}>
                    <div className="review-thumb-wrap">
                      {photo.thumbB64 ? (
                        <img
                          src={thumbSrc(photo.thumbB64)}
                          alt={photo.altText || photo.fileName || 'Uploaded file'}
                          className={isSensitive && !isRevealed ? 'blurred-sensitive' : ''}
                        />
                      ) : (
                        <div className="trip-placeholder">No preview</div>
                      )}
                      <span className="review-badge">{statusLabel}</span>
                      {isSensitive && photo.thumbB64 && (
                        <button
                          type="button"
                          className="reveal-chip"
                          onClick={() => toggleReveal(photo.id)}
                        >
                          {isRevealed ? 'Blur' : 'Reveal'}
                        </button>
                      )}
                    </div>
                    <div className="profile-file-body">
                      <div className="profile-file-meta">
                        <strong className="profile-file-name">
                          {photo.fileName || photo.scene || photo.id}
                        </strong>
                        <button
                          type="button"
                          className="text-btn profile-trip-link"
                          onClick={() => openTrip(photo.tripId)}
                        >
                          {photo.tripName} ({photo.joinCode}) ↗
                        </button>
                      </div>
                      <p className="muted">
                        {photo.captionEn || 'Pending AI curation'}
                      </p>
                      <div className="review-actions">
                        <button
                          type="button"
                          className="light-btn compact-btn"
                          onClick={() => openTrip(photo.tripId)}
                        >
                          Open album
                        </button>
                        <button
                          type="button"
                          className="danger-btn compact-btn"
                          disabled={deletingPhotoId === photo.id}
                          onClick={() => handleDeleteProfilePhoto(photo)}
                        >
                          {deletingPhotoId === photo.id ? 'Removing...' : 'Remove file'}
                        </button>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </section>
      )}

      {selectedPhoto && (
        <div className="lightbox" role="dialog" aria-modal="true" onClick={() => setSelectedPhoto(null)}>
          <div className="lightbox-card" onClick={(e) => e.stopPropagation()}>
            <button className="lightbox-close" onClick={() => setSelectedPhoto(null)} aria-label="Close">
              ✕
            </button>
            {selectedPhoto.thumbB64 && (
              <img
                src={thumbSrc(selectedPhoto.thumbB64)}
                alt={selectedPhoto.altText || selectedPhoto.captionEn || 'Trip photo'}
              />
            )}
            <div className="lightbox-info">
              <span className="eyebrow">
                {selectedPhoto.scene || 'TRIP MEMORY'} · BY {memberNames[selectedPhoto.uploaderUid] || 'FRIEND'}
              </span>
              <p className="lb-caption">{selectedPhoto.captionEn}</p>
              {selectedPhoto.captionUr && <p className="lb-ur">{selectedPhoto.captionUr}</p>}
              {selectedPhoto.captionUrScript && (
                <p className="lb-ur-script" dir="rtl">
                  {selectedPhoto.captionUrScript}
                </p>
              )}
              {selectedPhoto.altText && (
                <p className="lb-alt">
                  <strong>Screen-reader alt-text:</strong> {selectedPhoto.altText}
                </p>
              )}
              {selectedPhoto.tags?.length > 0 && (
                <div className="tag-row">
                  {selectedPhoto.tags.map((t) => (
                    <span className="tag-chip" key={t}>
                      #{t}
                    </span>
                  ))}
                </div>
              )}
              {detail && (detail.isOwner || selectedPhoto.uploaderUid === detail.viewerUid) && (
                <div className="lightbox-actions">
                  <button
                    className="danger-btn compact-btn"
                    disabled={deletingPhotoId === selectedPhoto.id}
                    onClick={() => handleDeletePhotoFromAlbum(selectedPhoto)}
                  >
                    {deletingPhotoId === selectedPhoto.id ? 'Removing...' : 'Remove file from trip'}
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      <footer>
        <span>yaadein ✳ · A home for your memories.</span>
        <span>یادیں — moments worth keeping</span>
      </footer>
    </main>
  )
}

export default App
