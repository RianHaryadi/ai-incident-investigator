const dateTimeFormatter = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "short",
});

export function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return dateTimeFormatter.format(parsed);
}

export function formatConfidence(value: number): string {
  return `${Math.round(value * 100)}%`;
}

export function shortId(value: string): string {
  return value.length > 8 ? value.slice(0, 8) : value;
}
