// Project deadlines are calendar days, regardless of the browser's time zone.
const day = 86_400_000;
const format = new Intl.DateTimeFormat("en", {
  month: "short", day: "numeric", timeZone: "UTC",
});

export function shortDate(value: string | null) {
  return value ? format.format(new Date(value)) : "Unscheduled";
}

export function dateDelta(before: string, after: string) {
  return Math.round((Date.parse(after) - Date.parse(before)) / day);
}

export function shift(date: string, days: number) {
  return new Date(Date.parse(date) + days * day).toISOString().slice(0, 10);
}

// Each project starts with a copy of Nova's version history shifted to its own
// target. The first version preserves that offset even after later approvals.
export function initialTarget(first: string, templateFirst: string, templateTarget: string) {
  return shift(first, dateDelta(templateFirst, templateTarget));
}

export function datePair(target: string, delta: number, approved: boolean) {
  const from = approved ? shift(target, -delta) : target;
  return { from, to: shift(from, delta) };
}
