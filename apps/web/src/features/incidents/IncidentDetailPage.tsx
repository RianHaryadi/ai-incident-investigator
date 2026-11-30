import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import {
  IncidentStatusBadge,
  InvestigationStatusBadge,
  SeverityBadge,
  Badge,
} from "../../components/badges";
import {
  ApiError,
  acknowledgeIncident,
  describeError,
  getIncident,
  getInvestigation,
  isAbortError,
  listIncidentInvestigations,
  resolveIncident,
  startInvestigation,
  type IncidentDetailOut,
  type InvestigationDetailOut,
  type InvestigationOut,
  type InvestigationStatus,
} from "../../lib/api";
import {
  formatConfidence,
  formatDateTime,
  shortId,
} from "../../lib/format";

const POLL_INTERVAL_MS = 2_000;

function isRunningStatus(status: InvestigationStatus): boolean {
  return status === "queued" || status === "running";
}

function toInvestigationOut(
  detail: InvestigationDetailOut,
): InvestigationOut {
  return {
    id: detail.id,
    incident_id: detail.incident_id,
    status: detail.status,
    provider: detail.provider,
    model: detail.model,
    prompt_version: detail.prompt_version,
    summary: detail.summary,
    conclusion: detail.conclusion,
    requires_human_review: detail.requires_human_review,
    error_code: detail.error_code,
    latency_ms: detail.latency_ms,
    usage: detail.usage,
    created_at: detail.created_at,
  };
}

