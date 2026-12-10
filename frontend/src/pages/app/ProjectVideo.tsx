import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { FormSection } from "../../components/FormSection";
import { IconArrowLeft } from "../../components/Icons";
import { ProjectVideoPanel } from "../../components/ProjectVideoPanel";
import { usePageEnter } from "../../hooks/useMotion";
import { ApiError, HTTP_STATUS } from "../../lib/api";
import { readIngestion, type Job, type TechnicalMetadata } from "../../lib/ingestion";
import { PATHS } from "../../lib/paths";
import { fetchProject, type Project } from "../../lib/projects";

const MESSAGES = {
  loading: "Loading the project…",
  missing: "This project does not exist or has been removed.",
  loadFailed: "The project couldn't be loaded. Check your connection and try again.",
} as const;

type Load =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "failed" }
  | { status: "ready"; project: Project; job: Job | null; metadata: TechnicalMetadata | null };

/** The project's video: importing it (upload or link) and where its ingestion stands (FR02). */
export function ProjectVideo() {
  const { projectId = "" } = useParams();
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchProject(projectId), readIngestion(projectId)]).then(
      ([project, overview]) => {
        if (cancelled) return;
        setLoad({ status: "ready", project, job: overview?.job ?? null, metadata: overview?.metadata ?? null });
      },
      (error: unknown) => {
        if (cancelled) return;
        const missing = error instanceof ApiError && error.status === HTTP_STATUS.notFound;
        setLoad({ status: missing ? "missing" : "failed" });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [projectId, version]);

  const reload = useCallback(() => setVersion((current) => current + 1), []);

  if (load.status === "loading") {
    return (
      <div className="page page--narrow" aria-busy="true">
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
              Try again
            </button>
          ) : (
            <Link to={PATHS.app} className="btn btn--ghost btn--sm">
              Back to Projects
            </Link>
          )}
        </div>
      </div>
    );
  }
  return <VideoView key={load.project.id} {...load} onReload={reload} />;
}

interface VideoViewProps {
  project: Project;
  job: Job | null;
  metadata: TechnicalMetadata | null;
  onReload: () => void;
}

function VideoView({ project, job, metadata, onReload }: VideoViewProps) {
  const pageRef = useRef<HTMLDivElement>(null);

  usePageEnter(pageRef);

  return (
    <div className="page page--narrow" ref={pageRef}>
      <header className="page-header" data-enter>
        <div>
          <Link to={PATHS.app} className="back-link">
            <IconArrowLeft /> Projects
          </Link>
          <h1 className="page-title">{project.title}</h1>
          <p className="page-subtitle">The long video this project's clips are cut from.</p>
        </div>
      </header>
      <div className="form">
        <FormSection id="video" title="Video">
          <ProjectVideoPanel projectId={project.id} job={job} metadata={metadata} onReload={onReload} />
        </FormSection>
      </div>
    </div>
  );
}
