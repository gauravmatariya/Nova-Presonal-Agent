"use client";

import { useEffect, useRef, useState } from "react";
import { Activity, Mic, Search, Sparkles, Volume2 } from "lucide-react";

export type OrbMode = "Standby" | "Listening" | "Thinking" | "Speaking" | "Researching";

interface OrbModeConfig {
  mode: OrbMode;
  huePrimary: number;
  hueSecondary: number;
  accentHex: string;
  badgeText: string;
  baseEnergy: number;
  speed: number;
  outwardPulses: boolean;
  sampleTranscript: string;
  detailLine: string;
  icon: typeof Sparkles;
}

const ORB_MODES: OrbModeConfig[] = [
  {
    mode: "Standby",
    huePrimary: 188,
    hueSecondary: 262,
    accentHex: "#00e5ff",
    badgeText: "STANDBY • WAKE ARMED",
    baseEnergy: 0.22,
    speed: 1.25,
    outwardPulses: false,
    sampleTranscript: "Say “Hey Nova” or press Ctrl+Shift+N to open workspace",
    detailLine: "Calm cyan core • Double-click shortcut activates quiet wake layer",
    icon: Sparkles,
  },
  {
    mode: "Listening",
    huePrimary: 158,
    hueSecondary: 188,
    accentHex: "#10ffaa",
    badgeText: "LISTENING • VOSK + LIVE",
    baseEnergy: 0.56,
    speed: 1.85,
    outwardPulses: false,
    sampleTranscript: "“Hey Nova — Goa photo dhoondo aur desktop clean karo”",
    detailLine: "Emerald acoustic pull • Inward pulse rings tracking speech energy",
    icon: Mic,
  },
  {
    mode: "Thinking",
    huePrimary: 262,
    hueSecondary: 192,
    accentHex: "#8b5cf6",
    badgeText: "THINKING • MASTER PLANNER",
    baseEnergy: 0.46,
    speed: 2.35,
    outwardPulses: false,
    sampleTranscript: "Routing AssignmentPacket → OS System & Research specialists…",
    detailLine: "Violet orbital precession • 17-agent registry task arbitration",
    icon: Activity,
  },
  {
    mode: "Speaking",
    huePrimary: 196,
    hueSecondary: 274,
    accentHex: "#38bdf8",
    badgeText: "SPEAKING • VOICE SYNTHESIS",
    baseEnergy: 0.78,
    speed: 2.1,
    outwardPulses: true,
    sampleTranscript: "“Found 6 matching Goa photos and saved your research notes.”",
    detailLine: "Outward harmonic ripples • Synchronized speech synthesis bars",
    icon: Volume2,
  },
  {
    mode: "Researching",
    huePrimary: 172,
    hueSecondary: 256,
    accentHex: "#10ffaa",
    badgeText: "RESEARCHING • CITATION PASS",
    baseEnergy: 0.62,
    speed: 1.95,
    outwardPulses: true,
    sampleTranscript: "“Sources dikhao” — Gathering verified publisher references…",
    detailLine: "Emerald-cyan scan • Expands wake surface into Research Reader",
    icon: Search,
  },
];

interface Pulse {
  start: number;
  power: number;
  outward: boolean;
}

