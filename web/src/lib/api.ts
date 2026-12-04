import { ensureAuth } from './firebase'

export const API_BASE_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8080').replace(/\/+$/, '')

export interface TripSummary {
  id: string
  tripId: string
  name: string
  startDate?: string | null
  endDate?: string | null
  ownerUid: string
  joinCode: string
  status: 'uploading' | 'processing' | 'ready' | 'error'
  summary?: string | null
  summaryUr?: string | null
  coverPhotoId?: string | null
  coverThumbB64?: string | null
  highlightPhotoIds?: string[]
  photoCount?: number
  createdAt?: string | null
}

export interface TripMember {
  id: string
  name: string
  joinedAt?: string | null
  photoCount: number
}

export interface PhotoFlags {
  sensitive: boolean
  sensitiveType?: 'id_card' | 'passport' | 'receipt' | 'screenshot' | 'none' | null
  duplicateOf?: string | null
  duplicateReason?: string | null
  hidden: boolean
}

export interface TripPhoto {
  id: string
  uploaderUid: string
  thumbB64?: string | null
  storagePath?: string | null
  thumbPath?: string | null
  fileName?: string | null
  takenAt?: string | null
  lat?: number | null
  lng?: number | null
  hash?: string | null
  tags: string[]
  scene?: string | null
  peopleCount?: number
  isBlurry?: boolean
  captionEn?: string | null
  captionUr?: string | null
  captionUrScript?: string | null
  altText?: string | null
  quality?: number | null
  flags: PhotoFlags
  chapterId?: string | null
  reviewStatus: 'none' | 'pending' | 'approved' | 'restored'
  createdAt?: string | null
}

export interface TripChapter {
  id: string
  title: string
  titleUr?: string
  summary?: string
  order: number
  startAt?: string | null
  endAt?: string | null
  photoIds: string[]
}

export interface AgentLogEntry {
  id: string
  agent: string
  message: string
  ts?: string | null
}

export interface TripDetailResponse {
  trip: TripSummary
  members: TripMember[]
  photos: TripPhoto[]
  chapters: TripChapter[]
  agentLog: AgentLogEntry[]
  viewerUid: string
  isOwner: boolean
}

export interface ProfilePhotoItem extends TripPhoto {
  tripId: string
  tripName: string
  joinCode: string
  isTripOwner: boolean
}

export interface MyPhotosResponse {
  uid: string
  tripsCount: number
  totalPhotos: number
  heldCount: number
  photos: ProfilePhotoItem[]
}

export interface NudgeItem {
  uid: string
  name: string
  photoCount: number
  messageEn: string
  messageRomanUr: string
  messageUr: string
  whatsappUrlRomanUr: string
  whatsappUrlEn: string
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const { uid, token } = await ensureAuth()
  const headers = new Headers(init.headers)
  if (!headers.has('Content-Type') && !(init.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  } else {
    headers.set('X-Dev-Uid', uid)
  }

  const resp = await fetch(`${API_BASE_URL}${path}`, { ...init, headers })
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`
    try {
      const data = await resp.json()
      if (data?.detail) detail = String(data.detail)
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail)
  }
  return resp.json() as Promise<T>
}

export const api = {
  health: () => fetch(`${API_BASE_URL}/health`).then((r) => r.json()),

  listTrips: () => apiFetch<{ trips: TripSummary[] }>('/trips'),

  createTrip: (payload: { name: string; ownerName: string; startDate?: string; endDate?: string }) =>
    apiFetch<{ tripId: string; joinCode: string }>('/trips', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  joinTripByCode: (payload: { joinCode: string; name: string }) =>
    apiFetch<{ tripId: string; name: string }>('/trips/join', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  joinTripById: (tripId: string, payload: { joinCode: string; name: string }) =>
    apiFetch<{ tripId: string; name: string }>(`/trips/${tripId}/join`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getTripDetail: (tripId: string) => apiFetch<TripDetailResponse>(`/trips/${tripId}`),

  registerPhoto: (
    tripId: string,
    payload: {
      photoId: string
      thumbB64: string
      takenAt?: string | null
      lat?: number | null
      lng?: number | null
      hash?: string | null
      fileName?: string
    },
  ) =>
    apiFetch<{ ok: boolean; duplicate?: boolean; heldForReview?: boolean; sensitiveType?: string | null }>(
      `/trips/${tripId}/photos/register`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),

  getMyPhotos: () => apiFetch<MyPhotosResponse>('/me/photos'),

  deletePhoto: (tripId: string, photoId: string) =>
    apiFetch<{ ok: boolean; photoId: string; tripId: string }>(`/trips/${tripId}/photos/${photoId}`, {
      method: 'DELETE',
    }),

  processTrip: (tripId: string, sync = false, force = false) => {
    const params = new URLSearchParams()
    if (sync) params.set('sync', 'true')
    if (force) params.set('force', 'true')
    const qs = params.toString()
    return apiFetch<{ status: string }>(`/trips/${tripId}/process${qs ? `?${qs}` : ''}`, {
      method: 'POST',
    })
  },

  reviewPhoto: (tripId: string, photoId: string, action: 'approve' | 'restore' | 'hide') =>
    apiFetch<{ ok: boolean }>(`/trips/${tripId}/review`, {
      method: 'POST',
      body: JSON.stringify({ photoId, action }),
    }),

  askAlbum: (tripId: string, question: string) =>
    apiFetch<{ answer: string; photoIds: string[] }>(`/trips/${tripId}/ask`, {
      method: 'POST',
      body: JSON.stringify({ question }),
    }),

  generateNudges: (tripId: string, joinUrl: string) =>
    apiFetch<{ nudges: NudgeItem[] }>(`/trips/${tripId}/nudges`, {
      method: 'POST',
      body: JSON.stringify({ joinUrl }),
    }),

  deleteTrip: (tripId: string) =>
    apiFetch<{ ok: boolean }>(`/trips/${tripId}`, { method: 'DELETE' }),

  downloadExport: async (tripId: string, fileName: string) => {
    const { uid, token } = await ensureAuth()
    const headers = new Headers()
    if (token) headers.set('Authorization', `Bearer ${token}`)
    else headers.set('X-Dev-Uid', uid)

    const resp = await fetch(`${API_BASE_URL}/trips/${tripId}/export`, { headers })
    if (!resp.ok) throw new Error(`Export failed (${resp.status})`)
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${fileName.replace(/[^a-z0-9-_]+/gi, '-') || 'yaadein-album'}.zip`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
}
