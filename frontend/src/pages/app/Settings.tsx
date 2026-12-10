import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useCurrentUser } from "../../auth/useCurrentUser";
import { ConfirmDialog } from "../../components/Dialog";
import { Field } from "../../components/Field";
import { IconTrash } from "../../components/Icons";
import { StatusBadge } from "../../components/StatusBadge";
import { Switch } from "../../components/Switch";
import { useDeleteProject } from "../../hooks/useDeleteProject";
import { usePageEnter } from "../../hooks/useMotion";
import { ApiError, HTTP_STATUS } from "../../lib/api";
import {
  deleteAccount,
  openAccountPage,
  REAUTHENTICATION_REQUIRED,
  reauthenticate,
  signOut,
  signOutEverywhere,
} from "../../lib/auth";
import { fetchNotificationSettings, updateNotificationSettings } from "../../lib/notifications";
import { confirmDeletePath, isConfirmDeleteReturn, PATHS, projectPath, QUERY } from "../../lib/paths";
import { fetchProjects, type ProjectSummary } from "../../lib/projects";
import { formatDate } from "../../lib/utils";

const EMAIL = {
  label: "Email me when a job finishes",
  hint: "One email when a video's transcript is ready and one when its clip proposals are generated, with a link to the project.",
  loading: "Loading your email setting…",
  loadFailed: "Your email setting couldn't be loaded. Check your connection and try again.",
  saveFailed: "Your email setting couldn't be saved. Try again.",
  viewAll: "View your notifications",
} as const;

type EmailSetting =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "ready"; enabled: boolean; saving: boolean };

const SIGN_OUT_FAILED = "We couldn't log you out. Check your connection and try again.";
const DELETE_BUSY = "A video is still being processed. Try again when it finishes.";
const DELETE_FAILED = "We couldn't delete your account. Please try again in a moment.";

const PROJECTS = {
  loading: "Loading your projects…",
  loadFailed: "Your projects couldn't be loaded. Check your connection and try again.",
  loadMoreFailed: "More projects couldn't be loaded. Try again.",
  none: "You have no projects.",
} as const;

type ProjectsLoad =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "ready"; items: ProjectSummary[]; total: number };

export function Settings() {
  const user = useCurrentUser();
  const pageRef = useRef<HTMLDivElement>(null);
  const [params, setParams] = useSearchParams();
  // Back from the fresh sign-in that deleting asks for: the dialog opens again and the user confirms again.
  const [deleteOpen, setDeleteOpen] = useState(() => isConfirmDeleteReturn(params));
  const [busy, setBusy] = useState(false);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  usePageEnter(pageRef);

  // Drop the flag from the address, so a reload doesn't open the dialog again.
  useEffect(() => {
    if (!isConfirmDeleteReturn(params)) return;
    setParams(
      (current) => {
        current.delete(QUERY.confirmDelete);
        return current;
      },
      { replace: true },
    );
  }, [params, setParams]);

  // On success the browser leaves the page, so busy stays set.
  async function handleSignOut(everywhere: boolean) {
    if (busy) return;
    setBusy(true);
    setSessionError(null);
    try {
      await (everywhere ? signOutEverywhere() : signOut());
    } catch {
      setSessionError(SIGN_OUT_FAILED);
      setBusy(false);
    }
  }

  // Delete the account; without a recent sign-in, ask for the password and come back here to confirm again.
  // Source: backend DELETE /auth/me; MS3 §1.4.3; T4.25.
  async function handleDelete() {
    if (busy) return;
    setBusy(true);
    setDeleteError(null);
    try {
      await deleteAccount();
    } catch (error) {
      if (
        error instanceof ApiError &&
        error.status === HTTP_STATUS.forbidden &&
        error.detail === REAUTHENTICATION_REQUIRED
      ) {
        reauthenticate(confirmDeletePath());
        return;
      }
      setDeleteOpen(false);
      setDeleteError(error instanceof ApiError && error.status === HTTP_STATUS.conflict ? DELETE_BUSY : DELETE_FAILED);
      setBusy(false);
    }
  }

  return (
    <div className="page page--narrow" ref={pageRef}>
      <header className="page-header" data-enter>
        <div>
          <h1 className="page-title">Settings</h1>
          <p className="page-subtitle">Manage your profile, session, projects and account.</p>
        </div>
      </header>

      <section className="settings-section" aria-labelledby="profile-title" data-enter>
        <div>
          <h2 className="settings-section__title" id="profile-title">
            Profile
          </h2>
          <p className="settings-section__desc">Your name, email and password are managed on your account page.</p>
        </div>
        <div className="settings-section__body">
          <Field label="Name" name="name" value={user.name} readOnly />
          <Field label="Email" name="email" type="email" value={user.email} readOnly />
          <div className="settings-actions">
            <button type="button" className="btn btn--primary" onClick={openAccountPage}>
              Edit on account page
            </button>
          </div>
        </div>
      </section>

      <NotificationsSection />

      <section className="settings-section" aria-labelledby="session-title" data-enter>
        <div>
          <h2 className="settings-section__title" id="session-title">
            Session
          </h2>
          <p className="settings-section__desc">Log out on this device, or on every device where you're signed in.</p>
        </div>
        <div className="settings-section__body">
          {sessionError && (
            <p className="form-error" role="alert">
              {sessionError}
            </p>
          )}
          <div className="settings-actions">
            <button type="button" className="btn btn--ghost" disabled={busy} onClick={() => handleSignOut(false)}>
              Log out
            </button>
            <button type="button" className="btn btn--ghost" disabled={busy} onClick={() => handleSignOut(true)}>
              Log out of all devices
            </button>
          </div>
        </div>
      </section>

      <ProjectsSection />

      <section className="settings-section" aria-labelledby="delete-title" data-enter>
        <div>
          <h2 className="settings-section__title" id="delete-title">
            Delete account
          </h2>
          <p className="settings-section__desc">Permanently remove your account and everything in it.</p>
        </div>
        <div className="settings-section__body">
          <p className="settings-note">
            Your videos, supporting files, transcripts and clips are deleted from our servers. Billing and audit
            records are kept for 12 months for legal compliance.
          </p>
          {deleteError && (
            <p className="form-error" role="alert">
              {deleteError}
            </p>
          )}
          <button
            type="button"
            className="btn btn--danger-ghost"
            disabled={busy}
            onClick={() => setDeleteOpen(true)}
          >
            <IconTrash /> Delete account
          </button>
        </div>
      </section>

      <ConfirmDialog
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        onConfirm={handleDelete}
        title="Delete your account?"
        description={
          <>
            <p>
              This permanently deletes <strong>{user.email}</strong> and all your projects. Download any clips you
              want to keep first.
            </p>
            <p>For your security, you may be asked to enter your password again. This can't be undone.</p>
          </>
        }
        confirmLabel="Delete account"
        confirmPhrase="DELETE"
      />
    </div>
  );
}

