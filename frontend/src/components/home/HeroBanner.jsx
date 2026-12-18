import { Activity, ArrowRight, ShieldCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import { APP_CONFIG } from '../../config'

// A static exploded view of the source, snapshot and verification layers.
function VerificationStack() {
  return (
    <svg viewBox="0 0 460 290" fill="none" aria-hidden="true" className="hidden w-full max-w-md justify-self-end md:block">
      <defs>
        <pattern id="grid" width="48" height="24" patternUnits="userSpaceOnUse">
          <path d="M0 12 24 0l24 12-24 12Z" stroke="#262a33" strokeWidth=".75" />
        </pattern>
        <path id="plate" d="M118 83q-8-4 0-8l106-53q6-3 12 0l106 53q8 4 0 8l-106 53q-6 3-12 0Z" />
        <g id="layer" strokeLinejoin="round">
          <path d="M114 79v10q0 2 4 4l106 53q6 3 12 0l106-53q4-2 4-4V79" fill="#101114" />
          <use href="#plate" fill="#14161a" />
          <use href="#plate" transform="translate(23 8) scale(.9)" opacity=".5" />
          <path d="m133 95 17 8m5 3 4 2m5 2 4 2" strokeWidth="2" />
        </g>
      </defs>
      <path fill="url(#grid)" d="M10 120 230 10l220 110v70L230 290 10 180Z" opacity=".65" />
      <g stroke="#525866" strokeLinecap="round">
        <path d="m133 172-60 30H28m154 14-50 25H82m193-29 50 25h45m-33-76 48 24h53M124 113 76 89H25m305 21 62-31h44" />
        <g fill="#09090b" strokeWidth="1.5">
          <circle cx="28" cy="202" r="3" /><circle cx="82" cy="241" r="3" />
          <circle cx="370" cy="237" r="3" /><circle cx="438" cy="185" r="3" />
          <circle cx="25" cy="89" r="3" /><circle cx="436" cy="79" r="3" />
        </g>
        <use href="#layer" y="106" />
        <use href="#layer" y="53" stroke="#858b96" />
        <path d="M114 88v96m232-96v96M230 146v98" strokeDasharray="3 5" stroke="#a1a1aa" />
        <use href="#layer" stroke="#6ee7b7" />
      </g>
      <use href="#plate" fill="#34d399" fillOpacity=".08" />
      <g stroke="#a7f3d0" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" transform="matrix(1 .5 -1 .5 230 79)">
        <path d="m-13-13-13 13 13 13m26-26L26 0 13 13M5-20-5 20" />
      </g>
      <path d="m304 112 24-12m-24 65 24-12m-24 65 24-12" stroke="#6ee7b7" strokeWidth="2" strokeDasharray="3 4" />
    </svg>
  )
}

export default function HeroBanner({ apiStatus }) {
  const statusColor = apiStatus === 'API online' ? 'text-emerald-300'
    : apiStatus === 'Checking API…' ? 'text-amber-300' : 'text-rose-300'

  return (
    <section aria-labelledby="home-title">
      <div className="grid items-center gap-6 py-10 md:grid-cols-[1.25fr_1fr] lg:py-12">
        <div>
          <h1 id="home-title" className="text-4xl font-semibold tracking-tight text-balance sm:text-5xl lg:text-[3.5rem] lg:leading-[1.08]">
            Evaluate LLM-generated Python tests<span className="text-emerald-300">.</span>
          </h1>
          <p className="mt-4 max-w-lg text-base leading-7 text-zinc-300">{APP_CONFIG.description}</p>
          <div className="mt-6 flex flex-wrap items-center gap-3 text-sm">
            <Link to="/signup" className="inline-flex min-h-11 items-center gap-3 rounded-md bg-zinc-100 px-4 font-medium text-zinc-950 hover:bg-white focus-visible:outline-2 focus-visible:outline-[#e4e4e7]">
              Create account <ArrowRight size={16} aria-hidden="true" />
            </Link>
            <Link to="/login" className="inline-flex min-h-11 items-center rounded-md border border-carbon-600 px-5 font-medium hover:bg-carbon-800">
              Sign in
            </Link>
          </div>
        </div>
        <VerificationStack />
      </div>
      <div className="flex flex-col gap-3 rounded-lg border border-carbon-700 bg-carbon-900 px-4 py-3 text-sm md:flex-row md:items-center md:gap-5">
        <span role="status" className="inline-flex shrink-0 items-center gap-2 font-medium">
          <Activity aria-hidden="true" size={17} className={statusColor} />
          {apiStatus}
        </span>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-carbon-700 pt-3 md:border-t-0 md:border-l md:pt-0 md:pl-5">
          <span className="inline-flex items-center gap-2 font-medium">
            <ShieldCheck aria-hidden="true" size={17} className="text-amber-300" />
            Sandbox policy: Fail-closed
          </span>
          <span className="text-zinc-400">Untrusted Python execution disabled pending security review</span>
        </div>
      </div>
    </section>
  )
}
