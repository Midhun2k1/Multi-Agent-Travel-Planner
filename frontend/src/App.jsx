import { useRef, useState } from 'react'
import AgentScreen from './AgentScreen.jsx'
import TripOptions, { EMPTY_OPTIONS, buildPrompt } from './TripOptions.jsx'

const EXAMPLES = [
  'Plan a 4-day trip from Mumbai to Singapore for two people. Avoid red-eye flights. I like food and city views. Hotel budget under ₹45,000.',
  'Plan a 3-day trip from Delhi to Dubai for one person. I like culture and shopping.',
  'Plan a 5-day trip from Bengaluru to Bangkok for two people. I like food and temples.',
]

const rupees = (amount) => (amount == null ? 'Not available' : `₹${amount.toLocaleString('en-IN')}`)

// The server sends one JSON object per line while the agents work.
async function* readEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) return
    const lines = (buffer + value).split('\n')
    buffer = lines.pop() // The last line may not be complete yet.
    for (const line of lines) yield JSON.parse(line)
  }
}

export default function App() {
  const [useOptions, setUseOptions] = useState(false)
  const [request, setRequest] = useState('')
  const [options, setOptions] = useState(EMPTY_OPTIONS)
  const [plan, setPlan] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [cancelled, setCancelled] = useState(false)
  const [steps, setSteps] = useState([])
  const [runId, setRunId] = useState(0) // 0 until the first plan starts
  const controllerRef = useRef(null)

  async function handleSubmit(event) {
    event.preventDefault()
    const prompt = useOptions ? buildPrompt(options) : request.trim()
    const controller = new AbortController()
    controllerRef.current = controller
    setLoading(true)
    setCancelled(false)
    setSteps([])
    setRunId((id) => id + 1)
    setError('')
    setPlan(null)
    try {
      const response = await fetch('/api/plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ request: prompt }),
        signal: controller.signal,
      })
      if (!response.ok) throw new Error('Could not create the plan. Is the Python server running?')

      let finished = false
      for await (const event of readEvents(response)) {
        if (event.type === 'step') setSteps((previous) => [...previous, event])
        if (event.type === 'error') throw new Error(event.detail)
        if (event.type === 'plan') {
          setPlan(event.plan)
          finished = true
        }
      }
      if (!finished) throw new Error('The connection closed before the plan was ready. Please try again.')
    } catch (err) {
      if (controller.signal.aborted) return setCancelled(true)
      setError(err instanceof TypeError ? 'Could not reach the Python server. Is it running?' : err.message)
    } finally {
      setLoading(false)
    }
  }

  const status = loading ? 'working' : cancelled ? 'cancelled' : error ? 'error' : 'done'

  return (
    <main className={runId ? 'with-screen' : ''}>
      <div className="ask">
        <h1>Where do you want to go?</h1>

        <div className="modes">
          <button type="button" aria-pressed={!useOptions} onClick={() => setUseOptions(false)}>Describe trip</button>
          <button type="button" aria-pressed={useOptions} onClick={() => setUseOptions(true)}>Choose options</button>
        </div>

        <form onSubmit={handleSubmit}>
          {useOptions ? (
            <TripOptions options={options} onChange={setOptions} />
          ) : (
            <>
              <label htmlFor="request">Describe your trip: cities, dates, days, people, budget and what you like.</label>
              <textarea
                id="request"
                rows="4"
                minLength="5"
                maxLength="1000"
                required
                value={request}
                onChange={(event) => setRequest(event.target.value)}
                placeholder="Plan a 4-day trip from Mumbai to Singapore for two people, leaving 15 March 2027…"
              />
            </>
          )}
          <div className="actions">
            <button type="submit" disabled={loading || (!useOptions && request.trim().length < 5)}>
              {loading ? 'Planning…' : 'Plan my trip'}
            </button>
            {loading && (
              <button type="button" className="cancel" onClick={() => controllerRef.current?.abort()}>Cancel</button>
            )}
          </div>
        </form>

        {error && <p className="notice error" role="alert">{error}</p>}

        {!useOptions && !plan && !loading && (
          <section className="examples">
            <p>Or try an example:</p>
            {EXAMPLES.map((example) => (
              <button key={example} type="button" onClick={() => setRequest(example)}>{example}</button>
            ))}
          </section>
        )}

        <div role="status">
          {loading && <p className="loading">Searching flights, hotels and places. This usually takes about half a minute.</p>}
          {cancelled && <p className="loading">Planning cancelled. You can change your trip and try again.</p>}
        </div>
      </div>

      {runId > 0 && <AgentScreen key={runId} steps={steps} status={status} />}
      {plan && <Plan plan={plan} />}
    </main>
  )
}

