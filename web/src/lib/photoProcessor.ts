import exifr from 'exifr'

export interface PreparedPhoto {
  photoId: string
  file: File
  fileName: string
  thumbB64: string
  takenAt: string | null
  lat: number | null
  lng: number | null
  hash: string
}

export interface TripCluster {
  id: string
  suggestedName: string
  startDate: string
  endDate: string
  files: File[]
  previews: string[]
  hasGps: boolean
}

function makePhotoId(file: File): string {
  const clean = file.name.replace(/[^a-zA-Z0-9]/g, '').slice(0, 12) || 'photo'
  const rand = Math.random().toString(36).slice(2, 8)
  return `${clean}_${file.size}_${rand}`
}

async function readExif(file: File): Promise<{ takenAt: string | null; lat: number | null; lng: number | null }> {
  try {
    const data = await exifr.parse(file, {
      pick: ['DateTimeOriginal', 'CreateDate', 'ModifyDate', 'latitude', 'longitude'],
      gps: true,
    })
    const dt: Date | undefined = data?.DateTimeOriginal || data?.CreateDate || data?.ModifyDate
    const takenAt = dt instanceof Date && !Number.isNaN(dt.getTime())
      ? dt.toISOString()
      : new Date(file.lastModified).toISOString()
    const lat = typeof data?.latitude === 'number' ? Number(data.latitude.toFixed(5)) : null
    const lng = typeof data?.longitude === 'number' ? Number(data.longitude.toFixed(5)) : null
    return { takenAt, lat, lng }
  } catch {
    return {
      takenAt: new Date(file.lastModified).toISOString(),
      lat: null,
      lng: null,
    }
  }
}

const IMAGE_EXT_RE = /\.(jpe?g|png|webp|gif|bmp|avif|tiff?)$/i

export function isSupportedImageFile(file: File): boolean {
  if (file.type && file.type.startsWith('image/')) {
    // Browsers on Windows/Linux generally cannot decode HEIC/HEIF in <img>
    if (file.type === 'image/heic' || file.type === 'image/heif') return false
    return true
  }
  return IMAGE_EXT_RE.test(file.name)
}

function loadImageElement(file: File): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const img = new Image()
    img.onload = () => {
      URL.revokeObjectURL(url)
      resolve(img)
    }
    img.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error(`Could not decode "${file.name}". Supported formats: JPG, PNG, WebP.`))
    }
    img.src = url
  })
}

function computeCanvasDHash(img: HTMLImageElement): string {
  const canvas = document.createElement('canvas')
  canvas.width = 9
  canvas.height = 8
  const ctx = canvas.getContext('2d')
  if (!ctx) return '0000000000000000'
  ctx.drawImage(img, 0, 0, 9, 8)
  const { data } = ctx.getImageData(0, 0, 9, 8)
  let hex = ''
  let nibble = 0
  let bitCount = 0

  for (let row = 0; row < 8; row++) {
    for (let col = 0; col < 8; col++) {
      const i1 = (row * 9 + col) * 4
      const i2 = (row * 9 + col + 1) * 4
      const l1 = 0.299 * data[i1] + 0.587 * data[i1 + 1] + 0.114 * data[i1 + 2]
      const l2 = 0.299 * data[i2] + 0.587 * data[i2 + 1] + 0.114 * data[i2 + 2]
      nibble = (nibble << 1) | (l1 > l2 ? 1 : 0)
      bitCount++
      if (bitCount === 4) {
        hex += nibble.toString(16)
        nibble = 0
        bitCount = 0
      }
    }
  }
  return hex.padStart(16, '0')
}

function render768ThumbnailB64(img: HTMLImageElement): string {
  const natW = img.naturalWidth || img.width
  const natH = img.naturalHeight || img.height
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('Canvas 2D context unavailable')

  for (const maxDim of [768, 640, 512, 384]) {
    const scale = Math.min(1, maxDim / Math.max(natW, natH))
    const w = Math.max(1, Math.round(natW * scale))
    const h = Math.max(1, Math.round(natH * scale))
    canvas.width = w
    canvas.height = h
    ctx.clearRect(0, 0, w, h)
    ctx.drawImage(img, 0, 0, w, h)

    for (let quality = 0.82; quality >= 0.44; quality -= 0.1) {
      const dataUrl = canvas.toDataURL('image/jpeg', quality)
      const b64 = dataUrl.split(',')[1] || ''
      if (b64.length <= 325000) {
        return b64
      }
    }
  }

  return (canvas.toDataURL('image/jpeg', 0.4).split(',')[1] || '').slice(0, 349000)
}

export async function preparePhotoForUpload(file: File): Promise<PreparedPhoto> {
  const [exif, img] = await Promise.all([readExif(file), loadImageElement(file)])
  const thumbB64 = render768ThumbnailB64(img)
  const hash = computeCanvasDHash(img)

  return {
    photoId: makePhotoId(file),
    file,
    fileName: file.name,
    thumbB64,
    takenAt: exif.takenAt,
    lat: exif.lat,
    lng: exif.lng,
    hash,
  }
}

export async function clusterPhotosByTrip(files: File[]): Promise<TripCluster[]> {
  const parsed = await Promise.all(
    files.map(async (file) => {
      const exif = await readExif(file)
      const ms = exif.takenAt ? Date.parse(exif.takenAt) : file.lastModified
      return {
        file,
        ms: Number.isNaN(ms) ? file.lastModified : ms,
        hasGps: exif.lat !== null && exif.lng !== null,
      }
    }),
  )

  parsed.sort((a, b) => a.ms - b.ms)
  const THREE_DAYS_MS = 3 * 24 * 3600 * 1000
  const groups: typeof parsed[] = []

  for (const item of parsed) {
    const lastGroup = groups[groups.length - 1]
    if (!lastGroup || item.ms - lastGroup[lastGroup.length - 1].ms > THREE_DAYS_MS) {
      groups.push([item])
    } else {
      lastGroup.push(item)
    }
  }

  return groups
    .map((group, idx) => {
      const start = new Date(group[0].ms)
      const end = new Date(group[group.length - 1].ms)
      const fmt = (d: Date) =>
        d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
      const startIso = start.toISOString().slice(0, 10)
      const endIso = end.toISOString().slice(0, 10)
      const rangeLabel = startIso === endIso ? fmt(start) : `${fmt(start)} – ${fmt(end)}`
      return {
        id: `cluster_${idx + 1}`,
        suggestedName: `Trip Memories (${rangeLabel})`,
        startDate: startIso,
        endDate: endIso,
        files: group.map((g) => g.file),
        previews: group.slice(0, 4).map((g) => URL.createObjectURL(g.file)),
        hasGps: group.some((g) => g.hasGps),
      }
    })
    .reverse()
}
