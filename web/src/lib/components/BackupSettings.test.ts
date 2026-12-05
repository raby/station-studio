import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import '@testing-library/jest-dom/vitest';
import Backup from './BackupSettings.svelte';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const ABOUT = {
  created: '2026-12-04T09:30:00',
  version: '1.30.0',
  stations: [
    { slug: 'rebirth-radio', name: 'Rebirth Radio' },
    { slug: 'rebirth-classics', name: 'Rebirth Classics' },
  ],
  songs: 12345,
  weeks: 87,
  email_password: true,
  passwords: false,
  older: false,
};
const RESTORED = {
  about: ABOUT,
  saved: '/Users/rob/.station-studio/backups/before-restore-20261204-093000.zip',
  notes: ['Enter your email password again in Settings › Email: this backup left it out.'],
};

function studio(opts: { inspect?: Response; restore?: Response; reveal?: Response } = {}) {
  const calls: [string, RequestInit | undefined][] = [];
  const fetchFn = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push([url, init]);
    if (url === '/api/backup/inspect') return opts.inspect ?? json({ id: 'up1', name: 'Station Studio backup.zip', ...ABOUT });
    if (url.startsWith('/api/backup/inspect/')) return json({ ok: true });
    if (url === '/api/backup/restore') return opts.restore ?? json(RESTORED);
    if (url === '/api/app/reveal') return opts.reveal ?? json({ ok: true });
    return json({ detail: 'not found' }, 404);
  }) as unknown as typeof fetch;
  return { fetchFn, calls };
}

async function choose(input: HTMLElement, file = new File(['zip'], 'Station Studio backup.zip')) {
  Object.defineProperty(input, 'files', { value: [file], configurable: true });
  await fireEvent.change(input);
}

