import { useState } from "react";
import { api, useFetch } from "../../api";
import { Banner, Empty, Loading, PageHead, Pill, when } from "../../components/ui";

export default function Tickets() {
  const list = useFetch("/student/tickets/");
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setError("");
    setOk("");
    setBusy(true);
    try {
      await api("/student/tickets/", { method: "POST", body: { question } });
      setOk("Sent. An advisor will answer here. You will see an alert on your dashboard.");
      setQuestion("");
      list.reload();
    } catch (x) {
      setError(x.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHead title="My questions" sub="Questions the assistant could not settle go to a person. Your record is attached, so you do not repeat yourself." />
      <form className="card" onSubmit={submit}>
        <h2>Ask an advisor</h2>
        <Banner>{error}</Banner>
        <Banner kind="g">{ok}</Banner>
        <label htmlFor="q">Your question</label>
        <textarea id="q" value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={1000}
          placeholder="e.g. I missed the CAT because I was in hospital. What should I do?" />
        <div style={{ marginTop: 12 }}>
          <button className="btn" disabled={busy || question.trim().length < 5}>Send to an advisor</button>
        </div>
      </form>

      <h2>Your questions</h2>
      {list.loading || list.error ? <Loading state={list} /> : list.data.length === 0 ? <Empty>No questions yet.</Empty> : (
        list.data.map((t) => (
          <div key={t.id} className={`card t-${t.status === "answered" ? "g" : "a"}`}>
            <div className="row">
              <b>{t.question}</b>
              <Pill cls={t.status === "answered" ? "g" : "a"}>{t.status === "answered" ? "Answered" : "Waiting for an advisor"}</Pill>
            </div>
            <div className="note">Sent {when(t.created_at)}</div>
            {t.ai_answer && <p className="note">The assistant said: {t.ai_answer}</p>}
            {t.status === "answered" && (
              <div className="box g" style={{ marginTop: 8 }}>
                {t.response}
                <div className="note">{t.responded_by} · {when(t.answered_at)}</div>
              </div>
            )}
          </div>
        ))
      )}
    </>
  );
}
