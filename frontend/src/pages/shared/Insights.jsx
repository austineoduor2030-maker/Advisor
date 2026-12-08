import { useState } from "react";
import { useFetch } from "../../api";
import { Empty, Loading, PageHead, Stat, when } from "../../components/ui";

function Bars({ rows, label }) {
  const top = Math.max(1, ...rows.map((r) => r.count));
  if (rows.length === 0) return <p className="mu">Nothing yet.</p>;
  return rows.map((r) => (
    <div className="hbar" key={r[label]}>
      <span>{r[label]}</span>
      <div className="bar"><i style={{ width: `${(100 * r.count) / top}%` }} /></div>
      <b>{r.count}</b>
    </div>
  ));
}

/** Are the queues shrinking, and where are the rules unclear? No student names appear here. */
export default function Insights() {
  const [days, setDays] = useState(30);
  const st = useFetch(`/insights/?days=${days}`);
  if (st.loading && !st.data) return <Loading state={st} />;
  if (st.error) return <Loading state={st} />;
  const d = st.data;
  const pct = (v) => (v === null ? "n/a" : `${v}%`);

  return (
    <>
      <PageHead title="Insights" sub="What students ask, how much the assistant settles on its own, and where the rules need work." />
      <div className="row start" style={{ marginBottom: 12 }}>
        {[7, 30, 90].map((n) => (
          <button key={n} className={`sm${days === n ? " on" : ""}`} onClick={() => setDays(n)}>Last {n} days</button>
        ))}
      </div>
      <div className="grid">
        <Stat label="Questions asked" value={d.questions} />
        <Stat label="Settled without staff" value={pct(d.ai_resolution_percent)} bar={d.ai_resolution_percent || 0} tone={d.ai_resolution_percent >= 70 ? "g" : d.questions ? "a" : undefined} />
        <Stat label="Rated helpful" value={pct(d.helpful_percent)} tone={d.helpful_percent !== null && d.helpful_percent < 60 ? "r" : undefined} />
        <Stat label="Questions waiting" value={d.tickets.open} tone={d.tickets.open ? "a" : "g"} />
        <Stat label="Avg. staff reply" value={d.tickets.avg_response_hours === null ? "n/a" : `${d.tickets.avg_response_hours} h`} />
        <Stat label="Appointments booked" value={d.appointments_upcoming} />
      </div>
      <p className="note">Helpful rate is based on {d.rated} rating(s).</p>

      <div className="two-col">
        <div className="card">
          <h2>What students ask about</h2>
          <Bars rows={d.by_intent} label="intent" />
        </div>
        <div className="card">
          <h2>Rules that come up most</h2>
          <Bars rows={d.top_rules} label="code" />
        </div>
      </div>
      <div className="card">
        <h2>Units asked about most</h2>
        <Bars rows={d.top_units} label="code" />
      </div>

      <h2>Where the assistant was unsure</h2>
      <p className="note">Recent questions that fell outside the records or were marked not helpful. Use them to add rules or fix wording.</p>
      {d.unclear.length === 0 ? <Empty>Nothing flagged in this period.</Empty> : (
        <div className="tw">
          <table>
            <thead><tr><th>Question</th><th>Why flagged</th><th>When</th></tr></thead>
            <tbody>
              {d.unclear.map((u, i) => (
                <tr key={i}>
                  <td>{u.question}</td>
                  <td><span className={`pill ${u.reason === "Marked not helpful" ? "r" : "a"}`}>{u.reason}</span></td>
                  <td>{when(u.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
