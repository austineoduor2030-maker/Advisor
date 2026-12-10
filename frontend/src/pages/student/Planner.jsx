import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, useFetch } from "../../api";
import { Banner, Issues, Loading, PageHead, Stat } from "../../components/ui";

/** Build next semester's plan and see every problem before registering. The server re-checks on register. */
export default function Planner() {
  const units = useFetch("/student/units/");
  const [picked, setPicked] = useState(null); // Set of unit ids; starts as what is already registered
  const [plan, setPlan] = useState(null);
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (units.data && picked === null) {
      setPicked(new Set(units.data.units.filter((u) => u.registration_id).map((u) => u.id)));
    }
  }, [units.data, picked]);

  const ids = useMemo(() => (picked ? [...picked].sort((a, b) => a - b) : []), [picked]);

  useEffect(() => {
    if (picked === null) return undefined;
    if (ids.length === 0) { setPlan(null); return undefined; }
    const t = setTimeout(() => {
      api("/student/planner/", { method: "POST", body: { unit_ids: ids } })
        .then((p) => { setPlan(p); setError(""); })
        .catch((e) => setError(e.message));
    }, 250);
    return () => clearTimeout(t);
  }, [ids, picked]);

  if (units.loading && !units.data) return <Loading state={units} />;
  if (units.error) return <Loading state={units} />;

  const list = units.data.units;
  const issuesFor = (code) => (plan ? (plan.units.find((u) => u.code === code) || { issues: [] }).issues : []);
  const toggle = (id) => {
    setOk("");
    setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  };
  const newOnes = list.filter((u) => picked && picked.has(u.id) && !u.registration_id);

  async function register() {
    setBusy(true);
    setError("");
    setOk("");
    try {
      const r = await api("/student/planner/", { method: "POST", body: { unit_ids: ids, apply: true } });
      setOk(r.registered.length ? `Registered: ${r.registered.join(", ")}.` : "Nothing new to register; these units are already on your list.");
      units.reload();
    } catch (e) {
      setError(e.message);
      if (e.data && e.data.units) setPlan(e.data);
    } finally {
      setBusy(false);
    }
  }

  const total = plan ? plan.total_credits : 0;
  const max = plan ? plan.max_credits : 24;
  const profile = plan ? plan.profile_issues : [];

  return (
    <>
      <PageHead title="Semester planner" sub="Tick the units you want. I check prerequisites, credit limit, fees and timetable clashes before you register." />
      <div className="grid">
        <Stat label="Credits in this plan" value={`${total} / ${max}`} bar={(100 * total) / max} tone={total > max ? "r" : total ? "g" : undefined} />
        <Stat label="Units ticked" value={ids.length} />
        <Stat label="New to register" value={newOnes.length} tone={newOnes.length ? "a" : undefined} />
        <Stat label="Plan status" value={!plan ? "n/a" : plan.ok && profile.length === 0 ? "Ready" : "Fix items"} tone={!plan ? undefined : plan.ok && profile.length === 0 ? "g" : "r"} />
      </div>
      <Banner>{error}</Banner>
      <Banner kind="g">{ok}</Banner>

      {plan && plan.plan_issues.length > 0 && (
        <div className="box r"><b>Problems with the plan as a whole</b><Issues issues={plan.plan_issues} /></div>
      )}
      {profile.length > 0 && (
        <div className="box a">
          {profile[0].message} <Link className="link" to="/student/profile">Open profile</Link>
        </div>
      )}

      <div className="tw">
        <table>
          <thead><tr><th></th><th>Unit</th><th>Credits</th><th>Meets</th><th>Checks</th></tr></thead>
          <tbody>
            {list.map((u) => {
              const on = picked ? picked.has(u.id) : false;
              const issues = on ? issuesFor(u.code) : [];
              return (
                <tr key={u.id}>
                  <td>
                    <input type="checkbox" checked={on} disabled={u.passed} onChange={() => toggle(u.id)} aria-label={`Select ${u.code}`} />
                  </td>
                  <td><b>{u.code}</b> {u.title}<div className="note">Year {u.year}, Semester {u.semester}{u.prerequisites.length ? ` · needs ${u.prerequisites.join(", ")}` : ""}</div></td>
                  <td>{u.credits}</td>
                  <td>{u.timeslot || <span className="mu">not set</span>}</td>
                  <td>
                    {u.passed ? <span className="pill g">Passed</span>
                      : !on ? <span className="mu">not in plan</span>
                      : issues.length === 0 ? <span className="pill g">OK</span>
                      : <Issues issues={issues} />}
                    {u.registration_id && <span className="pill n" style={{ marginLeft: 4 }}>Registered</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="row-actions">
        <button className="btn" disabled={busy || !plan || !plan.ok || profile.length > 0 || newOnes.length === 0} onClick={register}>
          Register the new units
        </button>
        <Link className="sm" to="/student/requests">Need a prerequisite waiver?</Link>
      </div>
      <p className="note">The server checks every rule again when you register, so a plan that looks fine here can still be refused if your record changed.</p>
    </>
  );
}
