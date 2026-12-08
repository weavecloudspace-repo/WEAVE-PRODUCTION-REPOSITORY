/* eslint-disable react-refresh/only-export-components -- standalone browser fixture entry */
import { lazy, StrictMode, Suspense, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import DashboardStartupBoundary from "../../../src/components/layout/DashboardStartupBoundary";
import DashboardStartupNavigate from "../../../src/components/layout/DashboardStartupNavigate";
import { useDashboardStartupPending } from "../../../src/components/layout/dashboardStartupContext";
import LoadingState from "../../../src/components/shared/LoadingState";
import "../../../src/index.css";

let state = { session: "pending", access: "pending", records: "pending", summary: "pending", next: "ready" };
document.documentElement.dataset.theme = new URLSearchParams(window.location.search).has("dark") ? "dark" : "light";
const observers = new Set();
const subscribe = (fn) => { observers.add(fn); return () => observers.delete(fn); };
const getState = () => state;
const useFixture = () => useSyncExternalStore(subscribe, getState);
const controls = {
  set(key, value) {
    state = { ...state, [key]: value };
    observers.forEach((fn) => fn());
  },
};
window.weaveBootTest = controls;

function DataRequest({ name }) {
  const value = useFixture()[name];
  useDashboardStartupPending(value === "pending");
  return null;
}
function DataGates() {
  const { records, summary } = useFixture();
  const ready = records !== "pending" && summary !== "pending";
  return (
    <>
      <DataRequest name="records" />
      {summary !== "cancelled" ? <DataRequest name="summary" /> : null}
      {ready ? (
        <main>
          <h1>{records === "error" ? "Fixture data failed" : "Fixture dashboard ready"}</h1>
          {records === "error" ? <button type="button" onClick={() => controls.set("records", "ready")}>Retry data</button> : null}
        </main>
      ) : null}
    </>
  );
}

const routeCode = new Promise((resolve) => { controls.resolveCode = () => resolve({ default: DataGates }); });
const LazyData = lazy(() => routeCode);
function AccessGate() {
  const { access } = useFixture();
  useDashboardStartupPending(access === "pending");
  if (access === "pending") return null;
  if (access === "denied") return <DashboardStartupNavigate to="/login" replace />;
  return <Suspense fallback={<LoadingState label="Loading lazy test route" startup />}><LazyData /></Suspense>;
}
function SessionGate() {
  const { session } = useFixture();
  useDashboardStartupPending(session === "pending");
  if (session === "pending") return null;
  if (session === "error") return <main><h1>Fixture session restoration failed</h1></main>;
  return <AccessGate />;
}
function Shell() {
  const navigate = useNavigate();
  const [portalWorked, setPortalWorked] = useState(false);
  return (
    <>
      <nav><button type="button" onClick={() => navigate("/admin/next")}>Open another page</button></nav>
      {createPortal(
        <div style={{ position: "fixed", top: 5, right: 5, zIndex: 2147483647 }}>
          <button type="button" onClick={() => setPortalWorked(true)}>Portal action</button>
          {portalWorked ? <p>Portal action worked</p> : null}
        </div>, document.body,
      )}
      <SessionGate />
    </>
  );
}
function Later() {
  const { next } = useFixture();
  return (
    <main>
      <h1>Next page</h1>
      <button type="button" onClick={() => controls.set("next", "pending")}>Refresh section</button>
      {next === "pending" ? <LoadingState label="Refreshing fixture section" startup /> : null}
    </main>
  );
}

createRoot(document.querySelector("#root")).render(
  <StrictMode>
    <MemoryRouter initialEntries={["/admin/dashboard"]}>
      <DashboardStartupBoundary>
        <Routes>
          <Route path="/admin/dashboard" element={<Shell />} />
          <Route path="/admin/next" element={<Later />} />
          <Route path="/login" element={<main><h1>Fixture login</h1></main>} />
        </Routes>
      </DashboardStartupBoundary>
    </MemoryRouter>
  </StrictMode>,
);
