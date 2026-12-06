import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { SessionProvider, useSession } from "./session";
import { Logo } from "./components/ui";
import LoginPage from "./pages/Login";
import OverviewPage from "./pages/Overview";
import IncidentsPage from "./pages/Incidents";
import IncidentPage from "./pages/IncidentView";
import FleetPage from "./pages/Fleet";
import AssetPage from "./pages/AssetView";
import OnCallPage from "./pages/OnCall";
import BacktestsPage from "./pages/Backtests";
import BacktestPage from "./pages/BacktestView";
import ModelPage from "./pages/Model";
import SystemPage from "./pages/System";

function Shell() {
  const { me, openIncidents, signOut } = useSession();
  if (!me) return <LoginPage />;
  return (
    <div className="shell">
      <nav className="nav" aria-label="Main">
        <div className="brand"><Logo />OpsPulse</div>
        <NavLink to="/overview">Overview</NavLink>
        <NavLink to="/incidents">Incidents {openIncidents > 0 && <span className="count">{openIncidents}</span>}</NavLink>
        <NavLink to="/fleet">Fleet</NavLink>
        <NavLink to="/oncall">On-call</NavLink>
        <div className="nav-section">Detection</div>
        <NavLink to="/backtests">Backtests</NavLink>
        <NavLink to="/model">Model report</NavLink>
        <NavLink to="/system">Platform health</NavLink>
        <div className="nav-foot">
          <div>{me.display_name}</div>
          <div className="tiny muted">{me.username} · {me.role}</div>
          <button onClick={signOut}>Sign out</button>
        </div>
      </nav>
      <main className="main">
        <Routes>
          <Route path="/" element={<Navigate to="/overview" replace />} />
          <Route path="/overview" element={<OverviewPage />} />
          <Route path="/incidents" element={<IncidentsPage />} />
          <Route path="/incidents/:id" element={<IncidentPage />} />
          <Route path="/fleet" element={<FleetPage />} />
          <Route path="/fleet/:id" element={<AssetPage />} />
          <Route path="/oncall" element={<OnCallPage />} />
          <Route path="/backtests" element={<BacktestsPage />} />
          <Route path="/backtests/:id" element={<BacktestPage />} />
          <Route path="/model" element={<ModelPage />} />
          <Route path="/system" element={<SystemPage />} />
          <Route path="*" element={<Navigate to="/overview" replace />} />
        </Routes>
      </main>
    </div>
  );
}

export default function App() {
  return <SessionProvider><Shell /></SessionProvider>;
}
