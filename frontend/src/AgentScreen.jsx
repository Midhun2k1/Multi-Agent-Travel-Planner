import { useEffect, useRef, useState } from 'react'

const JOKE_SECONDS = 4

const AGENTS = {
  manager: {
    name: 'Manager',
    prop: '📋',
    jokes: ['Holding a meeting that could have been an email…', 'Delegating. My favourite hobby.', 'Looking busy in front of the critic…'],
  },
  flight: {
    name: 'Flight agent',
    prop: '✈️',
    jokes: ['Flapping my arms to test the route…', 'Practising my "cabin crew, doors please" voice…', 'Asking the pilot for a window seat…'],
  },
  hotel: {
    name: 'Hotel agent',
    prop: '🛎️',
    jokes: ['Bouncing on every mattress…', 'Counting the tiny shampoo bottles…', 'Checking that the pool is wet…'],
  },
  activities: {
    name: 'Activity agent',
    prop: '🎡',
    jokes: ['Eating street food. For research.', 'Taking 47 photos of the same tower…', 'Haggling over a fridge magnet…'],
  },
  critic: {
    name: 'Critic',
    prop: '🧐',
    jokes: ['Sharpening my red pen…', 'Judging this plan. Silently. For now.', 'Two stars. Needs more snacks.'],
  },
}

const ENDINGS = {
  done: { prop: '🎉', line: 'Done! I packed your bags. Emotionally.' },
  cancelled: { prop: '🛑', line: 'Fine. I was only halfway through the buffet.' },
  error: { prop: '🔥', line: 'I tripped over a suitcase. Please try again.' },
}

const MARKS = { start: '$', trace: '·', result: '✓', warning: '!' }

// status is 'working', 'done', 'cancelled' or 'error'.
export default function AgentScreen({ steps, status }) {
  const [seconds, setSeconds] = useState(0)
  const logRef = useRef(null)
  const isWorking = status === 'working'

  useEffect(() => {
    if (!isWorking) return
    const startedAt = Date.now()
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - startedAt) / 1000)), 1000)
    return () => clearInterval(timer)
  }, [isWorking])

  useEffect(() => {
    logRef.current.scrollTop = logRef.current.scrollHeight
  }, [steps, status])

  // Several agents can work at once, so take turns showing the ones that have not finished.
  const working = new Set()
  for (const { agent, kind } of steps) {
    if (kind === 'start') working.add(agent)
    if (kind === 'result') working.delete(agent)
  }
  const turn = Math.floor(seconds / JOKE_SECONDS)
  const agent = AGENTS[[...working][turn % working.size]] || AGENTS.manager
  const joke = agent.jokes[turn % agent.jokes.length]
  const { prop, line } = isWorking ? { prop: agent.prop, line: joke } : ENDINGS[status]

  return (
    <aside className="screen" aria-label="What the agents are doing">
      <div className={`robot is-${status}`} aria-hidden="true">
        <div className="head"><i /><i /><b /></div>
        <span className="prop">{prop}</span>
        <p className="bubble">{line}</p>
      </div>
      <div className="log" role="log" tabIndex="0" ref={logRef}>
        {steps.map((step, index) => (
          <p key={index} className={step.kind}>
            <span aria-hidden="true">{MARKS[step.kind]} </span>
            {(step.kind === 'start' || step.kind === 'result') && <strong>{AGENTS[step.agent]?.name}: </strong>}
            {step.text}
          </p>
        ))}
        {isWorking && <span className="cursor" aria-hidden="true" />}
        {status === 'cancelled' && <p className="warning">! Stopped by you</p>}
        {status === 'error' && <p className="warning">! Something went wrong</p>}
      </div>
      <p className="clock">{seconds}s</p>
    </aside>
  )
}
