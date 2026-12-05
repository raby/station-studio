<script lang="ts">
  /**
   * Settings › Backup: download a backup of everything in Studio, and
   * restore from one (api/routers/backup.py, station_studio/backup.py).
   *
   * Restoring is two steps: the chosen file is uploaded and checked, the
   * card says what's in it and what it replaces, and only Restore
   * replaces anything. Then the page loads again, as everything on it
   * may have changed, and says how it went (kept in sessionStorage
   * across the reload).
   */
  import { onMount } from 'svelte';
  import {
    backupUrl,
    errorText,
    forgetBackup,
    inspectBackup,
    restoreBackup,
    type RestoredBackup,
    type WaitingBackup,
  } from '$lib/api';
  import { revealFile } from '$lib/desktopApp';

  export let fetchFn: typeof fetch = (...args) => fetch(...args);
  /** Finder, File Explorer…: in the app, which can show a file. */
  export let fileManager: string | null = null;
  /** Loads the page again once restored (a test's stand-in). */
  export let reload: () => void = () => location.reload();

  const DONE_KEY = 'station-studio:restored';
  const NAMES_SHOWN = 6;

  let picker: HTMLInputElement;
  let waiting: WaitingBackup | null = null;
  let checking = false;
  let restoring = false;
  let error: string | null = null;
  /** Include passwords: off unless asked for, each time. */
  let passwords = false;
  let done: (RestoredBackup & { name: string | null }) | null = null;

  onMount(() => {
    try {
      const kept = sessionStorage.getItem(DONE_KEY);
      if (kept) {
        sessionStorage.removeItem(DONE_KEY);
        done = JSON.parse(kept);
      }
    } catch {
      // storage that can't be read (private browsing, say): nothing to show
    }
  });

  function plural(n: number, one: string, many = `${one}s`): string {
    return `${n.toLocaleString()} ${n === 1 ? one : many}`;
  }

  function when(iso: string): string {
    const date = new Date(iso);
    return Number.isNaN(date.getTime())
      ? iso
      : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
  }

  /** Station names (one a line: they can hold commas), the first few,
   *  then how many more. */
  function shown(stations: { name: string }[]): string[] {
    const names = stations.slice(0, NAMES_SHOWN).map((s) => s.name);
    const more = stations.length - names.length;
    return more > 0 ? [...names, `and ${more.toLocaleString()} more`] : names;
  }

  async function chosen(): Promise<void> {
    const file = picker.files?.[0];
    picker.value = ''; // the same file can be chosen again
    if (!file) return;
    error = null;
    done = null;
    await cancel();
    checking = true;
    try {
      waiting = await inspectBackup(file, fetchFn);
    } catch (e) {
      error = errorText(e);
    } finally {
      checking = false;
    }
  }

  async function cancel(): Promise<void> {
    const id = waiting?.id;
    waiting = null;
    if (id) await forgetBackup(id, fetchFn).catch(() => undefined);
  }

  async function restore(): Promise<void> {
    if (!waiting) return;
    restoring = true;
    error = null;
    try {
      const restored = await restoreBackup(waiting.id, fetchFn);
      try {
        sessionStorage.setItem(DONE_KEY, JSON.stringify({ ...restored, name: waiting.name }));
      } catch {
        // can't keep it across the reload: the page shows the backup's stations all the same
      }
      waiting = null;
      reload();
    } catch (e) {
      error = errorText(e);
      restoring = false;
    }
  }

  async function showSaved(): Promise<void> {
    if (!done) return;
    try {
      await revealFile(done.saved, fetchFn);
    } catch (e) {
      error = errorText(e);
    }
  }
</script>

