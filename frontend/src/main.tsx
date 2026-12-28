import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import "./workspace.css";
import PageBoundary from "./components/PageBoundary";

const WealthPage = React.lazy(() => import("./wealth/WealthPage"));

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {window.location.pathname.replace(/\/$/, "") === "/wealth" ? <PageBoundary><WealthPage /></PageBoundary> : <App />}
  </React.StrictMode>,
);
