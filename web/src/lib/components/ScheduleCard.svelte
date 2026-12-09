<script lang="ts">
  /**
   * The station's page › Every week by itself: a day and time each week
   * when Studio generates the station's next week, exports it (and, if
   * chosen, sends it to Station Server, emails it and tells the phone how
   * it went), and the runs so far with any
   * problem (api/routers/schedule.py, engine/schedule.py). Changes save
   * as they're made.
   */
  import { onDestroy, onMount } from 'svelte';
  import {
    errorText,
    getEmailAccount,
    getPhoneSetting,
    getSchedule,
    getStationServerSettings,
    runScheduleNow,
    saveSchedule,
    type EmailAccount,
    type ScheduleView,
    type StationServerTarget,
    type WeekSchedule,
  } from '$lib/api';
  import { getAppState, type AppState } from '$lib/desktopApp';
  import { DAYS, clockText, daysText, runText, sentLine, whenText } from '$lib/schedule';

  export let slug: string;
  export let fetchFn: typeof fetch = (...args) => fetch(...args);
  /** Told when a run made a week, so the page lists it. */
  export let onWeekMade: () => void = () => {};
  /** How often to look again while a run is under way (ms). */
  export let pollEvery = 2000;
  /** And while it's on, waiting for its time (ms). */
  export let idleEvery = 60000;

  let view: ScheduleView | null = null;
  let target: StationServerTarget = { station: '', auto: false };
  let app: AppState | null = null;
  let email: EmailAccount | null = null;
  let phone = '';
  let busy = false;
  let error: string | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let newest: string | null = null;

  onMount(async () => {
    try {
      const [got, settings, state, account, topic] = await Promise.all([
        getSchedule(slug, fetchFn),
        getStationServerSettings(fetchFn).catch(() => null),
        getAppState(fetchFn),
        getEmailAccount(fetchFn).catch(() => null),
        getPhoneSetting(fetchFn).catch(() => null),
      ]);
      target = settings?.stations?.[slug] ?? { station: '', auto: false };
      app = state;
      email = account;
      phone = topic?.ntfy ?? '';
      show(got);
    } catch (e) {
      error = errorText(e);
    }
  });

  onDestroy(() => {
    if (timer) clearTimeout(timer);
  });

  function show(got: ScheduleView): void {
    const latest = got.runs[0]?.at ?? null;
    if (view && latest !== newest && got.runs[0]?.playlist_id) onWeekMade();
    newest = latest;
    view = got;
    saved = got.schedule;
    if (timer) clearTimeout(timer);
    // Quickly while a run's under way; now and then while it's on, so a
    // run made by itself while the page is open shows up.
    timer = got.running ? setTimeout(look, pollEvery) : got.schedule.on ? setTimeout(look, idleEvery) : null;
  }

  async function look(): Promise<void> {
    try {
      show(await getSchedule(slug, fetchFn));
    } catch (e) {
      error = errorText(e);
    }
  }

  // Changes show at once and save one after another, each with all the
  // changes before it; an answer to an older one never undoes a newer.
  let saved: WeekSchedule | null = null;
  let asked = 0;
  let saving: Promise<void> = Promise.resolve();

  function change(next: Partial<WeekSchedule>): Promise<void> {
    if (!view) return saving;
    const wanted = { ...view.schedule, ...next };
    view = { ...view, schedule: wanted };
    const mine = ++asked;
    error = null;
    saving = saving.then(async () => {
      try {
        const got = await saveSchedule(slug, wanted, fetchFn);
        saved = got.schedule;
        if (mine === asked) show(got);
      } catch (e) {
        if (mine === asked && view) {
          error = errorText(e);
          view = { ...view, schedule: saved ?? view.schedule }; // the choice that didn't take, undone
        }
      }
    });
    return saving;
  }

  async function runNow(): Promise<void> {
    busy = true;
    error = null;
    try {
      show(await runScheduleNow(slug, fetchFn));
    } catch (e) {
      error = errorText(e);
    } finally {
      busy = false;
    }
  }

  $: s = view?.schedule;
  $: linked = !!target.station;
  // Studio has to be running at the time: the app can start at login.
  $: needsLogin = !!s?.on && app?.app === true && app.login === false;
  $: zone = view?.clock.zone ? ` (${view.clock.zone})` : '';
</script>

