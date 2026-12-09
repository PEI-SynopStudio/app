import { projectStatusLabel, type ProjectStatus } from "../lib/projects";

export function StatusBadge({ status }: { status: ProjectStatus }) {
  return <span className={`badge badge--${status}`}>{projectStatusLabel(status)}</span>;
}