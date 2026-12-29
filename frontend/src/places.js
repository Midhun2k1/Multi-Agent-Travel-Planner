// Live city suggestions from Open-Meteo: free for non-commercial use, no API key.
// Docs: https://open-meteo.com/en/docs/geocoding-api
const API_URL = 'https://geocoding-api.open-meteo.com/v1/search'
const MAX_SUGGESTIONS = 6
const MIN_POPULATION = 5000 // Leaves out tiny villages.

export const MIN_LETTERS = 3 // The API only matches the start of a name from 3 letters.

// Common names the API does not find: regions, and older city names.
const EXTRA_PLACES = [
  { name: 'Goa', region: 'India' },
  { name: 'Bali', region: 'Indonesia' },
  { name: 'Malé', region: 'Maldives', alias: 'Maldives' },
  { name: 'Bengaluru', region: 'India', alias: 'Bangalore' },
  { name: 'Mumbai', region: 'India', alias: 'Bombay' },
  { name: 'Kolkata', region: 'India', alias: 'Calcutta' },
  { name: 'Chennai', region: 'India', alias: 'Madras' },
  { name: 'Kochi', region: 'India', alias: 'Cochin' },
  { name: 'Thiruvananthapuram', region: 'India', alias: 'Trivandrum' },
  { name: 'Srinagar', region: 'India', alias: 'Kashmir' },
  { name: 'Leh', region: 'India', alias: 'Ladakh' },
]

function findExtraPlaces(text) {
  const start = text.toLowerCase()
  return EXTRA_PLACES
    .filter(({ name, alias }) => (alias || name).toLowerCase().startsWith(start))
    .map(({ name, region, alias }) => ({
      value: `${name}, ${region}`, name, region: alias ? `${region} (${alias})` : region,
    }))
}

export async function searchPlaces(text, signal) {
  const suggestions = new Map(findExtraPlaces(text).map((place) => [place.value, place]))
  const query = new URLSearchParams({ name: text, count: 100, language: 'en' })
  const response = await fetch(`${API_URL}?${query}`, { signal })
  if (!response.ok) throw new Error('Place search failed')
  const { results = [] } = await response.json()

  // Codes starting with PPL are towns and cities; PPLX is only part of a city.
  const cities = results
    .filter((city) => city.country && city.population >= MIN_POPULATION)
    .filter((city) => city.feature_code.startsWith('PPL') && city.feature_code !== 'PPLX')
    .sort((a, b) => b.population - a.population)

  for (const { name, admin1, country } of cities) {
    if (suggestions.size >= MAX_SUGGESTIONS) break
    const label = name === country ? name : `${name}, ${country}`
    const detailed = admin1 && admin1 !== name ? `${name}, ${admin1}, ${country}` : label
    // Two places can share a name and country, so add the state to the smaller one.
    const value = suggestions.has(label) ? detailed : label
    if (!suggestions.has(value)) suggestions.set(value, { value, name, region: detailed.slice(name.length + 2) })
  }
  return [...suggestions.values()]
}
