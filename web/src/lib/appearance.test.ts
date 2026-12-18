import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { chooseAppearance, currentAppearance, loadAppearance, saveAppearance, showAppearance } from './appearance';

// The real static/theme.js, as app.html loads it (jsdom has no
// matchMedia, so "Match the computer" comes out dark here).
const THEME_JS = readFileSync(resolve(__dirname, '../../static/theme.js'), 'utf8');
function loadThemeJs() {
  new Function(THEME_JS)();
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

describe('Settings › General › Appearance (theme.js and $lib/appearance)', () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.theme;
  });
  afterEach(() => {
    delete (window as unknown as { stationTheme?: unknown }).stationTheme;
  });

  it('does nothing without theme.js (and says dark, the default)', () => {
    expect(currentAppearance()).toBe('dark');
    showAppearance('light');
    expect(document.documentElement.dataset.theme).toBeUndefined();
  });

  it("theme.js starts from this browser's copy, and set() keeps one", () => {
    localStorage.setItem('appearance', 'light');
    loadThemeJs();
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(currentAppearance()).toBe('light');
    showAppearance('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(localStorage.getItem('appearance')).toBe('dark');
    // Anything else is the default, dark.
    showAppearance('purple' as never);
    expect(currentAppearance()).toBe('dark');
  });

  it("theme.js keeps another window's document in step until it lets go", () => {
    loadThemeJs();
    const other = document.implementation.createHTMLDocument('mini');
    const stop = (window as unknown as { stationTheme: { follow(d: Document): () => void } }).stationTheme.follow(other);
    showAppearance('light');
    expect(other.documentElement.dataset.theme).toBe('light');
    stop();
    showAppearance('dark');
    expect(other.documentElement.dataset.theme).toBe('light');
  });

  it("loadAppearance shows the app's setting, and leaves it on failure", async () => {
    loadThemeJs();
    expect(await loadAppearance(vi.fn(async () => json({ appearance: 'light' })) as unknown as typeof fetch)).toBe('light');
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(await loadAppearance(vi.fn(async () => json({}, 500)) as unknown as typeof fetch)).toBeNull();
    expect(await loadAppearance(vi.fn(async () => json({ appearance: 'neon' })) as unknown as typeof fetch)).toBeNull();
    expect(
      await loadAppearance(vi.fn(async () => {
        throw new Error('offline');
      }) as unknown as typeof fetch),
    ).toBeNull();
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it("a load that was on its way when one's chosen here doesn't undo it", async () => {
    loadThemeJs();
    let answer: (r: Response) => void = () => {};
    const slow = vi.fn(() => new Promise<Response>((r) => (answer = r))) as unknown as typeof fetch;
    const loading = loadAppearance(slow);
    chooseAppearance('light');
    answer(json({ appearance: 'dark' }));
    expect(await loading).toBeNull();
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('saveAppearance puts it and gives the reason when refused', async () => {
    const fetchFn = vi.fn(async () => json({ appearance: 'dark' }));
    await saveAppearance('dark', fetchFn as unknown as typeof fetch);
    expect(fetchFn).toHaveBeenCalledWith('/api/appearance', expect.objectContaining({ method: 'PUT', body: '{"appearance":"dark"}' }));
    const refused = vi.fn(async () => json({ detail: 'appearance is one of: system, light, dark' }, 400));
    await expect(saveAppearance('dark', refused as unknown as typeof fetch)).rejects.toThrow('one of: system, light, dark');
  });
});
