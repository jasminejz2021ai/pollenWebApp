import { useRef, useState } from 'react';

interface Simulation {
  id: string;
  title: string;
  subtitle: string;
  src: string;
  poster: string;
  summary: string;
  facts: Array<[string, string]>;
}

const SIMULATIONS: Simulation[] = [
  {
    id: 'campus',
    title: 'Gunn High School: full campus',
    subtitle: '2D Navier–Stokes wind field computed with OpenFOAM pimpleFoam',
    src: '/videos/gunn_wind_ns2d_campus.mp4',
    poster: '/videos/gunn_wind_ns2d_campus_poster.jpg',
    summary:
      'Wind from the northwest flows around the campus buildings. Blue zones in the lee of each ' +
      'building are wakes of slow, recirculating air (0–0.4× the free-stream speed); red jets up to ' +
      'about 2× form at building corners and in the gaps between buildings. The wakes grow and shift ' +
      'over time as eddies are shed.',
    facts: [
      ['Solver', 'OpenFOAM pimpleFoam, unsteady k-ω SST (URANS)'],
      ['Mesh', '1 m × 1 m cells, about 743,000 fluid cells'],
      ['Wind', 'From 315° (northwest) at 3.5 m/s'],
      ['Buildings', 'No-slip walls with wall functions'],
      ['Shown', 'Simulated t = 60–300 s, one frame per second'],
      ['Color', 'Wind speed ÷ free-stream speed'],
    ],
  },
  {
    id: 'south',
    title: 'Gunn High School: south half',
    subtitle: 'Close-up of the same pimpleFoam run',
    src: '/videos/gunn_wind_ns2d_south.mp4',
    poster: '/videos/gunn_wind_ns2d_south_poster.jpg',
    summary:
      'A zoom on the southern half of campus (about 335 m × 230 m) from the full-campus run, so the ' +
      'buildings upwind still shape the flow. At this scale the near-still wakes behind the southern ' +
      'buildings, the fast jet along the western campus edge, and the moving shear layers between ' +
      'buildings are easy to follow.',
    facts: [
      ['Solver', 'Same run as the full-campus movie'],
      ['Area', 'About 335 m × 230 m, south edge to mid-campus'],
      ['Wind', 'From 315° (northwest) at 3.5 m/s'],
      ['Shown', 'Simulated t = 60–300 s, one frame per second'],
      ['Color', 'Wind speed ÷ free-stream speed'],
    ],
  },
];

const SPEEDS = [0.5, 1, 2];

function SimulationCard({ sim }: { sim: Simulation }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [rate, setRate] = useState(1);

  const changeRate = (r: number) => {
    setRate(r);
    if (videoRef.current) videoRef.current.playbackRate = r;
  };

  return (
    <article className="bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden">
      <div className="bg-slate-900 flex justify-center">
        <video
          ref={videoRef}
          src={sim.src}
          poster={sim.poster}
          controls
          loop
          muted
          playsInline
          preload="metadata"
          className="w-full max-h-[75vh] object-contain"
        />
      </div>
      <div className="p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-slate-900">{sim.title}</h2>
            <p className="text-sm text-slate-500">{sim.subtitle}</p>
          </div>
          <div className="flex items-center gap-1 text-xs">
            <span className="text-slate-500 mr-1">Speed</span>
            {SPEEDS.map((r) => (
              <button
                key={r}
                onClick={() => changeRate(r)}
                className={`px-2 py-1 rounded-md font-semibold transition ${
                  r === rate ? 'bg-emerald-600 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {r}×
              </button>
            ))}
          </div>
        </div>
        <p className="mt-3 text-sm text-slate-700 leading-relaxed">{sim.summary}</p>
        <dl className="mt-4 grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1.5 text-sm">
          {sim.facts.map(([k, v]) => (
            <div key={k} className="flex gap-2">
              <dt className="text-slate-500 w-20 shrink-0">{k}</dt>
              <dd className="text-slate-800">{v}</dd>
            </div>
          ))}
        </dl>
      </div>
    </article>
  );
}

export default function SimulationsPage() {
  return (
    <div className="h-full overflow-y-auto bg-slate-50">
      <div className="max-w-5xl mx-auto px-6 py-8 space-y-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Wind simulations</h1>
          <p className="mt-1 text-slate-600">
            Movies of the 2D wind field over Gunn High School, solved with the incompressible
            Navier–Stokes equations in OpenFOAM (pimpleFoam). Building wakes like these decide where
            pollen lingers and where it is swept away.
          </p>
        </div>
        {SIMULATIONS.map((sim) => (
          <SimulationCard key={sim.id} sim={sim} />
        ))}
      </div>
    </div>
  );
}
