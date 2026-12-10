import { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { HOME, useAuth } from "../auth";
import { Banner } from "../components/ui";
import { ThemeButton } from "../components/Layout";

export default function Login() {
  const { user, login } = useAuth();
  const nav = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={HOME[user.role]} replace />;

  async function submit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const u = await login(username.trim(), password);
      nav(HOME[u.role], { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-wrap">
      <section className="login-hero">
        <div>
          <div className="logo big">KSU</div>
          <h1>Kisii University</h1>
          <p>Your academic adviser. Guidance on registration, prerequisites, results and graduation, checked against your real records.</p>
          <ul className="login-points">
            <li>Every answer cites the rule behind it</li>
            <li>Nothing moves forward while data is missing or wrong</li>
            <li>Exceptions are decided by people, never by the AI</li>
          </ul>
        </div>
        <small>Kisii University · Academic adviser portal</small>
      </section>
      <section className="login-panel">
        <form className="login-card" onSubmit={submit}>
          <div className="row"><h2>Sign in</h2><ThemeButton /></div>
          <p className="sub" style={{ marginTop: 6 }}>Use your portal account.</p>
          <Banner>{error}</Banner>
          <label htmlFor="u">Registration number or username</label>
          <input id="u" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus />
          <label htmlFor="p">Password</label>
          <input id="p" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
          <button className="btn" style={{ width: "100%", marginTop: 18 }} disabled={busy || !username || !password}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
          <p className="note">Forgot your password? Contact the ICT office. Accounts are created by staff.</p>
        </form>
      </section>
    </div>
  );
}