export function IncidentDetailPage() {
  const { id = "" } = useParams<{ id: string }>();

  const [incident, setIncident] = useState<IncidentDetailOut | null>(null);
  const [incidentLoading, setIncidentLoading] = useState(true);
  const [incidentError, setIncidentError] = useState<string | null>(null);
  const [incidentRefreshKey, setIncidentRefreshKey] = useState(0);

  const [investigations, setInvestigations] = useState<InvestigationOut[]>([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const [report, setReport] = useState<InvestigationDetailOut | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);

  const [starting, setStarting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!id) {
      setIncidentError("Missing incident id");
      setIncidentLoading(false);
      return;
    }
    const controller = new AbortController();
    let active = true;

    setIncidentLoading(true);
    setIncidentError(null);

    getIncident(id, controller.signal)
      .then((response) => {
        if (!active) {
          return;
        }
        setIncident(response);
        setIncidentLoading(false);
      })
      .catch((cause: unknown) => {
        if (!active || isAbortError(cause)) {
          return;
        }
        setIncidentError(describeError(cause));
        setIncidentLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [id, incidentRefreshKey]);

  useEffect(() => {
    if (!id) {
      return;
    }
    const controller = new AbortController();
    let active = true;

    setHistoryLoading(true);
    setHistoryError(null);

    listIncidentInvestigations(id, controller.signal)
      .then(async (response) => {
        if (!active) {
          return;
        }
        setInvestigations(response.items);
        setHistoryLoading(false);

        const latest = response.items[0];
        if (!latest) {
          return;
        }
        if (isRunningStatus(latest.status)) {
          setActiveId(latest.id);
          return;
        }

        try {
          const detail = await getInvestigation(latest.id, controller.signal);
          if (active) {
            setReport(detail);
          }
        } catch (cause: unknown) {
          if (active && !isAbortError(cause)) {
            setHistoryError(describeError(cause));
          }
        }
      })
      .catch((cause: unknown) => {
        if (!active || isAbortError(cause)) {
          return;
        }
        setHistoryError(describeError(cause));
        setHistoryLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [id]);

  // Poll only while an investigation is queued/running. The interval is
  // cleared on unmount, when the investigation reaches a terminal state, and
  // while the tab is hidden.
  useEffect(() => {
    if (!activeId) {
      return;
    }

    const controller = new AbortController();
    let cancelled = false;
    let inFlight = false;

    const poll = async () => {
      if (cancelled || inFlight || document.hidden) {
        return;
      }
      inFlight = true;
      try {
        const detail = await getInvestigation(activeId, controller.signal);
        if (cancelled) {
          return;
        }
        setReport(detail);
        setPollError(null);
        setInvestigations((current) =>
          current.map((item) =>
            item.id === detail.id ? toInvestigationOut(detail) : item,
          ),
        );
        if (!isRunningStatus(detail.status)) {
          setActiveId(null);
        }
      } catch (cause: unknown) {
        if (!cancelled && !isAbortError(cause)) {
          setPollError(describeError(cause));
        }
      } finally {
        inFlight = false;
      }
    };

    void poll();
    const interval = window.setInterval(() => {
      void poll();
    }, POLL_INTERVAL_MS);

    const onVisibilityChange = () => {
      if (!document.hidden) {
        void poll();
      }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);

    return () => {
      cancelled = true;
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      controller.abort();
    };
  }, [activeId]);

  async function handleInvestigate() {
    if (!id || starting) {
      return;
    }
    setStarting(true);
    setActionError(null);
    setNotice(null);
    setPollError(null);

    try {
      const created = await startInvestigation(id);
      const optimistic: InvestigationOut = {
        id: created.id,
        incident_id: id,
        status: created.status,
        provider: null,
        model: null,
        prompt_version: null,
        summary: null,
        conclusion: null,
        requires_human_review: false,
        error_code: null,
        latency_ms: null,
        usage: null,
        created_at: new Date().toISOString(),
      };
      setInvestigations((current) => [optimistic, ...current]);
      if (isRunningStatus(created.status)) {
        setActiveId(created.id);
        setNotice("Investigation queued. Updates appear automatically.");
      }
    } catch (cause: unknown) {
      if (
        cause instanceof ApiError &&
        cause.code === "INVESTIGATION_IN_PROGRESS"
      ) {
        // 409 is an expected state, not a fatal error: an investigation is
        // already active, so attach to it and keep polling.
        setNotice(
          "An investigation is already in progress for this incident.",
        );
        try {
          const history = await listIncidentInvestigations(id);
          setInvestigations(history.items);
          const latest = history.items[0];
          if (latest && isRunningStatus(latest.status)) {
            setActiveId(latest.id);
          }
        } catch {
          // The notice above is enough; polling will retry on the next action.
        }
      } else {
        setActionError(describeError(cause));
      }
    } finally {
      setStarting(false);
    }
  }

  async function openReport(investigationId: string) {
    setReportLoading(true);
    setActionError(null);
    try {
      const detail = await getInvestigation(investigationId);
      setReport(detail);
    } catch (cause: unknown) {
      if (!isAbortError(cause)) {
        setActionError(describeError(cause));
      }
    } finally {
      setReportLoading(false);
    }
  }

  async function handleAcknowledge() {
    if (!id) return;
    setActionError(null);
    try {
      const updated = await acknowledgeIncident(id);
      setIncident(updated);
      setNotice(`Acknowledged — status ${updated.status}.`);
    } catch (cause: unknown) {
      setActionError(describeError(cause));
    }
  }

  async function handleResolve() {
    if (!id) return;
    setActionError(null);
    try {
      const updated = await resolveIncident(id);
      setIncident(updated);
      setNotice(`Resolved ${updated.id.slice(0, 8)}.`);
    } catch (cause: unknown) {
      setActionError(describeError(cause));
    }
  }

  function scrollToEvidence(evidenceId: string) {
    const element = document.getElementById(`evidence-${evidenceId}`);
    if (element && typeof element.scrollIntoView === "function") {
      element.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  if (incidentLoading && !incident) {
    return (
      <p role="status" className="text-slate-400">
        Loading incident…
      </p>
    );
  }

  if (incidentError && !incident) {
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-900 bg-red-950/40 px-4 py-3 text-red-200"
      >
        <span>Could not load the incident. {incidentError}</span>
        <button
          type="button"
          onClick={() => setIncidentRefreshKey((key) => key + 1)}
          className="rounded-md border border-red-700 bg-red-900/40 px-3 py-1.5 text-sm font-medium text-red-100 hover:bg-red-900/70"
        >
          Retry
        </button>
      </div>
    );
  }

  if (!incident) {
    return <p className="text-slate-400">Incident not found.</p>;
  }

  const evidence = report?.evidence ?? [];
  const hypotheses = report?.hypotheses ?? [];
  const hasActiveInvestigation =
    activeId !== null ||
    investigations.some((item) => isRunningStatus(item.status));
  const investigateDisabled = starting || hasActiveInvestigation;

  return (
    <div className="space-y-8">
      <nav className="text-sm">
        <Link
          to="/incidents"
          className="text-slate-400 hover:text-slate-200 hover:underline"
        >
          ← Back to incidents
        </Link>
      </nav>

      <header className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <SeverityBadge severity={incident.severity} />
          <IncidentStatusBadge status={incident.status} />
          <Badge>{incident.rule_id}</Badge>
        </div>
        <h1 className="text-2xl font-semibold tracking-tight">
          {incident.title}
        </h1>
        <p className="text-sm text-slate-400">
          {incident.service.name} · {incident.service.environment}
        </p>
      </header>

      <section
        aria-labelledby="incident-facts-heading"
        className="rounded-xl border border-slate-800 bg-slate-900/40 p-5"
      >
        <h2 id="incident-facts-heading" className="sr-only">
          Incident facts
        </h2>
        <dl className="grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className="text-xs uppercase tracking-wide text-slate-500">
              Started
            </dt>
            <dd className="mt-1 text-slate-200">
              {formatDateTime(incident.started_at)}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-slate-500">
              Last detected
            </dt>
            <dd className="mt-1 text-slate-200">
              {formatDateTime(incident.last_detected_at)}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-slate-500">
              Occurrences
            </dt>
            <dd className="mt-1 text-slate-200">{incident.occurrence_count}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-slate-500">
              Evidence
            </dt>
            <dd className="mt-1 text-slate-200">{incident.evidence_count}</dd>
          </div>
        </dl>
      </section>

      <section
        aria-labelledby="investigation-heading"
        className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/40 p-5"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 id="investigation-heading" className="text-lg font-semibold">
              Investigation
            </h2>
            <p className="mt-1 text-sm text-slate-400">
              The provider only sees correlated evidence. Reports are validated
              before they are stored.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void handleInvestigate()}
            disabled={investigateDisabled}
            className="rounded-md bg-sky-600 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {starting
              ? "Starting…"
              : hasActiveInvestigation
                ? "Investigating…"
                : "Investigate"}
          </button>
          {incident.status === "open" ? (
            <button
              type="button"
              onClick={() => void handleAcknowledge()}
              className="rounded-md border border-amber-600 px-4 py-2 text-sm font-semibold text-amber-200 hover:bg-amber-900/40"
            >
              Acknowledge
            </button>
          ) : null}
          {incident.status !== "resolved" &&
          incident.status !== "closed" ? (
            <button
              type="button"
              onClick={() => void handleResolve()}
              className="rounded-md border border-emerald-600 px-4 py-2 text-sm font-semibold text-emerald-200 hover:bg-emerald-900/40"
            >
              Resolve
            </button>
          ) : null}
        </div>

        <div
          role="status"
          aria-live="polite"
          className="min-h-5 space-y-1 text-sm"
        >
          {hasActiveInvestigation ? (
            <p className="text-sky-300">
              Investigation {report?.status ?? "queued"} — polling every 2
              seconds until it finishes.
            </p>
          ) : report ? (
            <p className="text-slate-400">
              Latest investigation status: {report.status}.
            </p>
          ) : (
            <p className="text-slate-500">
              No investigation has been run for this incident yet.
            </p>
          )}
          {notice ? <p className="text-amber-300">{notice}</p> : null}
          {pollError ? (
            <p className="text-red-300">
              Polling failed ({pollError}). Retrying…
            </p>
          ) : null}
          {actionError ? (
            <p role="alert" className="text-red-300">
              {actionError}
            </p>
          ) : null}
        </div>

        <div>
          <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-400">
            History
          </h3>
          {historyLoading ? (
            <p className="mt-2 text-sm text-slate-400">
              Loading investigation history…
            </p>
          ) : historyError ? (
            <p className="mt-2 text-sm text-red-300">{historyError}</p>
          ) : investigations.length === 0 ? (
            <p className="mt-2 text-sm text-slate-500">
              No investigations yet. Start one with the Investigate button.
            </p>
          ) : (
            <ul className="mt-2 divide-y divide-slate-800 rounded-lg border border-slate-800">
              {investigations.map((item) => (
                <li
                  key={item.id}
                  className={`flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm ${
                    report?.id === item.id ? "bg-slate-900/70" : ""
                  }`}
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <InvestigationStatusBadge status={item.status} />
                      <span className="text-slate-400">
                        {formatDateTime(item.created_at)}
                      </span>
                      {item.provider ? (
                        <span className="text-xs text-slate-500">
                          {item.provider}
                          {item.model ? ` / ${item.model}` : ""}
                        </span>
                      ) : null}
                    </div>
                    {item.summary ? (
                      <p className="max-w-xl text-slate-300">{item.summary}</p>
                    ) : null}
                    {item.error_code ? (
                      <p className="text-xs text-red-300">
                        {item.error_code}
                      </p>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    onClick={() => void openReport(item.id)}
                    className="rounded-md border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                  >
                    View report
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section
        aria-labelledby="report-heading"
        className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/40 p-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="report-heading" className="text-lg font-semibold">
            Report
          </h2>
          {report ? (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <InvestigationStatusBadge status={report.status} />
              {report.conclusion ? (
                <Badge tone="violet">{report.conclusion}</Badge>
              ) : null}
              {report.status === "completed" ? (
                <Badge tone={report.requires_human_review ? "amber" : "green"}>
                  {report.requires_human_review
                    ? "Human review required"
                    : "No human review required"}
                </Badge>
              ) : null}
            </div>
          ) : null}
        </div>

        {reportLoading ? (
          <p className="text-sm text-slate-400">Loading report…</p>
        ) : null}

        {!report ? (
          <p className="text-sm text-slate-500">
            No report available yet. Reports are stored only after a successful
            investigation.
          </p>
        ) : (
          <>
            {report.error_code ? (
              <p
                role="alert"
                className="rounded-lg border border-red-900 bg-red-950/40 px-4 py-3 text-sm text-red-200"
              >
                Investigation failed with error code:{" "}
                <code>{report.error_code}</code>
              </p>
            ) : null}

            {report.status === "queued" || report.status === "running" ? (
              <p className="text-sm text-sky-300">
                The investigation is still {report.status}. The report will
                appear here automatically when it finishes.
              </p>
            ) : null}

            {report.summary ? (
              <p className="text-sm leading-relaxed text-slate-200">
                {report.summary}
              </p>
            ) : null}

            {report.status === "completed" && hypotheses.length === 0 ? (
              <p className="text-sm text-slate-400">
                No hypotheses were produced (conclusion:{" "}
                {report.conclusion ?? "unknown"}).
              </p>
            ) : null}

            {hypotheses.length > 0 ? (
              <ol className="space-y-4">
                {hypotheses.map((hypothesis) => (
                  <li
                    key={hypothesis.id}
                    className="rounded-lg border border-slate-800 bg-slate-950/60 p-4"
                  >
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <h3 className="font-medium text-slate-100">
                        #{hypothesis.rank} {hypothesis.cause}
                      </h3>
                      <span className="text-sm font-semibold text-sky-300">
                        Confidence {formatConfidence(hypothesis.confidence)}
                      </span>
                    </div>
                    {hypothesis.rationale ? (
                      <p className="mt-2 text-sm leading-relaxed text-slate-300">
                        {hypothesis.rationale}
                      </p>
                    ) : null}

                    {hypothesis.next_checks.length > 0 ? (
                      <div className="mt-3">
                        <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                          Next checks
                        </h4>
                        <ul className="mt-1 list-inside list-disc space-y-1 text-sm text-slate-300">
                          {hypothesis.next_checks.map((check) => (
                            <li key={check}>{check}</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}

                    <EvidenceCitations
                      label="Supporting evidence"
                      ids={hypothesis.supporting_evidence_ids}
                      onSelect={scrollToEvidence}
                    />
                    <EvidenceCitations
                      label="Contradicting evidence"
                      ids={hypothesis.contradicting_evidence_ids}
                      onSelect={scrollToEvidence}
                    />
                  </li>
                ))}
              </ol>
            ) : null}
          </>
        )}
      </section>

      <section
        aria-labelledby="evidence-heading"
        className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/40 p-5"
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="evidence-heading" className="text-lg font-semibold">
            Evidence
          </h2>
          <span className="text-sm text-slate-400">
            {incident.evidence_count} correlated item
            {incident.evidence_count === 1 ? "" : "s"}
          </span>
        </div>

        {evidence.length === 0 ? (
          <p className="text-sm text-slate-500">
            Evidence details are returned with an investigation report. The
            incident detail endpoint only exposes the evidence count, so run an
            investigation to see the correlated items here.
          </p>
        ) : (
          <ul className="space-y-3">
            {evidence.map((item) => (
              <li
                key={item.id}
                id={`evidence-${item.id}`}
                tabIndex={-1}
                className="scroll-mt-24 rounded-lg border border-slate-800 bg-slate-950/60 p-4 focus:border-sky-600 focus:outline-none"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="sky">{item.type}</Badge>
                  <span className="text-xs text-slate-500">
                    {formatDateTime(item.timestamp)}
                  </span>
                  <span className="font-mono text-xs text-slate-600">
                    {shortId(item.id)}
                  </span>
                </div>
                <p className="mt-2 text-sm text-slate-200">{item.summary}</p>
                {item.relevance_reason ? (
                  <p className="mt-1 text-xs text-slate-400">
                    {item.relevance_reason}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function EvidenceCitations({
  label,
  ids,
  onSelect,
}: {
  label: string;
  ids: string[];
  onSelect: (id: string) => void;
}) {
  if (ids.length === 0) {
    return null;
  }
  return (
    <div className="mt-3">
      <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        {label}
      </h4>
      <div className="mt-1 flex flex-wrap gap-2">
        {ids.map((evidenceId) => (
          <a
            key={evidenceId}
            href={`#evidence-${evidenceId}`}
            onClick={(event) => {
              event.preventDefault();
              onSelect(evidenceId);
            }}
            className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-1 font-mono text-xs text-sky-300 hover:border-sky-700 hover:text-sky-200"
            aria-label={`${label}: evidence ${shortId(evidenceId)}`}
          >
            {shortId(evidenceId)}
          </a>
        ))}
      </div>
    </div>
  );
}
