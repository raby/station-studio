import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import '@testing-library/jest-dom/vitest';
import Card from './ScheduleCard.svelte';
import type { ScheduleRun, ScheduleView, WeekSchedule } from '$lib/api';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const OFF: WeekSchedule = { on: false, day: 6, time: '19:00', week: 'next', send: false, email: false, notify: false };

function view(over: Partial<ScheduleView> = {}): ScheduleView {
  return {
    schedule: OFF, next_at: null, running: null, runs: [],
    clock: { now: '2026-12-02T12:00+00:00', zone: 'GMT' }, ...over,
  };
}

function run(over: Partial<ScheduleRun> = {}): ScheduleRun {
  return {
    at: '2026-12-06T19:00:20+00:00', due: '2026-12-06T19:00:00+00:00', by: 'schedule', late: false, missed: 0,
    week: 13, playlist_id: 9, status: 'ok', message: 'Week 13 made.', exported: '/x/013.xml', sent: null,
    problems: [], ...over,
  };
}

/** Studio, as far as the card asks it: `answers` are the schedule's
 *  states, one per GET after the first; PUTs echo the change. */
function studio(opts: { first?: ScheduleView; later?: ScheduleView[]; target?: { station: string; auto: boolean } | null;
  app?: unknown; putFails?: boolean; email?: string; phone?: string } = {}) {
  let current = opts.first ?? view();
  const later = [...(opts.later ?? [])];
  const calls: [string, RequestInit | undefined][] = [];
  const fetchFn = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push([url, init]);
    if (url === '/api/stations/rb/schedule' && (!init || !init.method)) {
      if (calls.filter(([u, i]) => u === url && !i?.method).length > 1 && later.length) current = later.shift()!;
      return json(current);
    }
    if (url === '/api/stations/rb/schedule' && init?.method === 'PUT') {
      if (opts.putFails) return json({ detail: 'The time is hours and minutes, like 19:00' }, 400);
      const s = JSON.parse(String(init.body)) as WeekSchedule;
      const next = { at: '2026-12-06T19:00+00:00', week: s.week === 'next' ? 13 : null,
        plays: s.day === 6 ? (['2026-12-07', '2026-12-13'] as [string, string]) : null };
      current = view({ ...current, schedule: s, next_at: s.on ? next.at : null, next: s.on ? next : null });
      return json(current);
    }
    if (url === '/api/stations/rb/schedule/run') {
      current = view({ ...current, running: 'Generating week 13' });
      return json(current, 202);
    }
    if (url === '/api/station-server') {
      return json({ address: 'x', has_code: true, stations: opts.target ? { rb: opts.target } : {} });
    }
    if (url === '/api/app') return opts.app ? json(opts.app) : json({ detail: 'not found' }, 404);
    if (url === '/api/email') {
      return json({ to: opts.email ?? '', sender: '', host: opts.email ? 'smtp.gmail.com' : '', port: 587,
        security: 'starttls', user: '', has_password: !!opts.email, ready: !!opts.email });
    }
    if (url === '/api/phone') return json({ ntfy: opts.phone ?? '' });
    return json({ detail: 'not found' }, 404);
  });
  return { fetchFn: fetchFn as unknown as typeof fetch, calls };
}

