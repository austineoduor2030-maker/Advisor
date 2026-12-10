import { useState } from "react";
import { useFetch } from "../../api";
import { Loading, PageHead, Stat } from "../../components/ui";

const LOADS = [12, 15, 18, 21, 24];

/** "What if I pass these units?" Estimates when you can finish, and lists what you can still take. */
export default function WhatIf() {
  const [load, setLoad] = useState(18);
  const [assume, setAssume] = useState([]);
  const qs = new URLSearchParams({ load: String(load) });
  if (assume.length) qs.set("assume", assume.join(","));
  const st = useFetch(`/student/whatif/?${qs.toString()}`);

  if (st.loading && !st.data) return <Loading state={st} />;
  if (st.error) return <Loading state={st} />;
  const d = st.data;
  const p = d.projection;
  const toggle = (code) => setAssume((a) => (a.includes(code) ? a.filter((c) => c !== code) : [...a, code]));

  const headline = p.already_complete
    ? "You already meet the credit and core requirements on record."
    : p.semesters_after_this_one === 0
      ? `You can finish this semester (${p.finish_label}) if you pass what you are registered for.`
      : `You can finish in ${p.finish_label}, ${p.semesters_after_this_one} semester(s) after this one.`;

  return (
    <>
      <PageHead title="Graduation what-if" sub="An estimate from your record. Staff confirm clearance; this only helps you plan." />
      <div className="card t-g">
        <h2>{headline}</h2>
        {p.chain_length > 1 && (
          <p className="note">A prerequisite chain of {p.chain_length} units sets the minimum: each link needs its own semester.</p>
        )}
        <label htmlFor="load">Credits you plan to take each semester</label>
        <select id="load" value={load} onChange={(e) => setLoad(Number(e.target.value))}>
          {LOADS.map((l) => <option key={l} value={l}>{l} credits</option>)}
        </select>
      </div>

      <div className="grid">
        <Stat label="Credits passed" value={`${d.passed_credits} / ${d.required_credits}`} bar={(100 * d.passed_credits) / d.required_credits} />
        <Stat label="Registered this semester" value={`${d.in_progress_credits} credits`} />
        <Stat label="Still needed" value={`${p.credits_still_needed} credits`} tone={p.credits_still_needed ? "a" : "g"} />
        <Stat label="Core credits outstanding" value={`${p.core_credits_outstanding}`} tone={p.core_credits_outstanding ? "a" : "g"} />
      </div>

      <div className="two-col">
        <div className="card">
          <h2>Units you can take now</h2>
          <p className="note">Tick units to see how passing them changes the estimate.</p>
          {d.available.length === 0 && !assume.length ? <p className="mu">Nothing else is open to you right now.</p> : null}
          {d.available.map((u) => (
            <label key={u.code} className="unit-line" style={{ cursor: "pointer" }}>
              <span>
                <input type="checkbox" checked={assume.includes(u.code)} onChange={() => toggle(u.code)} /> <b>{u.code}</b> {u.title}
                {u.is_core && <span className="pill n" style={{ marginLeft: 6 }}>Core</span>}
              </span>
              <span className="note">{u.credits} cr</span>
            </label>
          ))}
          {assume.length > 0 && (
            <p className="note">Assuming you pass: {d.assumed.join(", ")}. <button className="sm" onClick={() => setAssume([])}>Clear</button></p>
          )}
        </div>
        <div className="card">
          <h2>Locked until a prerequisite is passed</h2>
          {d.locked.length === 0 ? <p className="mu">No locked units.</p> : d.locked.map((u) => (
            <div className="unit-line" key={u.code}>
              <span><b>{u.code}</b> {u.title}</span>
              <span className="pill r">needs {u.missing.join(", ")}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="box a">
        <b>Assumptions behind this estimate</b>
        <ul style={{ margin: "6px 0 0 18px" }}>{d.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
      </div>
    </>
  );
}