{#if view && s}
  <section class="card" aria-labelledby="sched-heading" data-testid="schedule-card">
    <h2 id="sched-heading">Every week by itself</h2>

    <label class="check on">
      <input
        type="checkbox"
        checked={s.on}
        data-testid="sched-on"
        on:change={(e) => change({ on: e.currentTarget.checked })}
      />
      Make the next week by itself
    </label>

    <div class="row">
      <label>
        Every
        <select
          value={s.day}
          data-testid="sched-day"
          on:change={(e) => change({ day: Number(e.currentTarget.value) })}
        >
          {#each DAYS as day, i}
            <option value={i}>{day}</option>
          {/each}
        </select>
      </label>
      <label>
        At
        <input
          type="time"
          value={s.time}
          required
          data-testid="sched-time"
          on:change={(e) => e.currentTarget.value && change({ time: e.currentTarget.value })}
        />
      </label>
      {#if linked || s.week === 'after_on_air'}
        <label>
          Which week
          <select
            value={s.week}
            data-testid="sched-week"
            on:change={(e) => change({ week: e.currentTarget.value === 'after_on_air' ? 'after_on_air' : 'next' })}
          >
            <option value="next">The one after the newest here</option>
            <option value="after_on_air">The one after Station Server's on air</option>
          </select>
        </label>
      {/if}
      {#if linked || s.send}
        <label class="check">
          <input
            type="checkbox"
            checked={s.send || target.auto}
            disabled={target.auto}
            data-testid="sched-send"
            on:change={(e) => change({ send: e.currentTarget.checked })}
          />
          Send it to Station Server
        </label>
      {/if}
      <label class="check">
        <input
          type="checkbox"
          checked={s.email}
          disabled={!email?.ready && !s.email}
          data-testid="sched-email"
          on:change={(e) => change({ email: e.currentTarget.checked })}
        />
        {#if email?.ready}
          Email it to {email.to}
        {:else}
          Email it <span class="muted">(set up <a href="/settings#email-heading">Settings › Email</a> first)</span>
        {/if}
      </label>
      <label class="check">
        <input
          type="checkbox"
          checked={s.notify}
          disabled={!phone && !s.notify}
          data-testid="sched-notify"
          on:change={(e) => change({ notify: e.currentTarget.checked })}
        />
        {#if phone}
          Tell my phone how it went
        {:else}
          Tell my phone how it went <span class="muted"
            >(set up <a href="/settings#phone-heading">Settings › Phone</a> first)</span
          >
        {/if}
      </label>
    </div>

    <p class="hint">
      Each week is exported to the exports folder, where Station Player and Station Server find it{#if target.auto}, and
        sent to Station Server, as this station sends each week it exports{/if}. A week that's there already isn't made
      again, so nothing you've edited is replaced. A week plays from the Monday after it's made, when Station Server starts
      a new week (unless that station's week start is another day there). Times go by the clock of the computer Studio
      runs on{zone}.
    </p>

    {#if s.on && view.next}
      <p data-testid="sched-next">
        Next: <strong
          >{view.next.week ? `week ${view.next.week}` : "the week after Station Server's on air"}</strong
        >, made <strong>{clockText(view.next.at)}</strong>, to play
        <strong>{daysText(...view.next.plays)}</strong>.
      </p>
    {:else if s.on && view.next_at}
      <p data-testid="sched-next">Next: <strong>{clockText(view.next_at)}</strong></p>
    {/if}
    {#if needsLogin}
      <p class="warn" data-testid="sched-login">
        Studio has to be running then. Turn on Start at login in <a href="/settings">Settings</a> and it runs in the
        background. A time it misses runs as soon as it next starts.
      </p>
    {/if}

    <div class="actions">
      <button type="button" on:click={runNow} disabled={busy || !!view.running} data-testid="sched-run">
        {view.running ? `${view.running}…` : 'Run it now'}
      </button>
    </div>

    {#if view.runs.length}
      <h3>Runs</h3>
      <ul class="runs" aria-live="polite" data-testid="sched-runs">
        {#each view.runs.slice(0, 8) as run}
          <li class={run.status}>
            <span class="when">{whenText(run)}</span>
            <span class="what">
              {#if run.playlist_id}
                <a href="/playlists/{run.playlist_id}">{runText(run)}</a>
              {:else}
                {runText(run)}
              {/if}
            </span>
            {#if sentLine(run)}
              <span class="sent">{sentLine(run)}</span>
            {/if}
            {#each run.problems as problem}
              <span class="issue">{problem}</span>
            {/each}
          </li>
        {/each}
      </ul>
    {/if}

    {#if error}
      <p class="error" role="alert" data-testid="sched-error">{error}</p>
    {/if}
  </section>
{:else if error}
  <p class="error" role="alert" data-testid="sched-error">{error}</p>
{/if}

<style>
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    margin: 18px 0;
    padding: 16px 20px;
  }
  h2 {
    font-size: 18px;
    margin: 0 0 12px;
  }
  h3 {
    font-size: 15px;
    margin: 16px 0 6px;
  }
  label.on {
    font-weight: 600;
  }
  .row {
    align-items: flex-end;
    display: flex;
    flex-wrap: wrap;
    gap: 10px 20px;
    margin-top: 10px;
  }
  .row label {
    display: flex;
    flex-direction: column;
    font-weight: 600;
    gap: 4px;
  }
  label.check {
    align-items: center;
    display: flex;
    flex-direction: row;
    gap: 6px;
  }
  .row label.check {
    font-weight: 400;
  }
  .hint {
    color: var(--muted);
    font-size: 13px;
    margin: 12px 0 0;
  }
  .actions {
    margin-top: 12px;
  }
  .runs {
    display: flex;
    flex-direction: column;
    gap: 8px;
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .runs li {
    border-left: 3px solid var(--ok);
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 2px 0 2px 10px;
  }
  .runs li.problem {
    border-left-color: var(--warn);
  }
  .runs li.failed {
    border-left-color: var(--danger);
  }
  .runs li.skipped {
    border-left-color: var(--border);
  }
  .muted {
    color: var(--muted);
  }
  .when {
    color: var(--muted);
    font-size: 13px;
  }
  .sent {
    font-size: 13px;
  }
  .issue {
    color: var(--danger);
    font-size: 13px;
  }
  .warn {
    border-left: 3px solid var(--warn);
    margin: 12px 0 0;
    padding: 4px 0 4px 10px;
  }
  .error {
    color: var(--danger);
    margin: 12px 0 8px;
  }
</style>
