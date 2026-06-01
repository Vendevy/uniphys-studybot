/* GLOBAL STUDY TIMER — Pomodoro + stopwatch, available app-wide via useTimer().
   State is persisted to localStorage so a running session survives tab navigation
   and reloads. Focus time is logged per day (pb-worklog) to feed the Work tab's
   graph + stats. Optional inactivity check-ins pause the clock so idle time isn't
   counted. Entirely client-side — no backend.

   Time is derived from wall-clock timestamps (not by incrementing a counter), so it
   stays correct even when the tab is backgrounded and setInterval is throttled. A
   running session is never resumed as "running" across a reload — we only count time
   the app was actually open. */
import { createContext, useContext, useState, useEffect, useRef, useMemo } from "react";
import { getWorklog, logWork } from "./api.js";

const LS_RUN = "pb-timer-run";
const LS_PREFS = "pb-timer-prefs";
const LS_LOG = "pb-worklog";            // legacy browser-only log; migrated into SQLite on first load
const LS_PENDING = "pb-timer-pending";  // focus seconds not yet flushed to the server (crash-safety)

export const DEFAULT_PREFS = {
  mode: "pomodoro",                 // "pomodoro" | "stopwatch"
  workMin: 25, shortMin: 5, longMin: 15, longEvery: 4,
  autoAdvance: true,                // auto-start the next phase when one ends
  checkIn: true, checkInEveryMin: 10, checkInGraceSec: 30,
};
const freshRun = (mode) => ({ mode, phase: "work", running: false, elapsedMs: 0, cycle: 0 });

function load(key, fb) { try { const v = JSON.parse(localStorage.getItem(key)); return v == null ? fb : v; } catch { return fb; } }
function save(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* quota / private mode */ } }