<section class="card" aria-labelledby="backup-heading" data-testid="backup-settings">
  <h2 id="backup-heading">Backup</h2>
  <p class="help first">
    A backup is one file with everything in Studio: its stations, their songs and weeks, schedules and settings. Keep
    one somewhere safe, or restore it on another computer to move Studio there.
  </p>
  <label class="check">
    <input type="checkbox" bind:checked={passwords} data-testid="backup-passwords" />
    Include passwords
    <span class="muted">(your email password; left out otherwise, so you'd enter it again on another computer)</span>
  </label>
  <!-- always here, so the warning's read out as it appears -->
  <div aria-live="polite">
    {#if passwords}
      <p class="warn small" data-testid="backup-passwords-warning">
        Anyone with this backup can read your email password in it: keep it somewhere safe.
      </p>
    {/if}
  </div>

  <div class="actions">
    <a class="btn" href={backupUrl(passwords)} download data-testid="backup-download">Download a backup</a>
    <button
      type="button"
      on:click={() => picker.click()}
      disabled={checking || restoring}
      data-testid="backup-choose"
    >
      {checking ? 'Checking it…' : 'Restore from a backup…'}
    </button>
    <input
      type="file"
      accept=".zip,.db,application/zip"
      bind:this={picker}
      on:change={chosen}
      hidden
      data-testid="backup-file"
    />
  </div>
  <p class="help small">A backup goes to your Downloads folder.</p>

  <!-- always here, so what's in a backup is read out as it appears -->
  <div aria-live="polite">
  {#if waiting}
    <div class="waiting" data-testid="backup-waiting">
      <p>
        <strong>{waiting.name ?? 'This backup'}</strong>
        {#if waiting.created && waiting.version}
          was made {when(waiting.created)} by Station Studio {waiting.version}.
        {:else}
          is a copy of Studio's database.
        {/if}
      </p>
      <p data-testid="backup-contents">
        {#if waiting.stations.length}
          It has {plural(waiting.stations.length, 'station')}, {plural(waiting.songs, 'song')} and {plural(
            waiting.weeks,
            'week',
          )}:
        {:else}
          It has no stations.
        {/if}
      </p>
      {#if waiting.stations.length}
        <ul class="stations" data-testid="backup-stations">
          {#each shown(waiting.stations) as name}
            <li>{name}</li>
          {/each}
        </ul>
      {/if}
      {#if waiting.passwords}
        <p data-testid="backup-has-passwords">Your email password is in it.</p>
      {/if}
      {#if waiting.older}
        <p data-testid="backup-older">It's from an older Studio: it's updated as it's restored.</p>
      {/if}
      <p class="warn">
        Restoring replaces everything in Studio now with what's in the backup. What's here now is saved first, as a
        backup in Studio's backups folder, so you can go back.
      </p>
      <div class="actions">
        <button
          type="button"
          class="btn-primary danger"
          on:click={restore}
          disabled={restoring}
          data-testid="backup-restore"
        >
          {restoring ? 'Restoring…' : 'Restore'}
        </button>
        <button type="button" on:click={cancel} disabled={restoring} data-testid="backup-cancel">Cancel</button>
      </div>
    </div>
  {/if}
  </div>

  {#if done}
    <div class="done" role="status" data-testid="backup-done">
      <p>
        Restored{done.name ? ` from ${done.name}` : ''}: {plural(done.about.stations.length, 'station')}.
        What was here before is saved as a backup:
      </p>
      <p class="folder-row">
        <code data-testid="backup-saved">{done.saved}</code>
        {#if fileManager}
          <button type="button" on:click={showSaved} data-testid="backup-reveal">Show in {fileManager}</button>
        {/if}
      </p>
      {#each done.notes as line}
        <p class="note" data-testid="backup-note">{line}</p>
      {/each}
    </div>
  {/if}

  {#if error}
    <p class="error" role="alert" data-testid="backup-error">{error}</p>
  {/if}
</section>

<style>
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    margin-top: 18px;
    padding: 18px 20px;
  }
  h2 {
    font-size: 18px;
    margin: 0 0 10px;
  }
  .help {
    color: var(--muted);
    margin: 14px 0 0;
  }
  .help.first {
    margin-top: 0;
  }
  .help.small {
    font-size: 13px;
    margin-top: 8px;
  }
  .actions {
    align-items: center;
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 14px;
  }
  .waiting,
  .done {
    border: 1px solid var(--border);
    border-radius: var(--radius);
    margin-top: 14px;
    padding: 12px 14px;
  }
  .waiting p,
  .done p {
    margin: 0 0 8px;
  }
  .stations {
    margin: 0 0 8px;
    padding-left: 20px;
  }
  .warn {
    font-weight: 600;
  }
  .warn.small {
    font-size: 13px;
    margin: 6px 0 0;
  }
  .check {
    align-items: baseline;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 12px;
  }
  .muted {
    color: var(--muted);
  }
  /* the download looks like the buttons beside it */
  .btn {
    background: var(--panel-2);
    border: 1px solid var(--border-strong);
    border-radius: 8px;
    color: var(--text);
    font-weight: 550;
    padding: 6px 13px;
    text-decoration: none;
  }
  .btn:hover {
    background: var(--panel-3);
    border-color: var(--faint);
  }
  /* as ConfirmDialog's: it replaces everything */
  .btn-primary.danger {
    background: var(--danger);
    border-color: var(--danger);
  }
  .btn-primary.danger:hover:not(:disabled) {
    background: var(--danger);
    border-color: var(--danger);
    filter: brightness(0.92);
  }
  .folder-row {
    align-items: center;
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .folder-row code {
    overflow-wrap: anywhere;
  }
  .error {
    color: var(--danger);
    margin: 12px 0 0;
  }
</style>
