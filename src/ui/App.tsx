import { useEffect, useState } from "react";
import { api, subscribe, type AppEvent } from "./api";
import { Icon } from "./components/icons";
import { ProjectsPage } from "./pages/Projects";
import { NewVideoPage } from "./pages/NewVideo";
import { EditorPage } from "./pages/Editor";
import { ModelsPage } from "./pages/Models";
import { SettingsPage } from "./pages/Settings";
import { JobDock } from "./components/JobDock";
import { StatusBanner } from "./components/StatusBanner";
import { Wordmark } from "./components/Wordmark";

export type Route = { page: "projects" } | { page: "new" } | { page: "editor"; id: string } | { page: "models" } | { page: "settings" };

function parse(hash: string): Route {
  const h = hash.replace(/^#\/?/, "");
  const legacy = new URLSearchParams(h).get("p"); // old links: #p=<id>
  if (legacy) return { page: "editor", id: legacy };
  const [page, id] = h.split("/");
  if (page === "p" && id) return { page: "editor", id };
  if (page === "new" || page === "models" || page === "settings") return { page };
  return { page: "projects" };
}
const toHash = (r: Route) => (r.page === "editor" ? `#/p/${r.id}` : `#/${r.page}`);

export function App() {
  const [route, setRoute] = useState<Route>(() => parse(location.hash));
  const [events, setEvents] = useState<AppEvent[]>([]);
  const [health, setHealth] = useState<any>(undefined);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("lr-sidebar") === "collapsed");
  useEffect(() => localStorage.setItem("lr-sidebar", collapsed ? "collapsed" : "open"), [collapsed]);

  const go = (r: Route) => {
    location.hash = toHash(r);
    setRoute(r);
  };
  useEffect(() => {
    const onHash = () => setRoute(parse(location.hash));
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => subscribe((e) => setEvents((xs) => [...xs.slice(-400), e])), []);
  useEffect(() => {
    const tick = () => api.health().then(setHealth).catch(() => setHealth(null));
    tick();
    // Poll quickly while work is running so the progress dock stays live.
    const t = setInterval(tick, 2500);
    return () => clearInterval(t);
  }, []);

  const nav = (page: Route["page"], label: string, icon: string) => (
    <button title={label} className={`nav-item${route.page === page || (page === "projects" && route.page === "editor") ? " active" : ""}`} onClick={() => go({ page } as Route)}>
      <Icon name={icon} size={18} />
      <span className="nav-text">{label}</span>
    </button>
  );

  return (
    <div className={`shell${collapsed ? " collapsed" : ""}`}>
      <nav className="sidebar" aria-label="Main">
        <div className="brand">
          <img className="brand-mark" src="/logo.svg" alt="" />
          <span className="nav-text">
            <Wordmark />
          </span>
        </div>
        <button className="btn primary block new-btn" style={{ marginBottom: 14 }} onClick={() => go({ page: "new" })} title="New video">
          <Icon name="plus" size={18} />
          <span className="nav-text">New video</span>
        </button>
        {nav("projects", "Projects", "folder")}
        {nav("models", "Models", "cpu")}
        <div className="spacer" />
        {nav("settings", "Settings", "settings")}
        <button className="nav-item collapse-btn" onClick={() => setCollapsed(!collapsed)} title={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
          <Icon name="sidebar" size={18} />
          <span className="nav-text">Collapse</span>
        </button>
      </nav>
      <main className="main">
        {/* Status only appears when something needs attention. */}
        <StatusBanner health={health} openModels={() => go({ page: "models" })} />
        {route.page === "projects" && <ProjectsPage open={(id) => go({ page: "editor", id })} />}
        {route.page === "new" && <NewVideoPage created={(id) => go({ page: "editor", id })} />}
        {route.page === "editor" && <EditorPage id={route.id} events={events} back={() => go({ page: "projects" })} />}
        {route.page === "models" && <ModelsPage />}
        {route.page === "settings" && <SettingsPage />}
      </main>
      <JobDock jobs={health?.jobs ?? []} events={events} open={(id) => go({ page: "editor", id })} />
    </div>
  );
}