// The one notification setting: whether the finished transcription and clip generation also go by email.
// Source: T4.39 (optional email, off by default, one switch in Settings > Notifications);
// backend GET and PATCH /notifications/settings.
function NotificationsSection() {
  const [setting, setSetting] = useState<EmailSetting>({ status: "loading" });
  const [saveFailed, setSaveFailed] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let active = true;
    fetchNotificationSettings().then(
      (settings) => {
        if (active) setSetting({ status: "ready", enabled: settings.email_enabled, saving: false });
      },
      () => {
        if (active) setSetting({ status: "failed" });
      },
    );
    return () => {
      active = false;
    };
  }, [version]);

  function retry() {
    setSetting({ status: "loading" });
    setVersion((current) => current + 1);
  }

  // The switch moves at once; a save that fails puts it back.
  async function toggleEmail() {
    if (setting.status !== "ready" || setting.saving) return;
    const enabled = !setting.enabled;
    setSaveFailed(false);
    setSetting({ status: "ready", enabled, saving: true });
    try {
      const saved = await updateNotificationSettings({ email_enabled: enabled });
      setSetting({ status: "ready", enabled: saved.email_enabled, saving: false });
    } catch {
      setSetting({ status: "ready", enabled: !enabled, saving: false });
      setSaveFailed(true);
    }
  }

  return (
    <section className="settings-section" aria-labelledby="notifications-title" data-enter>
      <div>
        <h2 className="settings-section__title" id="notifications-title">
          Notifications
        </h2>
        <p className="settings-section__desc">
          Notifications always appear under the bell. Choose whether some also go to your email.
        </p>
      </div>
      <div className="settings-section__body">
        {setting.status === "loading" && <p className="field__hint">{EMAIL.loading}</p>}
        {setting.status === "failed" && (
          <>
            <p className="form-error" role="alert">
              {EMAIL.loadFailed}
            </p>
            <div className="settings-actions">
              <button type="button" className="btn btn--ghost btn--sm" onClick={retry}>
                Try again
              </button>
            </div>
          </>
        )}
        {setting.status === "ready" && (
          <Switch
            checked={setting.enabled}
            onChange={() => void toggleEmail()}
            label={EMAIL.label}
            hint={EMAIL.hint}
          />
        )}
        {saveFailed && (
          <p className="form-error" role="alert">
            {EMAIL.saveFailed}
          </p>
        )}
        <Link to={PATHS.notifications} className="back-link">
          {EMAIL.viewAll}
        </Link>
      </div>
    </section>
  );
}

