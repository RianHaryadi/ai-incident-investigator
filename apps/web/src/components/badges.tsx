import type { ReactNode } from "react";

import type {
  IncidentStatus,
  InvestigationStatus,
  Severity,
} from "../lib/api";

type Tone = "slate" | "sky" | "amber" | "orange" | "red" | "green" | "violet";

const TONE_CLASSES: Record<Tone, string> = {
  slate: "border-slate-700 bg-slate-800/70 text-slate-300",
  sky: "border-sky-800 bg-sky-950/60 text-sky-300",
  amber: "border-amber-800 bg-amber-950/60 text-amber-300",
  orange: "border-orange-800 bg-orange-950/60 text-orange-300",
  red: "border-red-900 bg-red-950/60 text-red-300",
  green: "border-emerald-900 bg-emerald-950/60 text-emerald-300",
  violet: "border-violet-900 bg-violet-950/60 text-violet-300",
};

export function Badge({
  children,
  tone = "slate",
}: {
  children: ReactNode;
  tone?: Tone;
}) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium capitalize ${TONE_CLASSES[tone]}`}
    >
      {children}
    </span>
  );
}

const SEVERITY_TONES: Record<Severity, Tone> = {
  debug: "slate",
  info: "sky",
  warning: "amber",
  error: "orange",
  critical: "red",
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  return <Badge tone={SEVERITY_TONES[severity]}>{severity}</Badge>;
}

const INCIDENT_STATUS_TONES: Record<IncidentStatus, Tone> = {
  open: "amber",
  investigating: "sky",
  resolved: "green",
  closed: "slate",
};

export function IncidentStatusBadge({ status }: { status: IncidentStatus }) {
  return <Badge tone={INCIDENT_STATUS_TONES[status]}>{status}</Badge>;
}

const INVESTIGATION_STATUS_TONES: Record<InvestigationStatus, Tone> = {
  queued: "amber",
  running: "sky",
  completed: "green",
  failed: "red",
};

export function InvestigationStatusBadge({
  status,
}: {
  status: InvestigationStatus;
}) {
  return (
    <Badge tone={INVESTIGATION_STATUS_TONES[status]}>{status}</Badge>
  );
}