function Plan({ plan }) {
  const { trip, flight, hotel, days, costs, warnings, assumptions } = plan
  const facts = [
    trip.departure_date && `Leaving ${trip.departure_date}`,
    trip.days && `${trip.days} days`,
    `${trip.travellers} ${trip.travellers === 1 ? 'traveller' : 'travellers'}`,
  ].filter(Boolean)

  return (
    <article>
      <h2>{trip.origin || 'Unknown'} to {trip.destination || 'Unknown'}</h2>
      <p className="muted">{facts.join(' · ')}</p>

      {plan.is_sample && <p className="notice">Offline mode: these are sample results, not real prices.</p>}
      {warnings.map((warning) => <p className="notice" key={warning}>{warning}</p>)}

      <div className="cards">
        <section className="card">
          <h3>Flight</h3>
          {flight ? (
            <>
              <p className="name">{flight.airline} {flight.flight_id}</p>
              <p>{flight.depart_time} → {flight.arrive_time}</p>
              <p className="muted">
                {flight.stops === 0 ? 'Direct' : `${flight.stops} stop${flight.stops > 1 ? 's' : ''}`} · {flight.duration_hours} hours
              </p>
              <p className="price">{rupees(costs.flight)}</p>
              {flight.return_date && <p className="muted">Round trip for everyone. Return on {flight.return_date}; pick the return flight when booking.</p>}
              {flight.search_url && <a href={flight.search_url} target="_blank" rel="noreferrer">View on Google Flights</a>}
            </>
          ) : <p>No flight found.</p>}
        </section>

        <section className="card">
          <h3>Hotel</h3>
          {hotel ? (
            <>
              <p className="name">{hotel.name}</p>
              {hotel.rating && <p>Rated {hotel.rating} out of 5</p>}
              <p className="muted">{rupees(hotel.price_per_night_inr)} per night · {hotel.nights} {hotel.nights === 1 ? 'night' : 'nights'}</p>
              <p className="price">{rupees(costs.hotel)}</p>
              {/^https?:/.test(hotel.link || '') && <a href={hotel.link} target="_blank" rel="noreferrer">View hotel website</a>}
            </>
          ) : <p>No hotel found.</p>}
        </section>
      </div>

      <p className="total">
        <span>Flight and hotel total</span>
        <strong>{rupees(costs.total)}</strong>
      </p>
      <p className="muted">Food, activities and local travel are not included.</p>

      <h2>Day by day</h2>
      {days.length === 0 && <p>No daily plan was created.</p>}
      {days.map((day) => (
        <section className="day" key={day.title}>
          <h3>{day.title} {day.subtitle && <span className="muted">{day.subtitle}</span>}</h3>
          {day.activities.length === 0 && <p className="muted">Nothing planned. Keep this day for travel.</p>}
          <ul>
            {day.activities.map((activity, index) => (
              <li key={index}>
                <span className="name">{activity.name}</span>
                {(activity.time || activity.rating) && (
                  <span className="muted"> {[activity.time, activity.rating && `rated ${activity.rating}`].filter(Boolean).join(' · ')}</span>
                )}
                {activity.notes && <p>{activity.notes}</p>}
                {activity.area && <p className="muted">{activity.area}</p>}
              </li>
            ))}
          </ul>
        </section>
      ))}

      {assumptions.length > 0 && (
        <>
          <h2>Assumptions</h2>
          <ul>{assumptions.map((text) => <li key={text}>{text}</li>)}</ul>
        </>
      )}
    </article>
  )
}
