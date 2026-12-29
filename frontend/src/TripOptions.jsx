import PlaceInput from './PlaceInput.jsx'

export const EMPTY_OPTIONS = {
  from: '', to: '', date: '', days: '4', travellers: '2', hotelBudget: '', interests: '', avoidRedEye: false,
}

// Turns the filled-in fields into the same kind of sentence a user would type.
export function buildPrompt({ from, to, date, days, travellers, hotelBudget, interests, avoidRedEye }) {
  const people = Number(travellers) === 1 ? '1 person' : `${travellers} people`
  const sentences = [`Plan a ${days}-day trip from ${from.trim()} to ${to.trim()} for ${people}, leaving on ${date}.`]
  if (hotelBudget) {
    sentences.push(`Keep the total hotel budget under ₹${Number(hotelBudget).toLocaleString('en-IN')}.`)
  }
  if (interests.trim()) sentences.push(`I like ${interests.trim()}.`)
  if (avoidRedEye) sentences.push('Avoid red-eye flights.')
  return sentences.join(' ')
}

export default function TripOptions({ options, onChange }) {
  const today = new Date().toLocaleDateString('en-CA') // YYYY-MM-DD in local time
  const isReady = options.from.trim() && options.to.trim() && options.date && options.days && options.travellers

  const field = (name) => ({
    id: name,
    value: options[name],
    onChange: (event) => onChange({ ...options, [name]: event.target.value }),
  })

  return (
    <>
      <div className="fields">
        <PlaceInput
          id="from" label="From" placeholder="Mumbai"
          value={options.from} onChange={(from) => onChange({ ...options, from })}
        />
        <PlaceInput
          id="to" label="To" placeholder="Singapore"
          value={options.to} onChange={(to) => onChange({ ...options, to })}
        />
        <label>Leaving on
          <input {...field('date')} type="date" required min={today} />
        </label>
        <label>Number of days
          <input {...field('days')} type="number" required min="1" max="30" />
        </label>
        <label>Travellers
          <input {...field('travellers')} type="number" required min="1" max="9" />
        </label>
        <label>Total hotel budget in ₹ (optional)
          <input {...field('hotelBudget')} type="number" min="1" placeholder="45000" />
        </label>
        <label className="wide">What do you like? (optional)
          <input {...field('interests')} maxLength="200" placeholder="food, culture, city views" />
        </label>
        <label className="wide checkbox">
          <input
            type="checkbox"
            checked={options.avoidRedEye}
            onChange={(event) => onChange({ ...options, avoidRedEye: event.target.checked })}
          />
          Avoid red-eye (overnight) flights
        </label>
      </div>
      {/* <p className="muted">
        City suggestions by <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Open-Meteo</a>
      </p> */}
      {isReady && <p className="muted">Your request: {buildPrompt(options)}</p>}
    </>
  )
}
