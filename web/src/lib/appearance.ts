/**
 * Settings › General › Appearance: light or dark, or match the computer.
 *
 * static/theme.js (loaded in app.html's <head>) colours the page before
 * it's drawn, from this browser's copy of the setting; this keeps it in
 * step with the one kept with the app (/api/appearance), which the Mac or
 * Windows window and a browser tab share. Without theme.js (unit tests)
 * these do nothing.
 */
export type Appearance = 'system' | 'light' | 'dark';

export const APPEARANCES: [Appearance, string][] = [
  ['system', 'Match the computer'],
  ['light', 'Light'],
  ['dark', 'Dark'],
];

type StationTheme = { get(): Appearance; set(choice: Appearance): void };

function theme(): StationTheme | null {
  if (typeof window === 'undefined') return null;
  return (window as unknown as { stationTheme?: StationTheme }).stationTheme ?? null;
}

const isAppearance = (v: unknown): v is Appearance => v === 'system' || v === 'light' || v === 'dark';

/** What this window shows now. */
export function currentAppearance(): Appearance {
  return theme()?.get() ?? 'dark';
}

/** Show `choice` in this window (and keep it as this browser's copy). */
export function showAppearance(choice: Appearance): void {
  theme()?.set(choice);
}

// Choices made in this window (chooseAppearance): a load asked for before
// one comes back with the older setting, and mustn't put it back.
let choices = 0;

/** Someone chose `choice` here (Settings): show it, and let no load that
 *  was already on its way undo it. */
export function chooseAppearance(choice: Appearance): void {
  choices += 1;
  showAppearance(choice);
}

/** The app's setting, shown here: at start, and when the window comes
 *  back into view (another window may have changed it). Quiet on failure:
 *  this browser's copy stays. */
export async function loadAppearance(fetchFn: typeof fetch = fetch): Promise<Appearance | null> {
  const before = choices;
  try {
    const res = await fetchFn('/api/appearance', { cache: 'no-store' });
    if (!res.ok) return null;
    const { appearance } = await res.json();
    if (!isAppearance(appearance)) return null;
    if (choices !== before) return null;  // chosen here meanwhile: that stands
    if (appearance !== currentAppearance()) showAppearance(appearance);
    return appearance;
  } catch {
    return null;
  }
}

/** Keep `choice` with the app. Throws with the reason if it can't. */
export async function saveAppearance(choice: Appearance, fetchFn: typeof fetch = fetch): Promise<void> {
  const res = await fetchFn('/api/appearance', {
    method: 'PUT',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ appearance: choice }),
  });
  if (!res.ok) {
    let reason = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === 'string') reason = body.detail;
    } catch {
      /* not JSON */
    }
    throw new Error(reason);
  }
}
