import { useEffect, useRef, useState } from 'react'
import { MIN_LETTERS, searchPlaces } from './places.js'

const TYPING_PAUSE_MS = 300 // Search after the user pauses, not on every letter.

export default function PlaceInput({ id, label, value, onChange, placeholder }) {
  const [places, setPlaces] = useState([])
  const [message, setMessage] = useState('')
  const [isOpen, setIsOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const timer = useRef()
  const controller = useRef()

  function stopSearch() {
    clearTimeout(timer.current)
    controller.current?.abort()
  }
  useEffect(() => stopSearch, [])

  function close() {
    stopSearch()
    setIsOpen(false)
    setActive(-1)
  }

  function handleType(text) {
    onChange(text)
    stopSearch()
    setPlaces([])
    setActive(-1)
    const query = text.trim()
    if (query.length < MIN_LETTERS) return setIsOpen(false)

    setMessage('Searching…')
    setIsOpen(true)
    const search = new AbortController()
    controller.current = search
    timer.current = setTimeout(async () => {
      try {
        const found = await searchPlaces(query, search.signal)
        if (search.signal.aborted) return
        setPlaces(found)
        setMessage(found.length ? '' : 'No matching city found. You can still use what you typed.')
      } catch {
        if (!search.signal.aborted) setMessage('Suggestions are not available. You can still use what you typed.')
      }
    }, TYPING_PAUSE_MS)
  }

  function choose(place) {
    onChange(place.value)
    close()
  }

  function handleKeyDown(event) {
    if (event.key === 'Escape') return close()
    if (!isOpen || places.length === 0) return
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const step = event.key === 'ArrowDown' ? 1 : -1
      setActive(active === -1 && step === -1 ? places.length - 1 : (active + step + places.length) % places.length)
    } else if (event.key === 'Enter' && active >= 0) {
      event.preventDefault() // Pick the place instead of submitting the form.
      choose(places[active])
    }
  }

  return (
    <div className="place">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        value={value}
        onChange={(event) => handleType(event.target.value)}
        onKeyDown={handleKeyDown}
        onBlur={close}
        placeholder={placeholder}
        required
        maxLength="100"
        pattern=".*\S.*"
        title="Enter a city"
        autoComplete="off"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={isOpen && places.length > 0}
        aria-controls={`${id}-list`}
        aria-activedescendant={active >= 0 ? `${id}-${active}` : undefined}
      />
      <div className="suggestions" hidden={!isOpen}>
        <p role="status">{message}</p>
        <ul id={`${id}-list`} role="listbox" aria-label={`${label} suggestions`}>
          {places.map((place, index) => (
            <li
              key={place.value}
              id={`${id}-${index}`}
              role="option"
              aria-selected={index === active}
              onMouseEnter={() => setActive(index)}
              onMouseDown={(event) => event.preventDefault() /* Keep focus until the click is done. */}
              onClick={() => choose(place)}
            >
              {place.name} <span className="muted">{place.region}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
