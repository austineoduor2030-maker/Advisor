import { useState } from "react";
import { api, useFetch } from "../../api";
import { Banner, Empty, Loading, PageHead, Pill, Stat, when } from "../../components/ui";

/** Offer time slots for students to book, instead of walk-in queues. */
export default function HostAppointments() {
  const st = useFetch("/appointments/");
  const [form, setForm] = useState({ starts_at: "", minutes: 20, count: 4, topic: "" });
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  async function add(e) {
    e.preventDefault();
    setError("");
    setOk("");
    try {
      const made = await api("/appointments/", {
        method: "POST",
        body: { starts_at: form.starts_at, minutes: Number(form.minutes), count: Number(form.count), topic: form.topic },
      });
      setOk(`${made.length} slot(s) added.`);
      st.reload();
    } catch (x) {
      setError(x.message);
    }
  }

  async function remove(a) {
    setError("");
    try {
      await api(`/appointments/${a.id}/`, { method: "DELETE" });
      st.reload();
    } catch (x) {
      setError(x.message);
    }
  }

  async function done(a) {
    setError("");
    try {
      await api(`/appointments/${a.id}/done/`, { method: "POST" });
      st.reload();
    } catch (x) {
      setError(x.message);
    }
  }

  const rows = st.data || [];
  const booked = rows.filter((a) => a.status === "booked").length;
  const open = rows.filter((a) => a.status === "open").length;

  return (
    <>
      <PageHead title="Appointments" sub="Add time slots. Students book them, so cases that need a person are scheduled, not queued." />
      <div className="grid">
        <Stat label="Booked" value={booked} tone={booked ? "a" : undefined} />
        <Stat label="Open slots" value={open} tone={open ? "g" : "r"} />
      </div>
      <form className="card" onSubmit={add}>
        <h2>Add slots</h2>
        <Banner>{error}</Banner>
        <Banner kind="g">{ok}</Banner>
        <div className="row start" style={{ alignItems: "flex-end" }}>
          <div>
            <label htmlFor="when">First slot starts</label>
            <input id="when" type="datetime-local" value={form.starts_at} onChange={set("starts_at")} required />
          </div>
          <div>
            <label htmlFor="mins">Minutes each</label>
            <select id="mins" value={form.minutes} onChange={set("minutes")}>
              {[10, 15, 20, 30, 45, 60].map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="count">Back-to-back slots</label>
            <select id="count" value={form.count} onChange={set("count")}>
              {[1, 2, 3, 4, 6, 8, 12].map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </div>
        </div>
        <label htmlFor="topic">Topic (optional)</label>
        <input id="topic" value={form.topic} onChange={set("topic")} maxLength={120} placeholder="e.g. Waivers and exceptions" />
        <div style={{ marginTop: 12 }}>
          <button className="btn" disabled={!form.starts_at}>Add slots</button>
        </div>
      </form>

      <h2>Your slots</h2>
      {st.loading && !st.data ? <Loading state={st} /> : st.error ? <Loading state={st} /> : rows.length === 0 ? <Empty>No slots yet.</Empty> : (
        <div className="tw">
          <table>
            <thead><tr><th>When</th><th>Length</th><th>Student</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.id}>
                  <td>{when(a.starts_at)}{a.topic ? <div className="note">{a.topic}</div> : null}</td>
                  <td>{a.minutes} min</td>
                  <td>{a.student ? <><b>{a.student.name}</b><div className="note">{a.student.reg_no}{a.note ? ` · ${a.note}` : ""}</div></> : <span className="mu">free</span>}</td>
                  <td><Pill cls={a.status === "open" ? "g" : a.status === "booked" ? "a" : "n"}>{a.status === "open" ? "Open" : a.status === "booked" ? "Booked" : "Done"}</Pill></td>
                  <td>
                    {a.status === "open" && <button className="sm" onClick={() => remove(a)}>Remove</button>}
                    {a.status === "booked" && <button className="sm" onClick={() => done(a)}>Mark done</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
