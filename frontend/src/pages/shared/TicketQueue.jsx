import { useState } from "react";
import { api, useFetch } from "../../api";
import { Banner, Empty, Loading, PageHead, Pill, Stat, money, when } from "../../components/ui";

/** Questions the AI handed over. The student's record is attached, so answer from the list instead of a queue. */
export default function TicketQueue() {
  const [filter, setFilter] = useState("open");
  const st = useFetch(`/tickets/?status=${filter}`);
  const [drafts, setDrafts] = useState({});
  const [error, setError] = useState("");

  async function answer(t) {
    setError("");
    try {
      await api(`/tickets/${t.id}/respond/`, { method: "POST", body: { response: drafts[t.id] || "" } });
      setDrafts((d) => ({ ...d, [t.id]: "" }));
      st.reload();
    } catch (e) {
      setError(e.message);
    }
  }

  const rows = st.data || [];
  return (
    <>
      <PageHead title="Student questions" sub="Answer from the list. Waivers and exceptions still go through Approvals, where a decision is recorded." />
      <div className="grid">
        <Stat label={filter === "open" ? "Waiting" : "Answered"} value={rows.length} tone={filter === "open" && rows.length ? "a" : "g"} />
      </div>
      <div className="row start" style={{ marginBottom: 12 }}>
        {["open", "answered"].map((s) => (
          <button key={s} className={`sm${filter === s ? " on" : ""}`} onClick={() => setFilter(s)}>
            {s === "open" ? "Waiting" : "Answered"}
          </button>
        ))}
      </div>
      <Banner>{error}</Banner>
      {st.loading && !st.data ? <Loading state={st} /> : st.error ? <Loading state={st} /> : rows.length === 0 ? <Empty>Nothing here.</Empty> : (
        rows.map((t) => {
          const c = t.context || {};
          return (
            <div key={t.id} className={`card t-${t.status === "open" ? "a" : "g"}`}>
              <div className="row">
                <b>{t.student.name} · {t.student.reg_no}</b>
                <Pill cls={t.status === "open" ? "a" : "g"}>{t.status === "open" ? "Waiting" : "Answered"}</Pill>
              </div>
              <div className="note">{t.student.program} · asked {when(t.created_at)}</div>
              <p style={{ margin: "8px 0" }}>{t.question}</p>

              <div className="row start" style={{ gap: 6, marginBottom: 6 }}>
                {c.gpa !== undefined && c.gpa !== null && <span className="pill n">GPA {c.gpa}</span>}
                {c.year && <span className="pill n">Year {c.year}, Sem {c.semester}</span>}
                {c.credits_passed !== undefined && <span className="pill n">{c.credits_passed}/{c.credits_required} credits</span>}
                {c.fees_balance > 0 && <span className="pill r">Fees {money(c.fees_balance)}</span>}
                {(c.failed_units || []).length > 0 && <span className="pill r">Failed {c.failed_units.join(", ")}</span>}
                {(c.marks_not_final || []).length > 0 && <span className="pill a">Marks not final {c.marks_not_final.join(", ")}</span>}
              </div>
              {t.ai_answer && <p className="note">The assistant said: {t.ai_answer}{t.citations.length ? ` (rules: ${t.citations.join(", ")})` : ""}</p>}

              {t.status === "open" ? (
                <>
                  <textarea
                    placeholder="Your answer to the student"
                    value={drafts[t.id] || ""}
                    onChange={(e) => setDrafts({ ...drafts, [t.id]: e.target.value })}
                  />
                  <div className="row-actions" style={{ marginTop: 8 }}>
                    <button className="btn" disabled={(drafts[t.id] || "").trim().length < 5} onClick={() => answer(t)}>Send answer</button>
                  </div>
                </>
              ) : (
                <div className="box g">{t.response}<div className="note">{t.responded_by} · {when(t.answered_at)}</div></div>
              )}
            </div>
          );
        })
      )}
    </>
  );
}
