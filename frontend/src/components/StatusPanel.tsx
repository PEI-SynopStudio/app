import type { ReactNode } from "react";

interface StatusPanelProps {
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
}

/** Where something stands (waiting, failed, nothing yet), with what the user can do about it. */
export function StatusPanel({ title, children, actions }: StatusPanelProps) {
  return (
    <div className="ingestion-status">
      <div role="status">
        <p className="ingestion-status__title">{title}</p>
        {children && <p className="ingestion-status__text">{children}</p>}
      </div>
      {actions && <div className="ingestion-status__actions">{actions}</div>}
    </div>
  );
}