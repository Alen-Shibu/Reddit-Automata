"use client";

import { ChangeEvent, FormEvent, useCallback, useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

type Opportunity = {
  id: number;
  source: string;
  title: string;
  url: string;
  status: string;
  category?: string;
  match_score?: number;
  best_cv?: string;
  match?: { explanation?: string; matching_skills?: string[]; missing_skills?: string[] };
  classification?: { summary?: string; explanation?: string; compensation_details?: string; legitimacy?: string };
};
type CV = { id: number; name: string; created_at: string };
type Notice = { opportunity_id: number; status: string; attempts: number; sent_at?: string; last_error?: string };
type Usage = { model: string; status: string; request_count: number; estimated_tokens: number; input_tokens: number; output_tokens: number; created_at: string };
type Run = { id: number; status: string; collected: number; classified: number; notified: number; started_at: string };

export default function Home() {
  const [items, setItems] = useState<Opportunity[]>([]);
  const [cvs, setCvs] = useState<CV[]>([]);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [usage, setUsage] = useState<Usage[]>([]);
  const [source, setSource] = useState("");
  const [category, setCategory] = useState("");
  const [minimum, setMinimum] = useState("0");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [uploadName, setUploadName] = useState("");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [message, setMessage] = useState("");

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    const params = new URLSearchParams();
    if (source) params.set("source", source);
    if (category) params.set("category", category);
    if (Number(minimum) > 0) params.set("min_score", minimum);
    try {
      const [opps, cvList, notificationList, runList, geminiUsage] = await Promise.all([
        fetch(`${API}/opportunities?${params}`).then(readResponse),
        fetch(`${API}/cv-profiles`).then(readResponse),
        fetch(`${API}/history/notifications`).then(readResponse),
        fetch(`${API}/history/runs`).then(readResponse),
        fetch(`${API}/usage/gemini`).then(readResponse),
      ]);
      setItems(opps);
      setCvs(cvList);
      setNotices(notificationList);
      setRuns(runList);
      setUsage(geminiUsage);
    } catch {
      setError("Could not reach the local API. Start the backend and refresh this page.");
    } finally {
      setLoading(false);
    }
  }, [source, category, minimum]);

  useEffect(() => { void loadData(); }, [loadData]);

  async function handleFile(event: ChangeEvent<HTMLInputElement>) {
    setUploadFile(event.target.files?.[0] ?? null);
  }

  async function uploadCV(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!uploadFile || !uploadName.trim()) return;
    const form = new FormData();
    form.append("name", uploadName.trim());
    form.append("file", uploadFile);
    try {
      const response = await fetch(`${API}/cv-profiles`, { method: "POST", body: form });
      if (!response.ok) throw new Error(await response.text());
      setMessage("CV encrypted and added.");
      setUploadName("");
      setUploadFile(null);
      await loadData();
    } catch {
      setMessage("CV upload failed. Check that the API is running and CV_ENCRYPTION_KEY is set.");
    }
  }

  async function removeCV(id: number) {
    if (!window.confirm("Remove this CV profile?")) return;
    try {
      const response = await fetch(`${API}/cv-profiles/${id}`, { method: "DELETE" });
      if (!response.ok) throw new Error("Delete failed");
      setMessage("CV profile removed.");
      await loadData();
    } catch {
      setMessage("Could not remove this CV profile.");
    }
  }

  const notifiedCount = notices.filter((notice) => notice.status === "sent").length;
  const pendingCount = notices.filter((notice) => notice.status === "pending").length;

  return (
    <main className="shell">
      <header className="topbar">
        <a className="brand" href="#top"><span className="brand-mark">OR</span><span>Opportunity Radar<small>PERSONAL TRACKER</small></span></a>
        <button className="refresh" onClick={() => void loadData()} aria-label="Refresh data">↻ <span>Refresh</span></button>
      </header>

      <section className="hero" id="top">
        <div><p className="eyebrow">YOUR NEXT OPPORTUNITY</p><h1>Find work that<br /><em>fits your story.</em></h1><p className="hero-copy">A quiet, hourly search across Reddit and GitHub. The best matches come straight to ntfy.</p></div>
        <div className="hero-note"><span className="pulse" /> SCANNER STATUS <strong>Runs every hour</strong><small>Next updates appear after a workflow run.</small></div>
      </section>

      <section className="stats" aria-label="Tracker summary">
        <div className="stat-card"><span>VISIBLE OPPORTUNITIES</span><strong>{items.length}</strong><small>Based on your current filters</small></div>
        <div className="stat-card"><span>ALERTS SENT</span><strong>{notifiedCount}</strong><small>Through your ntfy topic</small></div>
        <div className="stat-card"><span>ALERTS TO RETRY</span><strong>{pendingCount}</strong><small>Retried during the next run</small></div>
        <div className="stat-card"><span>CV PROFILES</span><strong>{cvs.length}</strong><small>Best fit chosen automatically</small></div>
      </section>

      <section className="content-grid">
        <div className="opportunity-section">
          <div className="section-heading"><div><p className="eyebrow">THE SHORTLIST</p><h2>Opportunities</h2></div><span className="small-count">{items.length} shown</span></div>
          <div className="filters">
            <label>Source<select value={source} onChange={(event) => setSource(event.target.value)}><option value="">All sources</option><option value="reddit">Reddit</option><option value="github">GitHub</option></select></label>
            <label>Category<select value={category} onChange={(event) => setCategory(event.target.value)}><option value="">All categories</option>{["freelance", "contract", "part-time", "full-time", "internship", "paid bounty", "one-time project", "short-term task"].map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
            <label>Minimum match<select value={minimum} onChange={(event) => setMinimum(event.target.value)}><option value="0">Any score</option><option value="40">40%+</option><option value="60">60%+</option><option value="80">80%+</option></select></label>
          </div>

          {error && <div className="notice error">{error}</div>}
          {message && <div className="notice" role="status">{message}<button onClick={() => setMessage("")}>Dismiss</button></div>}
          {loading ? <div className="empty">Loading your shortlist…</div> : items.length === 0 ? <div className="empty"><span className="empty-icon">✳</span><strong>No opportunities yet</strong><p>New matches will appear here once the scanner collects and reviews posts.</p></div> : (
            <div className="opportunity-list">
              {items.map((item) => <article className="opportunity-card" key={item.id}>
                <div className="card-top"><span className={`source-pill ${item.source}`}>{item.source}</span><span className={`score ${item.match_score !== undefined && item.match_score >= 60 ? "good" : ""}`}>{item.match_score ?? "—"}<small>%</small></span></div>
                <h3><a href={item.url} target="_blank" rel="noreferrer">{item.title}</a></h3>
                <div className="badges"><span>{item.category || "Awaiting review"}</span>{item.classification?.compensation_details && <span>{item.classification.compensation_details}</span>}{item.best_cv && <span>Best CV: {item.best_cv}</span>}</div>
                <p className="summary">{item.classification?.summary || "This item is waiting for classification."}</p>
                <div className="match-details"><span>{item.match?.explanation || item.classification?.explanation || item.status}</span>
                  {item.match?.matching_skills?.length ? <small>Matches: {item.match.matching_skills.join(", ")}</small> : null}
                  {item.match?.missing_skills?.length ? <small className="muted">Missing: {item.match.missing_skills.join(", ")}</small> : null}
                </div>
                <div className="card-bottom"><span>{item.source === "reddit" ? "Reddit" : "GitHub"} · Original post</span><a href={item.url} target="_blank" rel="noreferrer">Open opportunity ↗</a></div>
              </article>)}
            </div>
          )}
        </div>

        <aside className="sidebar">
          <section className="side-card cv-card"><div className="section-heading compact"><div><p className="eyebrow">YOUR PROFILES</p><h2>CV library</h2></div><span className="count-bubble">{cvs.length}</span></div>
            <p className="side-copy">Each opportunity is compared with every active CV. Your best fit is picked automatically.</p>
            <div className="cv-list">{cvs.map((cv) => <div className="cv-row" key={cv.id}><span className="file-icon">PDF</span><span className="cv-name">{cv.name}<small>Encrypted profile</small></span><button className="remove" onClick={() => void removeCV(cv.id)} aria-label={`Remove ${cv.name}`}>×</button></div>)}{cvs.length === 0 && <p className="empty-inline">Add your first CV to start matching.</p>}</div>
            <form className="upload-form" onSubmit={uploadCV}><label>Profile name<input value={uploadName} onChange={(event) => setUploadName(event.target.value)} placeholder="e.g. Python CV" required /></label><label className="file-label">PDF file<input type="file" accept="application/pdf,.pdf" onChange={handleFile} required /></label><button className="primary-button" disabled={!uploadFile}>Add encrypted CV <span>＋</span></button></form>
            <small className="privacy-note">CV contents are encrypted on this computer before saving.</small>
          </section>

          <section className="side-card activity-card"><div className="section-heading compact"><div><p className="eyebrow">RECENT ACTIVITY</p><h2>Notifications</h2></div></div>
            {notices.slice(0, 5).length === 0 ? <p className="empty-inline">No notifications yet.</p> : notices.slice(0, 5).map((notice) => <div className="activity-row" key={notice.opportunity_id}><span className={`activity-dot ${notice.status}`} /><span>Opportunity #{notice.opportunity_id}<small>{notice.status === "sent" ? "Sent to ntfy" : `${notice.attempts} retry attempt${notice.attempts === 1 ? "" : "s"}`}</small></span><b>{notice.status}</b></div>)}
            <p className="eyebrow run-label">SCANNER RUNS</p>
            {runs.slice(0, 4).map((run) => <div className="run-row" key={run.id}><span>#{run.id} · {new Date(run.started_at).toLocaleString()}</span><b>{run.collected} new · {run.classified} reviewed</b></div>)}
            {runs.length === 0 && <p className="empty-inline">No completed scans yet.</p>}
          </section>

          <section className="side-card usage-card"><div className="section-heading compact"><div><p className="eyebrow">AI USAGE</p><h2>Gemini activity</h2></div></div><p className="side-copy">Model: {usage[0]?.model || "Not configured"}</p><div className="usage-totals"><div><strong>{usage.reduce((total, row) => total + row.request_count, 0)}</strong><small>recent requests</small></div><div><strong>{usage.filter((row) => row.status === "quota").length}</strong><small>quota pauses</small></div></div><p className="usage-note">Estimated tokens: {usage.reduce((total, row) => total + row.estimated_tokens, 0).toLocaleString()}</p></section>
        </aside>
      </section>
      <footer>Built for a calmer job search <span>·</span> Data stays in your private tracker</footer>
    </main>
  );
}

async function readResponse(response: Response) {
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
}
