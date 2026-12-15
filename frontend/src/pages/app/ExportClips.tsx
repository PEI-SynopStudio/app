import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { ClipExportCard } from "../../components/ClipExportCard";
import { ExportNotice } from "../../components/ExportNotice";
import { IconArrowLeft } from "../../components/Icons";
import { useClipExports } from "../../hooks/useClipExports";
import { useClipRenders, type ClipRenderState } from "../../hooks/useClipRenders";
import { usePageEnter } from "../../hooks/useMotion";
import { ApiError, HTTP_STATUS } from "../../lib/api";
import { isJobActive, readClips, type Clip } from "../../lib/clips";
import { PATHS, projectClipsPath } from "../../lib/paths";
import { fetchProject, type Project } from "../../lib/projects";

const MESSAGES = {
  loading: "Loading the approved clips…",
  missing: "This project does not exist or has been removed.",
  loadFailed: "The clips couldn't be loaded. Check your connection and try again.",
  tryAgain: "Try again",
  backToProjects: "Back to Projects",
  proposals: "Clip proposals",
  title: "Export",
  subtitle:
    "Download each approved clip in 16:9 and 9:16, with its subtitles (WebVTT) and its metadata.json, which says where each part comes from in the original and what the AI wrote. Download links are temporary and renewed while this page is open.",
  empty: "No approved clips yet. Only clips you approve can be exported.",
  review: "Review the clips",
  listLabel: "Approved clips",
} as const;

// Separates clip IDs in the key of the ready list (IDs are UUIDs).
const ID_SEPARATOR = " ";

type Load =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "failed" }
  | { status: "ready"; project: Project; clips: Clip[] };

/** The export page of a project (FR19, T4.24): the approved clips' files, after the publishing notice. */
export function ExportClips() {
  const { projectId = "" } = useParams();
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchProject(projectId), readClips(projectId)]).then(
      ([project, list]) => {
        // Only approved clips are exported (FR15).
        const clips = list.clips.filter((clip) => clip.status === "approved");
        if (!cancelled) setLoad({ status: "ready", project, clips });
      },
      (error: unknown) => {
        if (cancelled) return;
        // 422: the address holds something that isn't a project ID.
        const missing =
          error instanceof ApiError &&
          (error.status === HTTP_STATUS.notFound || error.status === HTTP_STATUS.unprocessable);
        setLoad({ status: missing ? "missing" : "failed" });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [projectId, version]);

  const reload = useCallback(() => {
    setLoad({ status: "loading" });
    setVersion((current) => current + 1);
  }, []);

  if (load.status === "loading") {
    return (
      <div className="page" aria-busy="true">
        <p className="field__hint">{MESSAGES.loading}</p>
      </div>
    );
  }
  if (load.status !== "ready") {
    return (
      <div className="page">
        <div className="empty">
          <p>{load.status === "missing" ? MESSAGES.missing : MESSAGES.loadFailed}</p>
          {load.status === "failed" ? (
            <button type="button" className="btn btn--ghost btn--sm" onClick={reload}>
              {MESSAGES.tryAgain}
            </button>
          ) : (
            <Link to={PATHS.app} className="btn btn--ghost btn--sm">
              {MESSAGES.backToProjects}
            </Link>
          )}
        </div>
      </div>
    );
  }
  return <ExportView key={load.project.id} project={load.project} clips={load.clips} />;
}

interface ExportViewProps {
  project: Project;
  clips: Clip[];
}

function ExportView({ project, clips }: ExportViewProps) {
  const pageRef = useRef<HTMLDivElement>(null);
  const clipIds = useMemo(() => clips.map((clip) => clip.id), [clips]);
  const renders = useClipRenders(project.id, clipIds);
  // A stable list of the clips whose files are made, so the exports are read only when it changes.
  const readyKey = clipIds.filter((clipId) => isReady(renders.renders[clipId])).join(ID_SEPARATOR);
  const readyIds = useMemo(() => (readyKey ? readyKey.split(ID_SEPARATOR) : []), [readyKey]);
  const downloads = useClipExports(project.id, readyIds);

  usePageEnter(pageRef);

  return (
    <div className="page" ref={pageRef}>
      <header className="page-header" data-enter>
        <div>
          <Link to={projectClipsPath(project.id)} className="back-link">
            <IconArrowLeft /> {MESSAGES.proposals}
          </Link>
          <h1 className="page-title">{MESSAGES.title}</h1>
          <p className="page-subtitle">{MESSAGES.subtitle}</p>
        </div>
      </header>

      <div data-enter>
        <ExportNotice />
      </div>

      {clips.length === 0 ? (
        <div className="empty" data-enter>
          <p>{MESSAGES.empty}</p>
          <Link to={projectClipsPath(project.id)} className="btn btn--primary btn--sm">
            {MESSAGES.review}
          </Link>
        </div>
      ) : (
        <ol className="export-list" aria-label={MESSAGES.listLabel} data-enter>
          {clips.map((clip) => (
            <li key={clip.id}>
              <ClipExportCard
                clip={clip}
                number={clip.position + 1}
                language={project.language}
                ready={isReady(renders.renders[clip.id])}
                render={renders.renders[clip.id]}
                download={downloads.exports[clip.id]}
                onRender={() => renders.start(clip.id)}
                onReloadRender={() => renders.refresh(clip.id)}
                onReloadDownload={() => downloads.refresh(clip.id)}
              />
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

/** A clip can be exported once its video files are made and no new render of it runs. */
function isReady(state: ClipRenderState | undefined): boolean {
  return state !== undefined && state.files.length > 0 && !(state.job !== null && isJobActive(state.job));
}