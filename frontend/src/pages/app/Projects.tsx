import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { Link } from "react-router";
import { IconPlus, IconSearch } from "../../components/Icons";
import { StatusBadge } from "../../components/StatusBadge";
import { Waveform } from "../../components/Waveform";
import { usePageEnter } from "../../hooks/useMotion";
import { DURATION, EASE, Flip, gsap, prefersReducedMotion, useGSAP } from "../../lib/gsap";
import { PATHS, projectPath } from "../../lib/paths";
import {
  fetchProjects,
  PROJECT_STATUSES,
  PROJECT_TITLE_MAX_LENGTH,
  type ProjectListQuery,
  type ProjectStatus,
  type ProjectSummary,
} from "../../lib/projects";
import { formatDate, plural, seedFrom } from "../../lib/utils";

type Filter = "all" | ProjectStatus;

const ALL = "all" as const;
const THUMB_BARS = 36;
/** Waits this long after the last key press before searching, so typing doesn't send a request per letter. */
const SEARCH_DELAY_MS = 300;

const MESSAGES = {
  loading: "Loading your projects…",
  loadFailed: "Your projects couldn't be loaded. Check your connection and try again.",
  loadMoreFailed: "More projects couldn't be loaded. Try again.",
  empty: "You don't have any projects yet.",
  noMatch: "No projects match your search.",
} as const;

type Load =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "ready"; items: ProjectSummary[]; total: number };

/** The signed-in user's project library (GET /projects): search by title, filter by status, most recent first. */
export function Projects() {
  const pageRef = useRef<HTMLDivElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const layoutState = useRef<ReturnType<typeof Flip.getState> | null>(null);
  // Bumped by every new search, so a late "Load more" answer for an older one is dropped.
  const generation = useRef(0);
  const [filter, setFilter] = useState<Filter>(ALL);
  // What is typed, and the search sent once typing pauses.
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [version, setVersion] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreFailed, setLoadMoreFailed] = useState(false);

  usePageEnter(pageRef);

  // FLIP: the layout is captured before new results are shown; after the render the cards slide from their
  // old places to the new ones, and the ones that come in fade and scale in (on the first load, all of them).
  useGSAP(
    () => {
      const state = layoutState.current;
      layoutState.current = null;
      if (!state || prefersReducedMotion()) return;
      Flip.from(state, {
        targets: gsap.utils.toArray<HTMLElement>("[data-flip-id]", gridRef.current),
        duration: DURATION.base,
        ease: EASE.inOut,
        onEnter: (elements) =>
          gsap.fromTo(
            elements,
            { autoAlpha: 0, scale: 0.96 },
            { autoAlpha: 1, scale: 1, duration: DURATION.base, ease: EASE.out },
          ),
      });
    },
    { scope: gridRef, dependencies: [load] },
  );

  const listQuery: ProjectListQuery = { q: search, status: filter === ALL ? undefined : filter };
  const isFiltered = filter !== ALL || search !== "";

  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(query.trim()), SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [query]);

  // The first page of each search; the request of a search that was replaced is aborted.
  useEffect(() => {
    const controller = new AbortController();
    generation.current += 1;
    fetchProjects({ q: search, status: filter === ALL ? undefined : filter }, controller.signal).then(
      (page) => {
        if (controller.signal.aborted) return;
        layoutState.current = cardLayout(gridRef.current);
        setLoadMoreFailed(false);
        setLoad({ status: "ready", items: page.items, total: page.total });
      },
      () => {
        if (!controller.signal.aborted) setLoad({ status: "failed" });
      },
    );
    return () => controller.abort();
  }, [filter, search, version]);

  async function loadMore() {
    if (load.status !== "ready" || loadingMore) return;
    const current = generation.current;
    setLoadingMore(true);
    setLoadMoreFailed(false);
    try {
      const page = await fetchProjects({ ...listQuery, offset: load.items.length });
      if (current !== generation.current) return;
      layoutState.current = cardLayout(gridRef.current);
      setLoad((previous) =>
        previous.status === "ready"
          ? { status: "ready", items: appendNew(previous.items, page.items), total: page.total }
          : previous,
      );
    } catch {
      if (current === generation.current) setLoadMoreFailed(true);
    } finally {
      setLoadingMore(false);
    }
  }

  function changeFilter(event: ChangeEvent<HTMLSelectElement>) {
    setFilter(event.target.value as Filter);
  }

  function changeQuery(event: ChangeEvent<HTMLInputElement>) {
    setQuery(event.target.value);
  }

  function clearFilters() {
    setFilter(ALL);
    setQuery("");
    setSearch("");
  }

  function retry() {
    setLoad({ status: "loading" });
    setVersion((current) => current + 1);
  }

  const subtitle = subtitleOf(load, isFiltered);

  return (
    <div className="page" ref={pageRef}>
      <header className="page-header" data-enter>
        <div>
          <h1 className="page-title">Projects</h1>
          {subtitle && <p className="page-subtitle">{subtitle}</p>}
        </div>
        <Link to={PATHS.newProject} className="btn btn--primary">
          <IconPlus /> New Project
        </Link>
      </header>

      <div className="toolbar" data-enter>
        <label className="toolbar__filter">
          <span className="sr-only">Filter by status</span>
          <select className="input" value={filter} onChange={changeFilter}>
            <option value={ALL}>All statuses</option>
            {PROJECT_STATUSES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>

        <label className="search">
          <span className="sr-only">Search projects</span>
          <IconSearch />
          <input
            className="input"
            type="search"
            placeholder="Search…"
            maxLength={PROJECT_TITLE_MAX_LENGTH}
            value={query}
            onChange={changeQuery}
          />
        </label>
      </div>

      {load.status === "failed" ? (
        <div className="empty" role="alert">
          <p>{MESSAGES.loadFailed}</p>
          <button type="button" className="btn btn--ghost btn--sm" onClick={retry}>
            Try again
          </button>
        </div>
      ) : (
        <div className="project-grid" ref={gridRef} aria-busy={load.status === "loading"}>
          {load.status === "ready" &&
            load.items.map((project) => <ProjectCard key={project.id} project={project} />)}
        </div>
      )}

      {load.status === "ready" && load.items.length === 0 && (
        <div className="empty">
          <p>{isFiltered ? MESSAGES.noMatch : MESSAGES.empty}</p>
          {isFiltered ? (
            <button type="button" className="btn btn--ghost btn--sm" onClick={clearFilters}>
              Clear filters
            </button>
          ) : (
            <Link to={PATHS.newProject} className="btn btn--ghost btn--sm">
              Create your first project
            </Link>
          )}
        </div>
      )}

      {load.status === "ready" && load.items.length < load.total && (
        <div className="load-more">
          {loadMoreFailed && (
            <p className="form-error" role="alert">
              {MESSAGES.loadMoreFailed}
            </p>
          )}
          <button type="button" className="btn btn--ghost" disabled={loadingMore} onClick={() => void loadMore()}>
            {loadingMore ? "Loading…" : "Load more"}
          </button>
        </div>
      )}
    </div>
  );
}

