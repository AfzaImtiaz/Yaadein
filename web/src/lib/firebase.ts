import { initializeApp, type FirebaseApp } from 'firebase/app'
import { getAuth, signInAnonymously, type Auth, type User } from 'firebase/auth'

const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY || '',
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN || 'yaadein-gdg-ad475.firebaseapp.com',
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID || 'yaadein-gdg-ad475',
  storageBucket: import.meta.env.VITE_FIREBASE_STORAGE_BUCKET || '',
  messagingSenderId: import.meta.env.VITE_FIREBASE_MESSAGING_SENDER_ID || '',
  appId: import.meta.env.VITE_FIREBASE_APP_ID || '',
}

export const isFirebaseConfigured = Boolean(firebaseConfig.apiKey)

let app: FirebaseApp | null = null
let auth: Auth | null = null

if (isFirebaseConfigured) {
  app = initializeApp(firebaseConfig)
  auth = getAuth(app)
}

function getOrCreateDevUid(): string {
  const key = 'yaadein_dev_uid'
  let uid = localStorage.getItem(key)
  if (!uid) {
    uid = `dev_${Math.random().toString(36).slice(2, 10)}`
    localStorage.setItem(key, uid)
  }
  return uid
}

let cachedUserPromise: Promise<User | null> | null = null

export async function ensureAuth(): Promise<{ uid: string; token: string | null; isDevFallback: boolean }> {
  if (!auth) {
    return { uid: getOrCreateDevUid(), token: null, isDevFallback: true }
  }

  if (auth.currentUser) {
    const token = await auth.currentUser.getIdToken()
    return { uid: auth.currentUser.uid, token, isDevFallback: false }
  }

  if (!cachedUserPromise) {
    cachedUserPromise = signInAnonymously(auth)
      .then((cred) => cred.user)
      .catch((err) => {
        cachedUserPromise = null
        throw err
      })
  }

  const user = await cachedUserPromise
  if (!user) {
    return { uid: getOrCreateDevUid(), token: null, isDevFallback: true }
  }
  const token = await user.getIdToken()
  return { uid: user.uid, token, isDevFallback: false }
}
