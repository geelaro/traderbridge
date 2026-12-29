import { ConfigurationScope } from "./configuration";
import { routeChange } from "./navigation";
import { loadView } from "./components/loadView";
import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import "./workspace.css";
import "./theme.css";
import PageBoundary from "./components/PageBoundary";

try {
  if (localStorage.getItem("traderbridge.theme") === "dark") document.documentElement.dataset.theme = "dark";
} catch { /* Storage can be disabled. */ }

const WealthPage = loadView(() => import("./wealth/WealthPage"));

const root = createRoot(document.getElementById("root")!);
let sequence = 0;
let current = location.pathname + location.search;
let stopRestore: (() => void) | undefined;

function renderRoute(event?: Event) {
  const next = location.pathname + location.search;
  if (event?.type === "popstate" && next === current) return;
  current = next;
  stopRestore?.();
  const wealth = location.pathname.replace(/\/$/, "") === "/wealth";
  if (wealth) document.title = "TraderBridge | 投资总览";
  // Remount local forms, dialogs and API subscriptions on every page change.
  root.render(
    <React.StrictMode key={++sequence}>
      {wealth ? <PageBoundary><ConfigurationScope><WealthPage /></ConfigurationScope></PageBoundary> : <App />}
    </React.StrictMode>,
  );
  if (!event) return;
  window.scrollTo({top: 0, behavior: "instant"});
  const y = event.type === "popstate" ? history.state?.dashboardScroll : 0;
  if (!y) return;
  const observer = new ResizeObserver(() => {
    window.scrollTo({top: y, behavior: "instant"});
    if (window.scrollY >= y) cancel();
  });
  const timer = window.setTimeout(cancel, 2000);
  function cancel() {
    observer.disconnect();
    window.clearTimeout(timer);
    window.removeEventListener("wheel", cancel);
    window.removeEventListener("touchstart", cancel);
    window.removeEventListener("keydown", cancel);
  }
  stopRestore = cancel;
  observer.observe(document.body);
  window.addEventListener("wheel", cancel);
  window.addEventListener("touchstart", cancel);
  window.addEventListener("keydown", cancel);
}

window.addEventListener("popstate", renderRoute);
window.addEventListener(routeChange, renderRoute);
renderRoute();
