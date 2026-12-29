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

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {window.location.pathname.replace(/\/$/, "") === "/wealth" ? <PageBoundary><WealthPage /></PageBoundary> : <App />}
  </React.StrictMode>,
);