/** Where each card is now, so the next results can slide from there (FLIP). */
function cardLayout(grid: HTMLElement | null): ReturnType<typeof Flip.getState> {
  return Flip.getState(gsap.utils.toArray<HTMLElement>("[data-flip-id]", grid));
}


function subtitleOf(load: Load, isFiltered: boolean): string | null {
  if (load.status === "loading") return MESSAGES.loading;
  if (load.status === "failed") return null;
  const count = plural(load.total, "project", "projects");
  return isFiltered ? `${count} found` : `${count} in your library`;
}

/** The next page without the projects already shown: one changed in between moves up to the first page. */
function appendNew(shown: ProjectSummary[], next: ProjectSummary[]): ProjectSummary[] {
  const ids = new Set(shown.map((project) => project.id));
  return [...shown, ...next.filter((project) => !ids.has(project.id))];
}

function ProjectCard({ project }: { project: ProjectSummary }) {
  return (
    <Link to={projectPath(project.id)} className="project-card" data-flip-id={project.id}>
      <div className="project-card__thumb surface-dark">
        <Waveform bars={THUMB_BARS} seed={seedFrom(project.id)} />
      </div>
      <div className="project-card__body">
        <h2 className="project-card__title">{project.title}</h2>
        <div className="project-card__meta">
          <span>{plural(project.clip_count, "clip", "clips")}</span>
          <span aria-hidden="true">·</span>
          <span>{formatDate(project.updated_at)}</span>
          <StatusBadge status={project.status} />
        </div>
      </div>
    </Link>
  );
}