import { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import {
  LogOut,
  Users,
  FolderOpen,
  ShieldCheck,
  Landmark,
  Activity as Pulse,
  TriangleAlert,
  Coins,
  BookOpen,
  Megaphone,
} from "lucide-react";
import { api, session, type User } from "./lib/api";
import { Brand } from "./ui";
import { Documents, Notices } from "./pages/Library";
import { Activity, Cost } from "./pages/Operations";
import Login from "./pages/Login";
import { Worklist, CasePage } from "./pages/Cases";
import { Access } from "./pages/Access";
import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "@fontsource/ibm-plex-sans/latin-700.css";
import "@fontsource/noto-sans-bengali/bengali-400.css";
import "./styles.css";

function logout() {
  sessionStorage.removeItem(session);
  location.replace(location.pathname);
}
function App() {
  const [user, set] = useState<User>();
  const [loading, wait] = useState(!!sessionStorage.getItem(session));
  const [route, go] = useState(location.hash.slice(1));
  useEffect(() => {
    function change() {
      go(location.hash.slice(1));
      window.scrollTo(0, 0);
    }
    async function check() {
      if (!sessionStorage.getItem(session)) return;
      try {
        set(await api<User>("auth/me"));
      } catch {
        if (!sessionStorage.getItem(session)) set(undefined);
      } finally {
        wait(false);
      }
    }
    function revoke() {
      sessionStorage.removeItem(session);
      set(undefined);
      wait(false);
    }
    if (!user) check();
    window.addEventListener("hashchange", change);
    window.addEventListener("access-change", revoke);
    window.addEventListener("access-recheck", check);
    const timer = window.setInterval(() => {
      if (user && restricted(user)) check();
    }, 5000);
    return () => {
      window.removeEventListener("hashchange", change);
      window.removeEventListener("access-change", revoke);
      window.removeEventListener("access-recheck", check);
      clearInterval(timer);
    };
  }, [user?.id, user?.status, user?.bank_status]);
  if (loading) return <div className="empty">Checking access…</div>;
  if (!user) return <Login onLogin={set} />;
  const admin = user.role === "admin";
  const [page, id, origin] = route.split("/");
  const menu = admin
    ? ([
        ["people", "People", Users],
        ["banks", "Banks", Landmark],
        ["activity", "Activity", Pulse],
        ["failures", "Failures", TriangleAlert],
        ["cost", "Model cost", Coins],
      ] as const)
    : ([
        ["cases", "Worklist", FolderOpen],
        ["documents", "Documents", BookOpen],
        ["notices", "Notices", Megaphone],
      ] as const);
  const inspectOrigin =
    origin === "activity" || origin === "failures" ? origin : "cost";
  const current =
    admin && page === "inspect"
      ? inspectOrigin
      : menu.find(([key]) => key === page)?.[0] || menu[0][0];
  const detail = id && /^\d+$/.test(id);
  function content() {
    if (admin) {
      if (page === "inspect" && detail)
        return <CasePage admin id={id} from={inspectOrigin} />;
      if (page === "cost") return <Cost />;
      if (page === "activity" || page === "failures")
        return <Activity failures={page === "failures"} />;
      return <Access banks={page === "banks"} />;
    }
    if (page === "documents") {
      let initial = "";
      try {
        initial = decodeURIComponent(id || "");
      } catch {
        /* malformed bookmark */
      }
      return <Documents initial={initial} />;
    }
    if (page === "notices") return <Notices />;
    return page === "cases" && detail ? <CasePage id={id} /> : <Worklist />;
  }
  const isSuspended = [user.status, user.bank_status].includes("suspended");
  return (
    <>
      <header>
        <div className="wrap">
          <Brand />
          <div className="identity">
            <strong>
              {admin ? "Administrator" : user.bank_id + " officer"}
            </strong>
            <span>{user.email}</span>
          </div>
          <button onClick={logout} aria-label="Sign out">
            <LogOut size={17} />
            <span className="hidden sm:inline">Sign out</span>
          </button>
        </div>
      </header>
      {restricted(user) ? (
        <main className="wrap">
          <section className="panel waiting">
            {isSuspended ? (
              <TriangleAlert size={38} className="warn" />
            ) : (
              <ShieldCheck size={38} />
            )}
            <h1>{isSuspended ? "Access suspended" : "Approval pending"}</h1>
            <p>
              Your account is {user.status}.
              {!admin && user.bank_id
                ? ` Portal access for ${user.bank_id} is ${user.bank_status}.`
                : ""}
            </p>
            <p>
              {isSuspended
                ? "Contact an administrator to restore access."
                : !admin
                  ? "Both approvals are required. This page updates automatically."
                  : "This page updates automatically."}
            </p>
          </section>
        </main>
      ) : (
        <>
          <nav>
            <div className="wrap">
              {menu.map(([key, label, Icon]) => (
                <a
                  key={key}
                  href={"#" + key}
                  aria-current={current === key ? "page" : undefined}
                >
                  <Icon size={17} />
                  {label}
                </a>
              ))}
            </div>
          </nav>
          <main className="wrap" key={route}>
            {content()}
          </main>
        </>
      )}
    </>
  );
}
function restricted(u: User) {
  return (
    u.status !== "approved" ||
    (u.role === "officer" && u.bank_status !== "approved")
  );
}
createRoot(document.getElementById("root")!).render(<App />);
