import { useState } from "react";
import { api, useFetch } from "../../api";
import { Banner, Empty, Loading, PageHead, Pill, when } from "../../components/ui";

const day = (iso) => new Date(iso).toLocaleDateString("en-KE", { weekday: "long", day: "numeric", month: "short" });
const hour = (iso) => new Date(iso).toLocaleTimeString("en-KE", { hour: "2-digit", minute: "2-digit" });

export default function Appointments() {
  const st = useFetch("/student/appointments/");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");

  async function book(slot) {
    setError("");
    setOk("");
    try {
      await api("/student/appointments/", { method: "POST", body: { slot_id: slot.id, note } });
      setOk(`Booked with ${slot.host} on ${day(slot.starts_at)} at ${hour(slot.starts_at)}.`);
      setNote("");
    } catch (e) {
      setError(e.message);
    }
    st.reload();
  }

  async function cancel(a) {
    setError("");
    setOk("");
    try {
      await api(`/student/appointments/${a.id}/`, { method: "DELETE" });
      setOk("Appointment cancelled. The slot is free for someone else.");
    } catch (e) {
      setError(e.message);
    }
    st.reload();
  }

  if (st.loading && !st.data) return <Loading state={st} />;
  if (st.error) return <Loading state={st} />;
  const { slots, mine } = st.data;
  const upcoming = mine.filter((a) => a.upcoming);
  const byDay = slots.reduce((acc, s) => {
    const k = day(s.starts_at);
    (acc[k] = acc[k] || []).push(s);
    return acc;
  }, {});

  return (
    <>
      <PageHead title="Book an advisor" sub="For things the assistant cannot decide, such as waivers and special cases. Pick a time instead of queuing." />
      <Banner>{error}</Banner>
      <Banner kind="g">{ok}</Banner>

      <div className="card">
        <h2>Your appointment</h2>
        {upcoming.length === 0 ? <p className="mu">You have no upcoming appointment.</p> : upcoming.map((a) => (
          <div key={a.id} className="unit-line">
            <span><b>{day(a.starts_at)}, {hour(a.starts_at)}</b> with {a.host}{a.topic ? ` · ${a.topic}` : ""}{a.note ? <span className="note"> · {a.note}</span> : null}</span>
            <button className="sm" onClick={() => cancel(a)}>Cancel</button>
          </div>
        ))}
      </div>

      <div className="card">
        <h2>Available times</h2>
        <label htmlFor="note">What is it about? (optional)</label>
        <input id="note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder="e.g. Prerequisite waiver for CIT 305" />
        {slots.length === 0 ? <Empty>No open times right now. Ask the assistant, or check again later.</Empty> : (
          Object.entries(byDay).map(([d, list]) => (
            <div key={d} style={{ marginTop: 12 }}>
              <b>{d}</b>
              <div className="row start" style={{ marginTop: 6 }}>
                {list.map((s) => (
                  <button key={s.id} className="chip" onClick={() => book(s)} title={s.topic || ""}>
                    {hour(s.starts_at)} · {s.host}
                  </button>
                ))}
              </div>
            </div>
          ))
        )}
      </div>

      {mine.some((a) => !a.upcoming) && (
        <>
          <h2>Past appointments</h2>
          <div className="tw">
            <table>
              <thead><tr><th>When</th><th>With</th><th>Status</th></tr></thead>
              <tbody>
                {mine.filter((a) => !a.upcoming).map((a) => (
                  <tr key={a.id}>
                    <td>{when(a.starts_at)}</td>
                    <td>{a.host}</td>
                    <td><Pill cls={a.status === "done" ? "g" : "n"}>{a.status === "done" ? "Done" : "Missed"}</Pill></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
