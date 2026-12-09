import { describe, it, expect } from 'vitest';
import type { ScheduleRun } from '$lib/api';
import { clockText, daysText, runText, sentLine, whenText } from '$lib/schedule';

function run(over: Partial<ScheduleRun> = {}): ScheduleRun {
  return {
    at: '2026-12-06T19:00:20+00:00', due: '2026-12-06T19:00:00+00:00', by: 'schedule', late: false, missed: 0,
    week: 13, playlist_id: 9, status: 'ok', message: 'Week 13 made.', exported: '/x/013.xml', sent: null,
    problems: [], ...over,
  };
}

describe('scheduled weeks, in words', () => {
  it("shows Studio's clock, whatever the clock looking at it", () => {
    // 19:00 on Studio's computer (UTC+11, say), however the page's computer is set.
    expect(clockText('2026-12-06T19:00+11:00')).toMatch(/(6.*Dec|Dec.*6), 19:00$/);
    expect(clockText('2026-12-07T07:05:30+00:00')).toMatch(/, 07:05$/);
    expect(clockText(null)).toBe('');
    expect(clockText('soon')).toBe('soon');
  });

  it('says which days a week plays', () => {
    expect(daysText('2026-12-07', '2026-12-13')).toMatch(/^Mon,? (7 Dec|Dec 7) – Sun,? (13 Dec|Dec 13)$/);
    expect(daysText('2026-12-28', '2027-01-03')).toMatch(/(28 Dec|Dec 28) – .*(3 Jan|Jan 3)$/);
    expect(daysText('soon', 'later')).toBe('soon – later');
  });

  it('says what a run did', () => {
    expect(runText(run())).toBe('Week 13 made and exported.');
    expect(runText(run({ exported: null }))).toBe('Week 13 made.');
    expect(runText(run({ made: false }))).toBe('Week 13 was there already and exported.');
    expect(runText(run({ emailed: 'rob@example.com' }))).toBe('Week 13 made, exported and emailed to rob@example.com.');
    expect(runText(run({ emailed: 'rob@example.com', notified: 'https://ntfy.sh/x' }))).toBe(
      'Week 13 made, exported, emailed to rob@example.com and your phone notified.',
    );
    const sent = { station: 'Rebirth', week: '013.xml', replaced: false, tracks: 400, missing_count: 0, missing: [], when: 'next' as const, goes_on: null };
    expect(runText(run({ sent }))).toBe('Week 13 made, exported and sent to Station Server.');
    expect(sentLine(run({ sent }))).toMatch(/^Rebirth, week 13: 400 tracks found/);
    expect(sentLine(run())).toBeNull();
    expect(runText(run({ status: 'failed', message: "Station Server didn't answer." }))).toBe("Station Server didn't answer.");
    expect(runText(run({ status: 'skipped', message: 'Week 13 is there already, so it was left as it is.' }))).toMatch(/there already/);
  });

  it('says when it ran, and why then', () => {
    expect(whenText(run())).toMatch(/, 19:00$/);
    expect(whenText(run({ by: 'hand', due: null }))).toMatch(/, 19:00, run by hand$/);
    expect(whenText(run({ at: '2026-12-07T08:05+00:00', late: true }))).toMatch(
      /08:05: it was due .*19:00, when Studio wasn't running or the computer was asleep$/,
    );
    expect(whenText(run({ late: true, missed: 2 }))).toMatch(/19:00 \(and 2 times before that\), when/);
    expect(whenText(run({ late: true, missed: 1 }))).toMatch(/\(and 1 time before that\)/);
  });
});
