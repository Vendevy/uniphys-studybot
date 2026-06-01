/* Minimal History-API router: maps URL path <-> active screen so refresh,
   deep-links and the browser back button all work. No router dependency. */
import { useState, useEffect, useCallback } from "react";

export const TABS = ["dashboard", "study", "import", "learn", "formulas", "notebook", "roadmap", "work", "settings"];

export function tabFromPath(pathname) {
  const seg = (pathname || "/").split("/").filter(Boolean)[0] || "dashboard";
  return TABS.includes(seg) ? seg : "dashboard";
}
export function pathFromTab(tab) {
  return tab === "dashboard" ? "/" : "/" + tab;
}

export function useRouter() {
  const [tab, setTab] = useState(() => tabFromPath(window.location.pathname));
  useEffect(() => {
    const onPop = () => setTab(tabFromPath(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  const navigate = useCallback((next) => {
    setTab(next);
    const path = pathFromTab(next);
    if (window.location.pathname !== path) window.history.pushState({}, "", path);
  }, []);
  return [tab, navigate];
}
