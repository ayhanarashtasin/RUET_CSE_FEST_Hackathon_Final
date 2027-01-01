import { useState, type FormEvent } from "react";
import {
  ArrowRight,
  Eye,
  EyeOff,
  LockKeyhole,
  Mail,
  ShieldCheck,
} from "lucide-react";
import { api, session, type User } from "../lib/api";
import { Brand } from "../ui";
import City from "./City";

export default function Login({ onLogin }: { onLogin: (u: User) => void }) {
  const [register, toggle] = useState(false);
  const [show, reveal] = useState(false);
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    wait(true);
    fail("");
    const { email, password, bank_id } = Object.fromEntries(
      new FormData(e.currentTarget),
    );
    try {
      if (register)
        await api("auth/signup", "POST", { email, password, bank_id });
      const result = await api<{ token: string; user: User }>(
        "auth/login",
        "POST",
        { email, password },
      );
      sessionStorage.setItem(session, result.token);
      onLogin(result.user);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <div className="entry">
      <section>
        <Brand />
        <form onSubmit={submit}>
          <h1>{register ? "Request access" : "Sign in"}</h1>
          <p>
            {register
              ? "An administrator reviews each officer request."
              : "Access your bank or administrator workspace."}
          </p>
          {register && (
            <label>
              Bank
              <select name="bank_id" required defaultValue="">
                <option disabled value="">
                  Select your bank
                </option>
                {["BCB", "DOEL", "NEON", "OHB", "SKY"].map((b) => (
                  <option key={b}>{b}</option>
                ))}
              </select>
            </label>
          )}
          <label>
            Email address
            <div className="field">
              <Mail size={19} />
              <input
                required
                autoComplete="username"
                name="email"
                type="email"
                placeholder="you@bank.com"
                maxLength={254}
              />
            </div>
          </label>
          <label htmlFor="password">Password</label>
          <div className="field">
            <LockKeyhole size={19} />
            <input
              id="password"
              required
              name="password"
              type={show ? "text" : "password"}
              autoComplete={register ? "new-password" : "current-password"}
              minLength={register ? 8 : 1}
              maxLength={256}
              placeholder={
                register ? "At least 8 characters" : "Enter your password"
              }
            />
            <button
              type="button"
              className="plain"
              aria-label={show ? "Hide password" : "Show password"}
              onClick={() => reveal(!show)}
            >
              {show ? <EyeOff size={19} /> : <Eye size={19} />}
            </button>
          </div>
          {error && <p role="alert">{error}</p>}
          <button className="primary" disabled={busy}>
            {busy ? "Working…" : register ? "Request access" : "Sign in"}{" "}
            <ArrowRight size={19} />
          </button>
          <div className="switch">
            {register ? "Already registered?" : "New bank officer?"}{" "}
            <button
              className="plain"
              disabled={busy}
              type="button"
              onClick={() => {
                toggle(!register);
                reveal(false);
                fail("");
              }}
            >
              {register ? "Sign in" : "Request access"}
            </button>
          </div>
        </form>
        <div className="foot">
          <ShieldCheck size={17} /> Authorized personnel only
        </div>
      </section>
      <aside>
        <City />
        <div className="caption">
          <div className="eyebrow">Byte City</div>
          <h2>
            Fraud investigation
            <br /> & response
          </h2>
        </div>
      </aside>
    </div>
  );
}
