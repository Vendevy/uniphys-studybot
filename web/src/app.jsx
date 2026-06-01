/* APP SHELL — topbar, nav, direction switcher, routing, ⌘K.
   Ported from the prototype app.jsx; routing is now URL-backed (router.js)
   and the active subject is resolved from the real backend. */
import { useState, useEffect } from "react";
import { Icon, modCombo } from "./lib.jsx";
import { useRouter } from "./router.js";
import { getSubjects } from "./api.js";

import { Dashboard } from "./dashboard.jsx";
import { Study } from "./study.jsx";
import { ImportQuestions } from "./import.jsx";
import { Learn } from "./learn.jsx";
import { Formulas } from "./formulas.jsx";
import { Notebook } from "./notebook.jsx";
import { Roadmap } from "./roadmap.jsx";
import { Work } from "./work.jsx";
import { Settings } from "./settings.jsx";
import { PracticeOverlay } from "./practice.jsx";
import { Consolidate } from "./studyflows.jsx";
import { CommandPalette } from "./palette.jsx";
import { TimerProvider, TimerChrome } from "./timer.jsx";

const NAV = [
  { id: "dashboard", label: "Dashboard", icon: "dashboard" },
  { id: "study", label: "Study", icon: "study" },
  { id: "import", label: "Import", icon: "plus" },
  { id: "learn", label: "Learn", icon: "learn" },
  { id: "formulas", label: "Formulas", icon: "spark" },
  { id: "notebook", label: "Notebook", icon: "book" },
  { id: "roadmap", label: "Roadmap", icon: "roadmap" },
  { id: "work", label: "Work", icon: "timer" },
];
const DIRS = [
  { id: "journal", label: "Journal" },
  { id: "blueprint", label: "Blueprint" },
  { id: "nocturne", label: "Nocturne" },
];

export function App() {
  const [tab, navigate] = useRouter();
  const [dir, setDir] = useState(() => localStorage.getItem("pb-dir") || "journal");
  const [subjectId, setSubjectId] = useState(null);
  const [practice, setPractice] = useState(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [learnTopic, setLearnTopic] = useState(null);
  const [consolidate, setConsolidate] = useState(null);

  useEffect(() => {
    localStorage.setItem("pb-dir", dir);
    document.documentElement.setAttribute("data-dir", dir);
  }, [dir]);

  // Resolve the active subject once.
  useEffect(() => {
    getSubjects().then((r) => {
      const list = r.subjects || r || [];
      if (list.length) setSubjectId(list[0].id);
    }).catch(() => {});
  }, []);

  // ⌘K / Ctrl-K
  useEffect(() => {
    const h = (e) => {
      if ((e.metaKey || e.ctrlKey) && (e.key === "k" || e.key === "K")) { e.preventDefault(); setPaletteOpen(o => !o); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  const launchPractice = (kind, ref) => setPractice({ kind, ref });
  const openTopic = (id) => { setLearnTopic(id); navigate("learn"); };

  const screenProps = { dir, subjectId, navigate, launchPractice, openTopic, openPalette: () => setPaletteOpen(true) };

  return (
    <TimerProvider>
    <div className="app-root" data-dir={dir} data-tab={tab}>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark">
              <svg width="28" height="28" viewBox="0 0 32 32" fill="none" stroke="currentColor" strokeWidth="1.7">
                <circle cx="16" cy="16" r="4.4" />
                <ellipse cx="16" cy="16" rx="13" ry="5.5" />
                <ellipse cx="16" cy="16" rx="13" ry="5.5" transform="rotate(60 16 16)" />
                <ellipse cx="16" cy="16" rx="13" ry="5.5" transform="rotate(120 16 16)" />
              </svg>
            </span>
            <div>
              <div className="brand-name">PhysicsBot</div>
              <div className="brand-sub">UoL · Year 1</div>
            </div>
          </div>
          <nav className="nav">
            {NAV.map(n => (
              <button key={n.id} className={"nav-item" + (tab === n.id ? " active" : "")} onClick={() => navigate(n.id)}>
                <Icon name={n.icon} size={15} />
                <span className="nav-label">{n.label}</span>
                <span className="nav-dot" />
              </button>
            ))}
          </nav>
          <div className="topbar-right">
            <button className="search-btn" onClick={() => setPaletteOpen(true)} title={"Search (" + modCombo("K") + ")"}>
              <Icon name="search" size={14} /><span className="kbd">{modCombo("K")}</span>
            </button>
            <div className="dir-switch">
              {DIRS.map(d => (
                <button key={d.id} className={"dir-btn" + (dir === d.id ? " active" : "")} onClick={() => setDir(d.id)}>{d.label}</button>
              ))}
            </div>
            <button className={"gear-btn" + (tab === "settings" ? " active" : "")} title="Settings" onClick={() => navigate("settings")}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="3" />
                <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
              </svg>
            </button>
          </div>
        </div>
      </header>

      {tab === "dashboard" && <Dashboard {...screenProps} />}
      {tab === "study" && <Study {...screenProps} onConsolidate={setConsolidate} />}
      {tab === "import" && <ImportQuestions {...screenProps} />}
      {tab === "learn" && <Learn {...screenProps} topic={learnTopic} setTopic={setLearnTopic} />}
      {tab === "formulas" && <Formulas {...screenProps} />}
      {tab === "notebook" && <Notebook {...screenProps} />}
      {tab === "roadmap" && <Roadmap {...screenProps} />}
      {tab === "work" && <Work {...screenProps} />}
      {tab === "settings" && <Settings {...screenProps} />}

      <PracticeOverlay practice={practice} onClose={() => setPractice(null)} />
      {consolidate && <Consolidate items={consolidate} onClose={() => setConsolidate(null)} />}
      {paletteOpen && <CommandPalette onClose={() => setPaletteOpen(false)} go={navigate} openTopic={openTopic} launchPractice={launchPractice} subjectId={subjectId} />}
      <TimerChrome tab={tab} navigate={navigate} />
    </div>
    </TimerProvider>
  );
}