// The user's projects, each with a button that deletes it and everything in it; the audit records stay.
// Source: US34; MS3 §1.4.3; T4.25 (projects are deleted from Settings).
function ProjectsSection() {
  const [load, setLoad] = useState<ProjectsLoad>({ status: "loading" });
  const [version, setVersion] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreFailed, setLoadMoreFailed] = useState(false);
  const [confirming, setConfirming] = useState<ProjectSummary | null>(null);
  const deletion = useDeleteProject();

  useEffect(() => {
    const controller = new AbortController();
    fetchProjects({}, controller.signal).then(
      (page) => {
        if (!controller.signal.aborted) setLoad({ status: "ready", items: page.items, total: page.total });
      },
      () => {
        if (!controller.signal.aborted) setLoad({ status: "failed" });
      },
    );
    return () => controller.abort();
  }, [version]);

  async function loadMore() {
    if (load.status !== "ready" || loadingMore) return;
    setLoadingMore(true);
    setLoadMoreFailed(false);
    try {
      const page = await fetchProjects({ offset: load.items.length });
      setLoad((previous) =>
        previous.status === "ready"
          ? { status: "ready", items: appendNew(previous.items, page.items), total: page.total }
          : previous,
      );
    } catch {
      setLoadMoreFailed(true);
    } finally {
      setLoadingMore(false);
    }
  }

  async function remove(project: ProjectSummary) {
    const removed = await deletion.remove(project.id);
    setConfirming(null);
    if (!removed) return;
    // The server has one project less too, so the next page still starts at items.length.
    setLoad((previous) =>
      previous.status === "ready"
        ? {
            status: "ready",
            items: previous.items.filter((item) => item.id !== project.id),
            total: previous.total - 1,
          }
        : previous,
    );
  }

  return (
    <>
      <section className="settings-section" aria-labelledby="projects-title" data-enter>
        <div>
          <h2 className="settings-section__title" id="projects-title">
            Projects
          </h2>
          <p className="settings-section__desc">
            Delete a project with its video, supporting files, transcripts and clips.
          </p>
        </div>
        <div className="settings-section__body">
          {deletion.error && (
            <p className="form-error" role="alert">
              {deletion.error}
            </p>
          )}
          {load.status === "loading" && <p className="field__hint">{PROJECTS.loading}</p>}
          {load.status === "failed" && (
            <>
              <p className="form-error" role="alert">
                {PROJECTS.loadFailed}
              </p>
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                onClick={() => setVersion((current) => current + 1)}
              >
                Try again
              </button>
            </>
          )}
          {load.status === "ready" && load.items.length === 0 && <p className="settings-note">{PROJECTS.none}</p>}
          {load.status === "ready" && load.items.length > 0 && (
            <ul className="settings-projects">
              {load.items.map((project) => (
                <li key={project.id} className="settings-projects__item">
                  <div className="settings-projects__info">
                    <Link to={projectPath(project.id)} className="settings-projects__title">
                      {project.title}
                    </Link>
                    <span className="settings-projects__meta">
                      <StatusBadge status={project.status} />
                      <span>Created on {formatDate(project.created_at)}</span>
                    </span>
                  </div>
                  <button
                    type="button"
                    className="btn btn--danger-ghost btn--sm"
                    disabled={deletion.deletingId !== null}
                    onClick={() => setConfirming(project)}
                  >
                    <IconTrash /> {deletion.deletingId === project.id ? "Deleting…" : "Delete"}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {load.status === "ready" && load.items.length < load.total && (
            <div className="settings-actions">
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                disabled={loadingMore}
                onClick={() => void loadMore()}
              >
                {loadingMore ? "Loading…" : "Load more"}
              </button>
              {loadMoreFailed && (
                <p className="form-error" role="alert">
                  {PROJECTS.loadMoreFailed}
                </p>
              )}
            </div>
          )}
        </div>
      </section>

      <ConfirmDialog
        open={confirming !== null}
        onClose={() => setConfirming(null)}
        onConfirm={() => {
          if (confirming) void remove(confirming);
        }}
        title="Delete this project?"
        description={
          <>
            <p>
              <strong>{confirming?.title}</strong> will be permanently deleted, along with its video, supporting
              files, transcripts and clips.
            </p>
            <p>This can't be undone.</p>
          </>
        }
        confirmLabel={deletion.deletingId !== null ? "Deleting…" : "Delete project"}
      />
    </>
  );
}

/** Pages ordered by the last change can repeat a project that changed in between; show it once. */
function appendNew(shown: ProjectSummary[], next: ProjectSummary[]): ProjectSummary[] {
  const ids = new Set(shown.map((project) => project.id));
  return [...shown, ...next.filter((project) => !ids.has(project.id))];
}