describe('Every week by itself', () => {
  afterEach(() => cleanup());

  it('turns on, and says when it next runs, on whose clock', async () => {
    const { fetchFn, calls } = studio();
    const { findByTestId, queryByTestId, getByText } = render(Card, { props: { slug: 'rb', fetchFn } });
    await fireEvent.click(await findByTestId('sched-on'));
    await waitFor(() => expect(queryByTestId('sched-next')).toHaveTextContent(/Next: .*(6.*Dec|Dec.*6).*19:00/));
    // Which week, made when, and the days it plays.
    expect(queryByTestId('sched-next')).toHaveTextContent(
      /^Next: week 13, made .*19:00, to play Mon,? (7 Dec|Dec 7) – Sun,? (13 Dec|Dec 13)\.$/,
    );
    const put = calls.find(([u, i]) => u === '/api/stations/rb/schedule' && i?.method === 'PUT');
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({ ...OFF, on: true });
    expect(getByText(/clock of the computer Studio runs on \(GMT\)/)).toBeInTheDocument();
    // Not linked to Station Server: nothing about it.
    expect(queryByTestId('sched-week')).toBeNull();
    expect(queryByTestId('sched-send')).toBeNull();
  });

  it('changes the day and time', async () => {
    const { fetchFn, calls } = studio({ first: view({ schedule: { ...OFF, on: true } }) });
    const { findByTestId } = render(Card, { props: { slug: 'rb', fetchFn } });
    const day = (await findByTestId('sched-day')) as HTMLSelectElement;
    await fireEvent.change(day, { target: { value: '0' } });
    const time = (await findByTestId('sched-time')) as HTMLInputElement;
    await fireEvent.change(time, { target: { value: '07:30' } });
    const puts = calls.filter(([, i]) => i?.method === 'PUT').map(([, i]) => JSON.parse(String(i?.body)));
    expect(puts).toEqual([{ ...OFF, on: true, day: 0 }, { ...OFF, on: true, day: 0, time: '07:30' }]);
  });

  it('linked to Station Server: which week, and sending it', async () => {
    const { fetchFn, calls } = studio({ target: { station: 'abc', auto: false } });
    const { findByTestId } = render(Card, { props: { slug: 'rb', fetchFn } });
    await fireEvent.change(await findByTestId('sched-week'), { target: { value: 'after_on_air' } });
    await fireEvent.click(await findByTestId('sched-send'));
    const puts = calls.filter(([, i]) => i?.method === 'PUT').map(([, i]) => JSON.parse(String(i?.body)));
    expect(puts.at(-1)).toEqual({ ...OFF, week: 'after_on_air', send: true });
  });

  it('gives no dates midweek, where they depend on what Station Server did lately', async () => {
    const { fetchFn } = studio();
    const { findByTestId, queryByTestId } = render(Card, { props: { slug: 'rb', fetchFn } });
    await fireEvent.click(await findByTestId('sched-on'));
    await fireEvent.change(await findByTestId('sched-day'), { target: { value: '2' } });
    await waitFor(() =>
      expect(queryByTestId('sched-next')).toHaveTextContent(
        /^Next: week 13, made .*, to go on air at Station Server's next week start\.$/,
      ),
    );
  });

  it("names no week number for the week after Station Server's on air", async () => {
    const { fetchFn } = studio({ target: { station: 'abc', auto: false } });
    const { findByTestId, queryByTestId } = render(Card, { props: { slug: 'rb', fetchFn } });
    await fireEvent.change(await findByTestId('sched-week'), { target: { value: 'after_on_air' } });
    await fireEvent.click(await findByTestId('sched-on'));
    await waitFor(() =>
      expect(queryByTestId('sched-next')).toHaveTextContent(/^Next: the week after Station Server's on air, made /),
    );
  });

  it('a station that sends every week it exports sends these too', async () => {
    const { fetchFn } = studio({ target: { station: 'abc', auto: true } });
    const { findByTestId, getByText } = render(Card, { props: { slug: 'rb', fetchFn } });
    const send = (await findByTestId('sched-send')) as HTMLInputElement;
    expect(send.checked).toBe(true);
    expect(send.disabled).toBe(true);
    expect(getByText(/as this station sends each week it exports/)).toBeInTheDocument();
  });

  it("in the app, says Studio has to be running then, until it starts at login", async () => {
    const app = { service: 'station-studio', app: true, login: false };
    const { fetchFn } = studio({ first: view({ schedule: { ...OFF, on: true }, next_at: '2026-12-06T19:00+00:00' }), app });
    const { findByTestId } = render(Card, { props: { slug: 'rb', fetchFn } });
    expect(await findByTestId('sched-login')).toHaveTextContent('Turn on Start at login in Settings');
    cleanup();
    const started = studio({ first: view({ schedule: { ...OFF, on: true } }), app: { ...app, login: true } });
    const second = render(Card, { props: { slug: 'rb', fetchFn: started.fetchFn } });
    await second.findByTestId('sched-on');
    expect(second.queryByTestId('sched-login')).toBeNull();
  });

  it('runs now, says what it is doing, then lists the week and tells the page', async () => {
    const made = vi.fn();
    const done = view({ runs: [run({ by: 'hand', due: null })] });
    const { fetchFn } = studio({ later: [view({ running: 'Exporting week 13' }), done] });
    const { findByTestId, findByText } = render(Card, {
      props: { slug: 'rb', fetchFn, pollEvery: 5, onWeekMade: made },
    });
    await fireEvent.click(await findByTestId('sched-run'));
    await waitFor(async () => expect(await findByTestId('sched-run')).toHaveTextContent(/(Generating|Exporting) week 13…/));
    const link = await findByText('Week 13 made and exported.');
    expect(link.closest('a')).toHaveAttribute('href', '/playlists/9');
    await waitFor(async () => expect((await findByTestId('sched-run')).textContent).toMatch(/Run it now/));
    expect(made).toHaveBeenCalledTimes(1);
  });

  it("shows a week made by itself while the page is open", async () => {
    const made = vi.fn();
    const on = view({ schedule: { ...OFF, on: true }, next_at: '2026-12-06T19:00+00:00' });
    const { fetchFn } = studio({ first: on, later: [view({ ...on, runs: [run()] })] });
    const { findByText } = render(Card, { props: { slug: 'rb', fetchFn, idleEvery: 5, onWeekMade: made } });
    await findByText('Week 13 made and exported.');
    expect(made).toHaveBeenCalledTimes(1);
  });

  it('lists problems, failures and late runs', async () => {
    const { fetchFn } = studio({
      first: view({
        runs: [
          run({ status: 'problem', problems: ["It wasn't sent to Station Server: it didn't answer"] }),
          run({ status: 'failed', week: 12, playlist_id: null, message: 'Station Server has no week on air.', late: true, missed: 1,
            at: '2026-11-30T08:05+00:00', due: '2026-11-29T19:00+00:00' }),
        ],
      }),
    });
    const { findByTestId } = render(Card, { props: { slug: 'rb', fetchFn } });
    const runs = await findByTestId('sched-runs');
    expect(runs).toHaveTextContent("It wasn't sent to Station Server: it didn't answer");
    expect(runs).toHaveTextContent('Station Server has no week on air.');
    expect(runs).toHaveTextContent(/it was due .*19:00 \(and 1 time before that\), when Studio wasn't running/);
    expect(runs.querySelectorAll('li.problem, li.failed')).toHaveLength(2);
  });

  it('emails each week once email is set up', async () => {
    const { fetchFn } = studio();
    const first = render(Card, { props: { slug: 'rb', fetchFn } });
    const off = (await first.findByTestId('sched-email')) as HTMLInputElement;
    expect(off.disabled).toBe(true);
    expect(off.closest('label')).toHaveTextContent('(set up Settings › Email first)');
    cleanup();
    const ready = studio({ email: 'rob@example.com' });
    const { findByTestId, getByText } = render(Card, { props: { slug: 'rb', fetchFn: ready.fetchFn } });
    const box = (await findByTestId('sched-email')) as HTMLInputElement;
    await waitFor(() => expect(box.disabled).toBe(false));
    expect(getByText('Email it to rob@example.com')).toBeInTheDocument();
    await fireEvent.click(box);
    const put = ready.calls.filter(([, i]) => i?.method === 'PUT').map(([, i]) => JSON.parse(String(i?.body)));
    expect(put.at(-1)).toEqual({ ...OFF, email: true });
  });

  it('tells the phone how each week went once the phone is set up', async () => {
    const { fetchFn } = studio();
    const first = render(Card, { props: { slug: 'rb', fetchFn } });
    const off = (await first.findByTestId('sched-notify')) as HTMLInputElement;
    expect(off.disabled).toBe(true);
    expect(off.closest('label')).toHaveTextContent('Tell my phone how it went (set up Settings › Phone first)');
    expect(off.closest('label')?.querySelector('a')?.getAttribute('href')).toBe('/settings#phone-heading');
    cleanup();
    const ready = studio({ phone: 'https://ntfy.sh/station-k7m2q' });
    const { findByTestId } = render(Card, { props: { slug: 'rb', fetchFn: ready.fetchFn } });
    const box = (await findByTestId('sched-notify')) as HTMLInputElement;
    await waitFor(() => expect(box.disabled).toBe(false));
    expect(box.closest('label')).toHaveTextContent(/^\s*Tell my phone how it went\s*$/);
    await fireEvent.click(box);
    const put = ready.calls.filter(([, i]) => i?.method === 'PUT').map(([, i]) => JSON.parse(String(i?.body)));
    expect(put.at(-1)).toEqual({ ...OFF, notify: true });
  });

  it('lets Tell my phone be unticked when the phone is no longer set up', async () => {
    const { fetchFn } = studio({ first: view({ schedule: { ...OFF, notify: true } }) });
    const { findByTestId } = render(Card, { props: { slug: 'rb', fetchFn } });
    const box = (await findByTestId('sched-notify')) as HTMLInputElement;
    await waitFor(() => expect(box.checked).toBe(true));
    expect(box.disabled).toBe(false);
  });

  it("says why a change didn't take", async () => {
    const { fetchFn } = studio({ putFails: true });
    const { findByTestId } = render(Card, { props: { slug: 'rb', fetchFn } });
    await fireEvent.click(await findByTestId('sched-on'));
    expect(await findByTestId('sched-error')).toHaveTextContent('The time is hours and minutes, like 19:00');
    expect(((await findByTestId('sched-on')) as HTMLInputElement).checked).toBe(false);
  });
});
