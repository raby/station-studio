// Words for scheduled weeks (api/routers/schedule.py), for the station's page.
import type { ScheduleRun } from '$lib/api';
import { sentText } from '$lib/stationServer';

export const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

/** A time from Studio's computer ("2026-12-06T19:00+00:00") as that
 *  computer's clock shows it — "Sun 6 Dec, 19:00" — whatever the clock
 *  of the computer looking at the page (Studio may run on another one). */
export function clockText(iso: string | null | undefined): string {
  const m = iso ? /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso) : null;
  if (!m) return iso ?? '';
  const [, y, mo, d, h, mi] = m.map(Number);
  const day = new Date(y, mo - 1, d);
  const date = day.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
  return `${date}, ${String(h).padStart(2, '0')}:${String(mi).padStart(2, '0')}`;
}

/** Days from Studio's computer ("2026-12-15", "2026-12-21") as
 *  "Mon 15 Dec – Sun 21 Dec". */
export function daysText(first: string, last: string): string {
  const day = (iso: string) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
    if (!m) return iso;
    const [, y, mo, d] = m.map(Number);
    return new Date(y, mo - 1, d).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
  };
  return `${day(first)} – ${day(last)}`;
}

/** What a run did, as a sentence. */
export function runText(run: ScheduleRun): string {
  if (run.status === 'failed' || run.status === 'skipped') return run.message;
  const parts = [run.made === false ? `Week ${run.week} was there already` : `Week ${run.week} made`];
  if (run.exported) parts.push('exported');
  if (run.sent) parts.push('sent to Station Server');
  if (run.emailed) parts.push(`emailed to ${run.emailed}`);
  if (run.notified) parts.push('your phone notified');
  const said = parts.length > 2 ? `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}` : parts.join(' and ');
  return `${said}.`;
}

/** What Station Server said about the week sent, if it was. */
export function sentLine(run: ScheduleRun): string | null {
  return run.sent ? sentText(run.sent) : null;
}

/** When a run ran, and why then: by hand, or late (Studio wasn't running
 *  at its time, or the computer was asleep) with how many times went by. */
export function whenText(run: ScheduleRun): string {
  const at = clockText(run.at);
  if (run.by === 'hand') return `${at}, run by hand`;
  if (!run.late) return at;
  const earlier = run.missed
    ? ` (and ${run.missed} time${run.missed === 1 ? '' : 's'} before that)`
    : '';
  return `${at}: it was due ${clockText(run.due)}${earlier}, when Studio wasn't running or the computer was asleep`;
}