export function NovaOrbInteractive() {
  const [selectedMode, setSelectedMode] = useState<OrbMode>("Standby");
  const [modulation, setModulation] = useState<number>(58);
  const [surgeBoost, setSurgeBoost] = useState<number>(0);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const barsRef = useRef<Array<HTMLSpanElement | null>>([]);
  const stateRef = useRef<{
    config: OrbModeConfig;
    modulation: number;
    surge: number;
  }>({
    config: ORB_MODES[0],
    modulation: 58,
    surge: 0,
  });

  const activeConfig = ORB_MODES.find((m) => m.mode === selectedMode) ?? ORB_MODES[0];

  useEffect(() => {
    stateRef.current = {
      config: activeConfig,
      modulation,
      surge: surgeBoost,
    };
  }, [activeConfig, modulation, surgeBoost]);

  useEffect(() => {
    if (surgeBoost <= 0) return;
    const timer = setTimeout(() => setSurgeBoost(0), 750);
    return () => clearTimeout(timer);
  }, [surgeBoost]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return;

    const width = 380;
    const height = 248;
    const scale = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);

    const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const tau = 2 * Math.PI;
    const pulses: Pulse[] = [];
    let frame = 0;
    let time = 0;
    let previous = 0;
    let energy = 0.25;
    let lastPulse = -1000;

    function arc(
      radius: number,
      ry: number,
      start: number,
      end: number,
      color: string,
      thickness: number
    ) {
      if (!ctx) return;
      ctx.beginPath();
      ctx.ellipse(0, 0, radius, ry, 0, start, end);
      ctx.strokeStyle = color;
      ctx.lineWidth = thickness;
      ctx.stroke();
    }

    function draw(timestamp: number) {
      if (!ctx) return;
      frame = 0;
      if (document.hidden) return;
      frame = requestAnimationFrame(draw);

      if (previous && timestamp - previous < (reducedMotion ? 120 : 16)) return;
      const dt = previous ? Math.min((timestamp - previous) / 1000, 0.05) : 0.016;
      previous = timestamp;

      const { config, modulation: modValue, surge } = stateRef.current;
      const modFactor = modValue / 100;
      const syntheticOsc =
        0.5 +
        0.5 *
          Math.sin(timestamp * 0.0042) *
          Math.cos(timestamp * 0.0021);
      const targetVolume = Math.min(
        1,
        Math.max(0.06, config.baseEnergy * (0.45 + modFactor * 0.85) + syntheticOsc * modFactor * 0.28 + surge)
      );

      if (
        !reducedMotion &&
        (surge > 0.15 || (targetVolume > 0.34 && targetVolume > energy + 0.028)) &&
        timestamp - lastPulse > 180
      ) {
        lastPulse = timestamp;
        if (pulses.length >= 6) pulses.shift();
        pulses.push({
          start: timestamp,
          power: targetVolume,
          outward: config.outwardPulses,
        });
      }

      energy +=
        (targetVolume - energy) *
        (1 - Math.exp(-dt * (targetVolume > energy ? 20 : 7)));
      time += reducedMotion ? 0 : dt * (config.speed + energy * 0.95);

      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      ctx.clearRect(0, 0, width, height);
      ctx.translate(width / 2, height / 2);

      const hue = config.huePrimary;
      const hueAlt = config.hueSecondary;
      const radius = 56 + 3.2 * Math.sin(time * 2) + energy * (config.outwardPulses ? 14 : 10);

      // Energy ring pulses (inward for listening/thinking, outward for speaking/researching)
      for (let i = pulses.length - 1; i >= 0; i--) {
        const pulse = pulses[i];
        const t = (timestamp - pulse.start) / 720;
        if (t >= 1) {
          pulses.splice(i, 1);
          continue;
        }
        const travel = pulse.outward ? t : 1 - t;
        const r = radius + travel * 54;
        const alpha = Math.sin(Math.PI * t) * (0.28 + pulse.power * 0.55);
        arc(
          r * (1 + 0.34 * travel),
          r * 0.92,
          0,
          tau,
          `hsla(${hue}, 100%, 72%, ${alpha})`,
          1.2 + pulse.power * 1.8
        );
      }

      ctx.rotate(-0.26 + 0.16 * Math.sin(time * 0.78));

      // Atmospheric radial halo matching Nova's cyan/purple/emerald aura
      const glow = ctx.createRadialGradient(0, 0, radius * 0.6, 0, 0, 126);
      glow.addColorStop(0, `hsla(${hue}, 100%, 60%, ${0.42 + energy * 0.25})`);
      glow.addColorStop(0.5, `hsla(${hueAlt}, 92%, 58%, ${0.18 + energy * 0.14})`);
      glow.addColorStop(1, `hsla(${hueAlt}, 90%, 55%, 0)`);
      ctx.fillStyle = glow;
      ctx.fillRect(-135, -135, 270, 270);

      function disk(start: number, end: number) {
        for (let i = 0; i < 16; i++) {
          const r = 78 + i * 4.4;
          const ry = (15 + i * 1.15) * (1 + 0.09 * Math.sin(time * 0.72));
          const ringHue = hue + ((hueAlt - hue) * i) / 15;
          arc(
            r,
            ry,
            start,
            end,
            `hsla(${ringHue}, 100%, ${74 - i * 1.4}%, ${0.72 - i * 0.032})`,
            i % 4 === 0 ? 1.55 : 0.72
          );
          const theta = (time * (1.45 - i * 0.045) + i * 2.399) % tau;
          if (theta >= start && theta + 0.2 <= end) {
            arc(r, ry, theta, theta + 0.2, "#e8fbff", 1.75);
          }
        }
      }

      // Back half of the accretion disk behind the eclipsed sphere
      disk(Math.PI, tau);

      // Core sphere
      const core = ctx.createRadialGradient(-18, -24, 4, 0, 2, radius);
      core.addColorStop(0, "#102849");
      core.addColorStop(0.52, "#09132b");
      core.addColorStop(0.84, "#030712");
      core.addColorStop(0.94, `hsl(${hue}, 95%, 56%)`);
      core.addColorStop(1, "#e6fbff");
      ctx.fillStyle = core;
      ctx.beginPath();
      ctx.arc(0, 0, radius, 0, tau);
      ctx.fill();

      // 3D twisting meridians projected onto the visible hemisphere
      ctx.save();
      ctx.clip();
      const tilt = 0.46 + 0.18 * Math.sin(time * 0.68);
      const ct = Math.cos(tilt);
      const st = Math.sin(tilt);

      for (let k = 0; k < 24; k++) {
        ctx.beginPath();
        let front = false;
        for (let j = 0; j <= 34; j++) {
          const lat = -1.55 + (j * 3.1) / 34;
          const angle =
            time * 0.95 +
            (k * tau) / 24 +
            1.12 * Math.sin(2.1 * lat + time * 1.15) +
            energy * 0.78 * Math.cos(lat * 4 - time * 3);
          const plane = Math.cos(lat);
          const z = plane * Math.sin(angle);
          const y = Math.sin(lat);
          const depth = y * st + z * ct;
          if (depth < 0) {
            front = false;
            continue;
          }
          const x = radius * plane * Math.cos(angle);
          const py = radius * (y * ct - z * st);
          if (front) ctx.lineTo(x, py);
          else ctx.moveTo(x, py);
          front = true;
        }
        const meridianHue = k % 3 === 0 ? hue : hueAlt;
        ctx.strokeStyle = `hsla(${(meridianHue + k * 2) % 360}, 100%, ${62 + energy * 24}%, ${
          k % 4 === 0 ? 0.95 : 0.48
        })`;
        ctx.lineWidth = k % 4 === 0 ? 2.3 + energy * 1.8 : 0.85;
        ctx.stroke();
      }

      const cx = radius * 0.34 * Math.sin(time);
      const cy = -radius * 0.28 * Math.cos(time * 0.8);
      const light = ctx.createRadialGradient(
        cx,
        cy,
        0,
        cx,
        cy,
        radius * (0.68 + 0.25 * energy)
      );
      light.addColorStop(0, `hsla(${hue}, 100%, 88%, ${0.44 + energy * 0.45})`);
      light.addColorStop(1, `hsla(${hue}, 100%, 70%, 0)`);
      ctx.fillStyle = light;
      ctx.fillRect(-radius, -radius, radius * 2, radius * 2);
      ctx.restore();

      // Front half of the accretion disk over the eclipsed sphere
      disk(0, Math.PI);

      // Ambient orbital stars
      for (let i = 0; i < 24; i++) {
        const a = i * 2.399 + time * (i % 2 ? 0.08 : -0.1);
        const r = 92 + ((i * 15) % 66);
        const x = r * Math.cos(a);
        const y = r * 0.48 * Math.sin(a);
        ctx.fillStyle = i % 3 === 0 ? "#10ffaa" : i % 2 === 0 ? "#00e5ff" : "#a855f7";
        ctx.globalAlpha = 0.42 + 0.45 * Math.sin(a + i) ** 2;
        ctx.fillRect(x, y, i % 4 === 0 ? 2 : 1.3, i % 4 === 0 ? 2 : 1.3);
      }
      ctx.globalAlpha = 1;

      // Sync equalizer bars
      barsRef.current.forEach((bar, i) => {
        if (!bar) return;
        const scaleY = 0.24 + (energy * 0.65 + 0.16) * Math.sin(time * 5.2 + i * 0.85) ** 2;
        bar.style.transform = `scaleY(${scaleY.toFixed(3)})`;
      });
    }

    function resume() {
      if (!frame && !document.hidden) {
        frame = requestAnimationFrame(draw);
      }
    }

    function stop() {
      if (frame) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
      previous = 0;
    }

    function onVisibility() {
      if (document.hidden) stop();
      else resume();
    }

    document.addEventListener("visibilitychange", onVisibility);
    resume();

    return () => {
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  const ActiveIcon = activeConfig.icon;

  return (
    <div className="nova-glass relative overflow-hidden rounded-3xl p-5 sm:p-6">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-24 right-0 h-56 w-56 rounded-full bg-cyan-400/10 blur-3xl"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-24 left-0 h-56 w-56 rounded-full bg-violet-500/15 blur-3xl"
      />

      {/* Top status bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className="h-2.5 w-2.5 rounded-full animate-nova-pulse"
            style={{
              backgroundColor: activeConfig.accentHex,
              boxShadow: `0 0 12px ${activeConfig.accentHex}`,
            }}
          />
          <span className="font-mono-code text-[11px] font-semibold uppercase tracking-[0.16em] text-cyan-200">
            {activeConfig.badgeText}
          </span>
        </div>
        <button
          type="button"
          onClick={() => setSurgeBoost(0.45)}
          className="inline-flex items-center gap-1.5 rounded-full border border-cyan-400/35 bg-cyan-400/10 px-3 py-1 font-mono-code text-[11px] font-medium text-cyan-200 transition hover:border-cyan-300 hover:bg-cyan-400/20"
        >
          <ActiveIcon className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Pulse Signal</span>
        </button>
      </div>

      {/* Interactive Canvas Orb */}
      <div className="relative mx-auto mt-2 flex max-w-[380px] items-center justify-center">
        <canvas
          ref={canvasRef}
          aria-label={`Interactive Nova Orb in ${selectedMode} state`}
          className="h-[220px] w-full max-w-[380px] sm:h-[248px]"
        />
      </div>

      {/* Wake Overlay style glass caption pill */}
      <div className="mt-1 rounded-2xl border border-cyan-400/25 bg-[#040a1a]/90 p-3.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-4 items-center gap-1" aria-hidden="true">
              {Array.from({ length: 7 }, (_, i) => (
                <span
                  key={i}
                  ref={(el) => {
                    barsRef.current[i] = el;
                  }}
                  className="h-3.5 w-0.5 rounded-full transition-colors"
                  style={{ backgroundColor: activeConfig.accentHex }}
                />
              ))}
            </div>
            <span className="font-mono-code text-[11px] font-semibold uppercase tracking-widest text-slate-300">
              {selectedMode}
            </span>
          </div>
          <span className="font-mono-code text-[11px] text-slate-400">
            Modulation {modulation}%
          </span>
        </div>

        <p className="mt-2 text-sm font-medium text-[#eef6ff]">{activeConfig.sampleTranscript}</p>
        <p className="mt-1 text-xs text-slate-400">{activeConfig.detailLine}</p>
      </div>

      {/* State selector & ring modulation slider */}
      <div className="mt-4 space-y-3">
        <div
          className="flex flex-wrap gap-1.5"
          role="radiogroup"
          aria-label="Select Nova orb state"
        >
          {ORB_MODES.map((m) => {
            const active = m.mode === selectedMode;
            return (
              <button
                key={m.mode}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => setSelectedMode(m.mode)}
                className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  active
                    ? "border border-cyan-300/60 bg-gradient-to-r from-cyan-500/25 via-violet-500/20 to-emerald-400/20 text-white shadow-[0_0_16px_rgba(0,229,255,0.2)]"
                    : "border border-white/10 bg-white/[0.04] text-slate-300 hover:border-white/25 hover:text-white"
                }`}
              >
                {m.mode}
              </button>
            );
          })}
        </div>

        <label className="flex items-center gap-3 text-xs text-slate-300">
          <span className="shrink-0 font-mono-code text-[11px] uppercase tracking-wider text-slate-400">
            Ring Energy
          </span>
          <input
            type="range"
            min={10}
            max={100}
            value={modulation}
            onChange={(e) => setModulation(Number(e.target.value))}
            aria-label="Adjust live ring modulation energy"
            className="h-1.5 w-full cursor-pointer accent-cyan-400"
          />
        </label>
      </div>
    </div>
  );
}