describe('Settings › Backup', () => {
  beforeEach(() => sessionStorage.clear());
  afterEach(() => cleanup());

  it('downloads a backup from a link the Mac app saves to Downloads', () => {
    const { getByTestId } = render(Backup, { props: { fetchFn: studio().fetchFn } });
    const link = getByTestId('backup-download');
    expect(link.getAttribute('href')).toBe('/api/backup');
    expect(link.hasAttribute('download')).toBe(true);
  });

  it('includes passwords only when asked, saying to keep it safe', async () => {
    const { getByTestId, queryByTestId } = render(Backup, { props: { fetchFn: studio().fetchFn } });
    const tick = getByTestId('backup-passwords') as HTMLInputElement;
    expect(tick.checked).toBe(false);
    expect(queryByTestId('backup-passwords-warning')).toBeNull();
    await fireEvent.click(tick);
    expect(getByTestId('backup-download').getAttribute('href')).toBe('/api/backup?passwords=true');
    const warning = getByTestId('backup-passwords-warning');
    expect(warning).toHaveTextContent('Anyone with this backup can read your email password in it');
    expect(warning.parentElement?.getAttribute('aria-live')).toBe('polite'); // read out as it appears
    await fireEvent.click(tick);
    expect(getByTestId('backup-download').getAttribute('href')).toBe('/api/backup');
  });

  it('says when a chosen backup has the password in it', async () => {
    const inspect = json({ id: 'up3', name: 'b.zip', ...ABOUT, passwords: true });
    const { getByTestId, findByTestId } = render(Backup, { props: { fetchFn: studio({ inspect }).fetchFn } });
    await choose(getByTestId('backup-file'));
    expect(await findByTestId('backup-has-passwords')).toHaveTextContent('Your email password is in it.');
  });

  it("says what's in a backup before restoring, then restores and loads the page again", async () => {
    const { fetchFn, calls } = studio();
    const reload = vi.fn();
    const { getByTestId, findByTestId, queryByTestId } = render(Backup, { props: { fetchFn, reload } });
    await choose(getByTestId('backup-file'));
    const waiting = await findByTestId('backup-waiting');
    expect(waiting).toHaveTextContent('Station Studio backup.zip was made');
    expect(waiting).toHaveTextContent('by Station Studio 1.30.0.');
    expect(getByTestId('backup-contents')).toHaveTextContent('It has 2 stations, 12,345 songs and 87 weeks:');
    expect([...getByTestId('backup-stations').querySelectorAll('li')].map((li) => li.textContent)).toEqual([
      'Rebirth Radio',
      'Rebirth Classics',
    ]);
    expect(waiting).toHaveTextContent('Restoring replaces everything in Studio now');
    const upload = calls.find(([u]) => u === '/api/backup/inspect');
    expect((upload?.[1]?.body as FormData).get('file')).toBeInstanceOf(File);
    expect(reload).not.toHaveBeenCalled(); // nothing replaced yet

    await fireEvent.click(getByTestId('backup-restore'));
    await waitFor(() => expect(reload).toHaveBeenCalled());
    const sent = calls.find(([u]) => u === '/api/backup/restore');
    expect(JSON.parse(String(sent?.[1]?.body))).toEqual({ id: 'up1' });
    expect(queryByTestId('backup-waiting')).toBeNull();
    expect(JSON.parse(sessionStorage.getItem('station-studio:restored') ?? '{}').saved).toBe(RESTORED.saved);
  });

  it('says how the restore went once the page is back, with where what was here went', async () => {
    sessionStorage.setItem('station-studio:restored', JSON.stringify({ ...RESTORED, name: 'Station Studio backup.zip' }));
    const { fetchFn, calls } = studio();
    const { findByTestId, getByTestId, getAllByTestId } = render(Backup, { props: { fetchFn, fileManager: 'Finder' } });
    expect(await findByTestId('backup-done')).toHaveTextContent('Restored from Station Studio backup.zip: 2 stations.');
    expect(getByTestId('backup-saved')).toHaveTextContent(RESTORED.saved);
    expect(getAllByTestId('backup-note').map((n) => n.textContent)).toEqual(RESTORED.notes);
    await fireEvent.click(getByTestId('backup-reveal'));
    const shown = calls.find(([u]) => u === '/api/app/reveal');
    expect(JSON.parse(String(shown?.[1]?.body))).toEqual({ path: RESTORED.saved });
    expect(sessionStorage.getItem('station-studio:restored')).toBeNull(); // once
  });

  it('shows no Show in Finder outside the app', async () => {
    sessionStorage.setItem('station-studio:restored', JSON.stringify({ ...RESTORED, name: null }));
    const { findByTestId, queryByTestId } = render(Backup, { props: { fetchFn: studio().fetchFn } });
    expect(await findByTestId('backup-done')).toHaveTextContent('Restored: 2 stations.');
    expect(queryByTestId('backup-reveal')).toBeNull();
  });

  it('describes a database copy, a long list of stations and an older backup', async () => {
    const stations = Array.from({ length: 9 }, (_, i) => ({ slug: `s${i}`, name: `Station ${i + 1}` }));
    const inspect = json({ id: 'up2', name: 'before-update-20261121-143000.db', ...ABOUT, created: null, version: null, stations, songs: 1, weeks: 0, older: true });
    const { getByTestId, findByTestId } = render(Backup, { props: { fetchFn: studio({ inspect }).fetchFn } });
    await choose(getByTestId('backup-file'));
    expect(await findByTestId('backup-waiting')).toHaveTextContent('before-update-20261121-143000.db is a copy of Studio\'s database.');
    expect(getByTestId('backup-contents')).toHaveTextContent('It has 9 stations, 1 song and 0 weeks:');
    expect([...getByTestId('backup-stations').querySelectorAll('li')].map((li) => li.textContent)).toEqual([
      'Station 1', 'Station 2', 'Station 3', 'Station 4', 'Station 5', 'Station 6', 'and 3 more',
    ]);
    expect(getByTestId('backup-older')).toHaveTextContent("It's from an older Studio: it's updated as it's restored.");
  });

  it("says why a file isn't a backup, and why a restore couldn't happen", async () => {
    const inspect = json({ detail: "That isn't a Station Studio backup: choose the .zip a backup was saved as." }, 400);
    const first = render(Backup, { props: { fetchFn: studio({ inspect }).fetchFn } });
    await choose(first.getByTestId('backup-file'), new File(['x'], 'notes.txt'));
    expect(await first.findByTestId('backup-error')).toHaveTextContent("That isn't a Station Studio backup");
    expect(first.queryByTestId('backup-waiting')).toBeNull();
    cleanup();

    const restore = json({ detail: "A week is being made: try again when it's done." }, 409);
    const reload = vi.fn();
    const { getByTestId, findByTestId } = render(Backup, { props: { fetchFn: studio({ restore }).fetchFn, reload } });
    await choose(getByTestId('backup-file'));
    await fireEvent.click(await findByTestId('backup-restore'));
    expect(await findByTestId('backup-error')).toHaveTextContent('A week is being made');
    expect(getByTestId('backup-waiting')).toBeInTheDocument(); // can try again
    expect((getByTestId('backup-restore') as HTMLButtonElement).disabled).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });

  it('lets go of a chosen backup on Cancel', async () => {
    const { fetchFn, calls } = studio();
    const { getByTestId, findByTestId, queryByTestId } = render(Backup, { props: { fetchFn } });
    await choose(getByTestId('backup-file'));
    await fireEvent.click(await findByTestId('backup-cancel'));
    expect(queryByTestId('backup-waiting')).toBeNull();
    expect(calls.some(([u, i]) => u === '/api/backup/inspect/up1' && i?.method === 'DELETE')).toBe(true);
  });
});