export function dayKey(d = new Date()) {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 10);
}
export function fmtClock(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60;
  const p = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${p(m)}:${p(ss)}` : `${m}:${p(ss)}`;
}
export function fmtMins(ms) {
  const m = Math.round(ms / 60000);
  if (m < 60) return m + "m";
  return Math.floor(m / 60) + "h " + String(m % 60).padStart(2, "0") + "m";
}

const Ctx = createContext(null);
export const useTimer = () => useContext(Ctx);

export function TimerProvider({ children }) {
  const [prefs, setPrefs] = useState(() => ({ ...DEFAULT_PREFS, ...load(LS_PREFS, {}) }));
  const [run, setRun] = useState(() => {
    const saved = load(LS_RUN, null);
    const base = { ...freshRun((load(LS_PREFS, {}) || {}).mode || DEFAULT_PREFS.mode), ...(saved && typeof saved === "object" ? saved : {}) };
    return { ...base, running: false };                 // never auto-resume across reloads
  });
  const [log, setLog] = useState({});                   // {day: ms}; seeded from the server on mount
  const [checkIn, setCheckIn] = useState({ open: false, graceLeft: 0 });

  // Latest values for the interval/handlers, to avoid stale closures.
  const runRef = useRef(run); runRef.current = run;
  const prefsRef = useRef(prefs); prefsRef.current = prefs;
  const segRef = useRef({ at: 0, base: 0 });             // current running segment
  const committedRef = useRef(0);                        // work ms already logged this phase
  const lastCheckRef = useRef(0);                        // wall-time of last check-in reset
  const graceRef = useRef(null);
  const pendingRef = useRef(0);                          // unflushed focus ms
  const lastFlushRef = useRef(0);
  const baseTitleRef = useRef(typeof document !== "undefined" ? document.title : "");

  useEffect(() => save(LS_PREFS, prefs), [prefs]);
  useEffect(() => save(LS_RUN, run), [run]);

  const targetMs = (r = runRef.current, p = prefsRef.current) => {
    if (r.mode === "stopwatch") return 0;
    if (r.phase === "long") return p.longMin * 60000;
    if (r.phase === "short") return p.shortMin * 60000;
    return p.workMin * 60000;
  };

  const savePending = () => save(LS_PENDING, pendingRef.current);
  const addFocus = (ms) => {
    if (ms <= 0) return;
    setLog((L) => { const k = dayKey(); return { ...L, [k]: (L[k] || 0) + ms }; });   // optimistic, instant UI
    pendingRef.current += ms;
    savePending();
  };
  // Push whole unflushed seconds to the server (SQLite); sendBeacon on page-hide.
  const flush = (useBeacon = false) => {
    const secs = Math.floor(pendingRef.current / 1000);
    if (secs <= 0) return;
    const day = dayKey();
    pendingRef.current -= secs * 1000;
    savePending();
    if (useBeacon && typeof navigator !== "undefined" && navigator.sendBeacon) {
      try { navigator.sendBeacon("/api/worklog", new Blob([JSON.stringify({ day, seconds: secs })], { type: "application/json" })); } catch { /* ignore */ }
      return;
    }
    logWork(day, secs).catch(() => { pendingRef.current += secs * 1000; savePending(); });   // restore on failure
  };
  // Commit work time up to `workElapsed` (idempotent via committedRef → only the delta).
  const commitWork = (workElapsed) => {
    const delta = workElapsed - committedRef.current;
    if (delta > 0) { committedRef.current = workElapsed; addFocus(delta); }
  };

  const completePhase = (forceRun = null) => {
    const r = runRef.current, p = prefsRef.current;
    if (r.phase === "work") {
      // Log only the work actually done — a natural finish reaches the target, but an
      // early Skip must count just the elapsed focus, never the full target.
      const live = r.running ? segRef.current.base + (Date.now() - segRef.current.at) : r.elapsedMs;
      commitWork(r.mode === "pomodoro" ? Math.min(live, targetMs(r, p)) : live);
      flush();
    }
    let nextPhase = "work", cycle = r.cycle;
    if (r.phase === "work") { cycle = r.cycle + 1; nextPhase = (cycle % p.longEvery === 0) ? "long" : "short"; }
    const willRun = forceRun == null ? p.autoAdvance : forceRun;
    committedRef.current = 0;
    segRef.current = { at: Date.now(), base: 0 };
    lastCheckRef.current = (nextPhase === "work" && willRun) ? Date.now() : 0;
    setRun({ mode: r.mode, phase: nextPhase, running: willRun, elapsedMs: 0, cycle });
  };

  const start = () => {
    const r = runRef.current;
    segRef.current = { at: Date.now(), base: r.elapsedMs };
    if (r.phase === "work") lastCheckRef.current = Date.now();
    setRun((s) => ({ ...s, running: true }));
  };
  const pause = () => {
    const r = runRef.current, p = prefsRef.current;
    if (!r.running) return;
    const live = segRef.current.base + (Date.now() - segRef.current.at);
    if (r.phase === "work") { commitWork(r.mode === "pomodoro" ? Math.min(live, targetMs(r, p)) : live); flush(); }
    setRun((s) => ({ ...s, running: false, elapsedMs: live }));
  };
  const toggle = () => (runRef.current.running ? pause() : start());
  const reset = () => {
    flush();
    committedRef.current = 0; lastCheckRef.current = 0;
    setRun(freshRun(runRef.current.mode));
  };
  const skip = () => { if (runRef.current.mode === "pomodoro") completePhase(runRef.current.running); };
  const setMode = (mode) => {
    committedRef.current = 0; lastCheckRef.current = 0;
    setPrefs((pp) => ({ ...pp, mode }));
    setRun(freshRun(mode));
  };
  const updatePrefs = (patch) => setPrefs((pp) => ({ ...pp, ...patch }));

  const fireCheckIn = () => {
    pause();                                              // freeze the clock and commit work so far
    const grace = prefsRef.current.checkInGraceSec;
    setCheckIn({ open: true, graceLeft: grace });
    if (graceRef.current) clearInterval(graceRef.current);
    graceRef.current = setInterval(() => {
      setCheckIn((c) => {
        if (!c.open) return c;
        const left = c.graceLeft - 1;
        if (left <= 0) { clearInterval(graceRef.current); graceRef.current = null; return { open: false, graceLeft: 0 }; }
        return { ...c, graceLeft: left };
      });
    }, 1000);
  };
  const confirmCheckIn = () => {
    if (graceRef.current) { clearInterval(graceRef.current); graceRef.current = null; }
    setCheckIn({ open: false, graceLeft: 0 });
    start();
  };
  const dismissCheckIn = () => {                          // "I'll stop" — stays paused
    if (graceRef.current) { clearInterval(graceRef.current); graceRef.current = null; }
    setCheckIn({ open: false, graceLeft: 0 });
  };

  // Drive the clock while running. Reads refs, so the closure never goes stale.
  useEffect(() => {
    if (!run.running) return;
    const tick = () => {
      const r = runRef.current, p = prefsRef.current;
      if (!r.running) return;
      const live = segRef.current.base + (Date.now() - segRef.current.at);
      const isWork = r.phase === "work";
      const tgt = targetMs(r, p);
      if (isWork) commitWork(r.mode === "pomodoro" ? Math.min(live, tgt) : live);
      if (Date.now() - lastFlushRef.current >= 20000) { lastFlushRef.current = Date.now(); flush(); }
      if (r.mode === "pomodoro" && tgt > 0 && live >= tgt) { completePhase(); return; }
      if (isWork && p.checkIn && lastCheckRef.current && Date.now() - lastCheckRef.current >= p.checkInEveryMin * 60000) { fireCheckIn(); return; }
      setRun((s) => ({ ...s, elapsedMs: live }));
    };
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [run.running]);

  useEffect(() => () => { if (graceRef.current) clearInterval(graceRef.current); }, []);

  // Seed the daily log from the server, migrating any legacy browser-only log, and
  // flush whatever was left pending from a previous session or crash.
  useEffect(() => {
    let alive = true;
    pendingRef.current = load(LS_PENDING, 0) || 0;
    lastFlushRef.current = Date.now();
    (async () => {
      try {
        const legacy = load(LS_LOG, null);
        if (legacy && typeof legacy === "object" && Object.keys(legacy).length) {
          await Promise.all(Object.entries(legacy).map(([day, ms]) => {
            const s = Math.floor((ms || 0) / 1000);
            return s > 0 ? logWork(day, s).catch(() => {}) : Promise.resolve();
          }));
        }
        localStorage.removeItem(LS_LOG);
      } catch { /* ignore */ }
      flush();                                            // drain crash-recovered pending
      try {
        const r = await getWorklog();
        if (alive && r && r.ok) {
          const ms = {};
          for (const [day, secs] of Object.entries(r.days || {})) ms[day] = (secs || 0) * 1000;
          setLog(ms);
        }
      } catch { /* offline — keep the optimistic log */ }
    })();
    return () => { alive = false; };
  }, []);

  // Flush on tab-hide / unload so a partial session isn't lost.
  useEffect(() => {
    const onHide = () => { if (document.visibilityState === "hidden") flush(true); };
    const onUnload = () => flush(true);
    document.addEventListener("visibilitychange", onHide);
    window.addEventListener("beforeunload", onUnload);
    return () => { document.removeEventListener("visibilitychange", onHide); window.removeEventListener("beforeunload", onUnload); };
  }, []);

  // Reflect the timer in the browser tab title — a free "available everywhere" cue.
  useEffect(() => {
    const base = baseTitleRef.current;
    if (!run.running && run.elapsedMs === 0) { document.title = base; return; }
    const d = run.mode === "pomodoro" ? Math.max(0, targetMs(run, prefs) - run.elapsedMs) : run.elapsedMs;
    document.title = `${fmtClock(d)} · ${phaseName(run)}${run.running ? "" : " (paused)"} — ${base}`;
    return () => { document.title = base; };
  }, [run, prefs]);

  const tgt = targetMs(run, prefs);
  const remaining = tgt > 0 ? Math.max(0, tgt - run.elapsedMs) : 0;
  const progress = tgt > 0 ? Math.min(1, run.elapsedMs / tgt) : 0;
  const active = run.running || run.elapsedMs > 0;

  const stats = useMemo(() => {
    const days = [];
    for (let i = 13; i >= 0; i--) {
      const d = new Date(); d.setDate(d.getDate() - i);
      days.push({ key: dayKey(d), label: (d.getMonth() + 1) + "/" + d.getDate(), min: Math.round((log[dayKey(d)] || 0) / 60000) });
    }
    let week = 0; for (let i = 0; i < 7; i++) { const d = new Date(); d.setDate(d.getDate() - i); week += log[dayKey(d)] || 0; }
    let streak = 0; for (let i = 0; i < 366; i++) { const d = new Date(); d.setDate(d.getDate() - i); if ((log[dayKey(d)] || 0) > 0) streak++; else break; }
    return { todayMs: log[dayKey()] || 0, weekMs: week, streak, days };
  }, [log]);

  const value = {
    run, prefs, target: tgt, remaining, elapsed: run.elapsedMs, progress,
    phaseLabel: phaseName(run), isWork: run.phase === "work", active, log, stats, checkIn,
    start, pause, toggle, reset, skip, setMode, updatePrefs, confirmCheckIn, dismissCheckIn,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

function phaseName(run) {
  if (run.mode === "stopwatch") return "Stopwatch";
  return run.phase === "work" ? "Focus" : run.phase === "long" ? "Long break" : "Short break";
}

/* ---- App-wide chrome: floating mini-timer + the check-in modal ---- */
const PlayIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z" /></svg>;
const PauseIcon = () => <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M6 5h4v14H6zM14 5h4v14h-4z" /></svg>;

function MiniTimer({ t, navigate }) {
  const d = t.run.mode === "pomodoro" ? t.remaining : t.elapsed;
  return (
    <div className={"tmr-mini" + (t.run.running ? " running" : " paused")} role="status" aria-live="off">
      <button className="tmr-mini-main" onClick={() => navigate("work")} title="Open the Work timer">
        <span className="tmr-mini-dot" />
        <span className="tmr-mini-time mono">{fmtClock(d)}</span>
        <span className="tmr-mini-phase mono">{t.phaseLabel}</span>
      </button>
      <button className="tmr-mini-btn" onClick={t.toggle} title={t.run.running ? "Pause" : "Resume"}>
        {t.run.running ? <PauseIcon /> : <PlayIcon />}
      </button>
    </div>
  );
}

function CheckInModal({ t }) {
  return (
    <div className="checkin-scrim">
      <div className="checkin-modal panel signature">
        <div className="checkin-title display">Still working?</div>
        <p className="checkin-sub">Your timer paused so idle time isn’t logged. Confirm you’re still at it to keep the focus session running.</p>
        <div className="checkin-grace mono">auto-stops in {t.checkIn.graceLeft}s</div>
        <div className="checkin-actions">
          <button className="btn btn-primary" onClick={t.confirmCheckIn}>Yes, keep going</button>
          <button className="btn" onClick={t.dismissCheckIn}>I’ll stop</button>
        </div>
      </div>
    </div>
  );
}

export function TimerChrome({ tab, navigate }) {
  const t = useTimer();
  if (!t) return null;
  return (
    <>
      {t.active && tab !== "work" && <MiniTimer t={t} navigate={navigate} />}
      {t.checkIn.open && <CheckInModal t={t} />}
    </>
  );
}
