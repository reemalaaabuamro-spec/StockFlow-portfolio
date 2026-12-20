import { useEffect, useState } from "react";

/** The API's times are UTC (app/db.py pins the database session) but carry no zone, so we add it.
 *  Without it the browser would read them as its own local time and convert nothing. */
export function parseServerTime(value: string) {
  return new Date(/(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`);
}

const DAY = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" });
const CLOCK = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });
const EXACT = new Intl.DateTimeFormat("en-GB", { dateStyle: "full", timeStyle: "long" });

/** "Dec 20, 2026 · 19:20", or how long ago when that is less than a day. In the browser's time zone. */
export function formatTime(date: Date, now: Date) {
  const minutes = Math.floor((now.getTime() - date.getTime()) / 60_000);
  if (minutes < -5) return `${DAY.format(date)} · ${CLOCK.format(date)}`; // ahead: e.g. an expiry
  if (minutes < 1) return "just now"; // also a browser clock slightly behind the server
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} h ago`;
  return `${DAY.format(date)} · ${CLOCK.format(date)}`;
}

/** Hovering shows the exact time. */
export function Time({ value }: { value: string }) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 30_000); // "2 min ago" has to move on
    return () => clearInterval(timer);
  }, []);
  const date = parseServerTime(value);
  return (
    <time dateTime={date.toISOString()} title={EXACT.format(date)} className="whitespace-nowrap tabular-nums">
      {formatTime(date, now)}
    </time>
  );
}
