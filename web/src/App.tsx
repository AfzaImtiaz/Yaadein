 
import { useState } from 'react'
import './App.css'

type Screen = 'home' | 'create' | 'join' | 'album'

function App() {
  const [screen, setScreen] = useState<Screen>('home')
  const [tripName, setTripName] = useState('')
  const [tripCode, setTripCode] = useState('')
  const [message, setMessage] = useState('')

  const trips = [
    {
      name: 'Northern escapes',
      location: 'Hunza, Pakistan',
      date: 'October 2026',
      image: 'photo-1470770841072-f978cf4d019e',
      photos: 48,
    },
    {
      name: 'Days by the sea',
      location: 'Somewhere by the coast',
      date: 'August 2026',
      image: 'photo-1518837695005-2083093ee35b',
      photos: 32,
    },
    {
      name: 'Little city adventures',
      location: 'Old streets & cafés',
      date: 'June 2026',
      image: 'photo-1519608487953-e999c86e7455',
      photos: 26,
    },
  ]

  function handleCreate(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setMessage(`"${tripName}" is ready for backend integration.`)
  }

  function handleJoin(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setMessage(`Join request for ${tripCode} is ready for backend integration.`)
  }

  return (
    <main className="app">
      <nav className="navbar">
        <button className="logo" onClick={() => { setScreen('home'); setMessage('') }}>
          yaadein<span>✳</span>
        </button>
        <div className="nav-links">
          <button onClick={() => setScreen('home')}>My memories</button>
          <button onClick={() => setScreen('create')}>Create album</button>
        </div>
        <button className="avatar">M</button>
      </nav>

      {screen === 'home' && (
        <>
          <section className="hero">
            <div className="hero-copy">
              <span className="eyebrow">YOUR SHARED TRAVEL JOURNAL</span>
              <h1>Life happens.<br /><em>Keep the moments.</em></h1>
              <p>
                All the photos, little stories and people that made
                a trip worth remembering — together in one place.
              </p>
              <div className="hero-actions">
                <button className="primary-btn" onClick={() => { setScreen('create'); setMessage('') }}>
                  Start a memory album <span>↗</span>
                </button>
                <button className="text-btn" onClick={() => { setScreen('join'); setMessage('') }}>
                  I have an invite code →
                </button>
              </div>
              <div className="tiny-note">Made for trips, friends & everything in between.</div>
            </div>

            <div className="photo-collage">
              <div className="photo photo-one">
                <img src="https://images.unsplash.com/photo-1470770841072-f978cf4d019e?w=900" alt="Mountain lake" />
              </div>
              <div className="photo photo-two">
                <img src="https://images.unsplash.com/photo-1500530855697-b586d89ba3ee?w=600" alt="Travel landscape" />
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
              <button className="view-all" onClick={() => setScreen('album')}>Explore memories ↗</button>
            </div>

            <div className="trip-grid">
              {trips.map((trip, index) => (
                <button className="trip-card" key={trip.name} onClick={() => setScreen('album')}>
                  <div className="trip-image">
                    <img src={`https://images.unsplash.com/${trip.image}?w=700`} alt={trip.name} />
                    <span className="trip-number">0{index + 1}</span>
                  </div>
                  <div className="trip-info">
                    <div>
                      <h3>{trip.name}</h3>
                      <p>{trip.location} · {trip.date}</p>
                    </div>
                    <span className="photo-count">{trip.photos} photos</span>
                  </div>
                </button>
              ))}
            </div>
          </section>

          <section className="invite-strip">
            <div>
              <span className="eyebrow">BETTER WHEN SHARED</span>
              <h2>Your friends took photos too.</h2>
              <p>Bring everyone's memories into one album.</p>
            </div>
            <button className="light-btn" onClick={() => { setScreen('join'); setMessage('') }}>
              Join a trip →
            </button>
          </section>
        </>
      )}

      {(screen === 'create' || screen === 'join') && (
        <section className="form-page">
          <button className="back-btn" onClick={() => { setScreen('home'); setMessage('') }}>← Back to memories</button>
          <div className="form-card">
            <span className="eyebrow">{screen === 'create' ? 'A NEW ADVENTURE' : 'YOU HAVE AN INVITATION'}</span>
            <h1>{screen === 'create' ? <>Let's make<br /><em>some memories.</em></> : <>Come on in.<br /><em>You're invited.</em></>}</h1>
            <p>{screen === 'create' ? 'Give your trip a name. You can invite everyone after.' : 'Enter the invite code shared by your travel group.'}</p>

            {screen === 'create' ? (
              <form onSubmit={handleCreate}>
                <label htmlFor="tripName">What should we call this trip?</label>
                <input id="tripName" value={tripName} onChange={e => setTripName(e.target.value)} placeholder="e.g. Our Hunza adventure" required />
                <button className="primary-btn full-btn" type="submit">Create my album ↗</button>
              </form>
            ) : (
              <form onSubmit={handleJoin}>
                <label htmlFor="tripCode">Your invitation code</label>
                <input id="tripCode" value={tripCode} onChange={e => setTripCode(e.target.value)} placeholder="Enter your trip code" required />
                <button className="primary-btn full-btn" type="submit">Join the album ↗</button>
              </form>
            )}

            {message && <p className="form-message">{message}</p>}
            <p className="form-footnote">This is a frontend preview. Trip creation and joining will work once connected to the team backend.</p>
          </div>
        </section>
      )}

      {screen === 'album' && (
        <section className="form-page">
          <button className="back-btn" onClick={() => setScreen('home')}>← Back to memories</button>
          <div className="album-preview">
            <span className="eyebrow">A LITTLE PREVIEW</span>
            <h1>Your memories<br /><em>belong here.</em></h1>
            <p>The real shared album, photo uploads and AI-generated chapters will appear here once we connect the backend.</p>
            <button className="primary-btn" onClick={() => setScreen('create')}>Start your own album ↗</button>
          </div>
        </section>
      )}

      <footer>
        <span>yaadein ✳ · A home for your memories.</span>
        <span>یادیں — moments worth keeping</span>
      </footer>
    </main>
  )
}

export default App
