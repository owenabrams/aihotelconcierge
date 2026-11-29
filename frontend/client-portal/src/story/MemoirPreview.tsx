import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { getMemoirPreview, getMemoirStatus, memoirDownloadUrl, requestMemoir } from "../api";
import type { MemoirPreview as MemoirPreviewData, MemoirStatus } from "../types";

export function MemoirPreview({ caseId }: { caseId: string }): ReactElement {
  const [status, setStatus] = useState<MemoirStatus | null>(null);
  const [preview, setPreview] = useState<MemoirPreviewData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [requesting, setRequesting] = useState(false);
  useEffect(() => { let alive = true; void getMemoirStatus(caseId).then(async (next) => {
    if (!alive) return; setStatus(next);
    if (next.version) setPreview(await getMemoirPreview(caseId, next.version));
  }).catch((err) => alive && setError(err instanceof Error ? err.message : "Could not load memoir")); return () => { alive = false; }; }, [caseId]);
  if (error) return <p className="honest">{error}</p>;
  if (!status || status.state === "queued" || status.state === "generating") return <p className="honest">Your source preview is saved. PDF download will be available once this edition is ready.</p>;
  if (!preview) return <article className="posttrip-card"><p className="honest">Your memoir has not been requested yet.</p>
    {status.source_revision && <button type="button" className="btn-primary" disabled={requesting} onClick={() => {
      setRequesting(true); void requestMemoir(caseId, status.source_revision!, crypto.randomUUID()).then(() => getMemoirStatus(caseId)).then(setStatus)
        .catch((err) => setError(err instanceof Error ? err.message : "Could not request memoir")).finally(() => setRequesting(false));
    }}>{requesting ? "Requesting…" : "Create my memoir"}</button>}</article>;
  return <article className="posttrip-card" data-component-id="memoir-web-preview"><h3 className="serif">{preview.cover_title}</h3>
    <p>Edition {preview.version}{preview.generated_at ? ` · generated ${new Date(preview.generated_at).toLocaleDateString()}` : ""}</p>
    <ol>{preview.chapters.map((chapter) => <li key={chapter.id}>{chapter.title}{chapter.location_hidden ? " · location kept private" : ""}</li>)}</ol>
    <a className="btn-primary" href={memoirDownloadUrl(caseId)} download>Download PDF</a>
  </article>;
}
