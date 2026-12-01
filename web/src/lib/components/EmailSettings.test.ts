import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import '@testing-library/jest-dom/vitest';
import Email from './EmailSettings.svelte';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

const NONE = { to: '', sender: '', host: '', port: 587, security: 'starttls', user: '', has_password: false, ready: false };

function studio(opts: { kept?: typeof NONE; test?: Response } = {}) {
  let kept = opts.kept ?? NONE;
  const calls: [string, RequestInit | undefined][] = [];
  const fetchFn = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push([url, init]);
    if (url === '/api/email' && init?.method === 'PUT') {
      const body = JSON.parse(String(init.body));
      if (body.host === 'smtp.example.com' && !body.to) return json({ detail: 'Enter the address to send to' }, 400);
      kept = { ...kept, ...body, port: Number(body.port), has_password: kept.has_password || !!body.password,
        ready: !!(body.to && body.host) };
      delete (kept as Record<string, unknown>).password;
      return json(kept);
    }
    if (url === '/api/email') return json(kept);
    if (url === '/api/email/test') return opts.test ?? json({ sent: kept.to });
    return json({ detail: 'not found' }, 404);
  }) as unknown as typeof fetch;
  return { fetchFn, calls };
}

describe('Settings › Email', () => {
  afterEach(() => cleanup());

  it("fills in a common account's server from the address, and saves", async () => {
    const { fetchFn, calls } = studio();
    const { findByTestId, getByTestId } = render(Email, { props: { fetchFn } });
    const to = (await findByTestId('email-to')) as HTMLInputElement;
    await fireEvent.input(to, { target: { value: 'rob@icloud.com' } });
    await fireEvent.change(to);
    expect((getByTestId('email-host') as HTMLInputElement).value).toBe('smtp.mail.me.com');
    expect((getByTestId('email-user') as HTMLInputElement).value).toBe('rob@icloud.com');
    await fireEvent.input(getByTestId('email-password'), { target: { value: 'abcd-efgh' } });
    await fireEvent.click(getByTestId('email-save'));
    expect(await findByTestId('email-note')).toHaveTextContent('Saved.');
    const put = calls.find(([, i]) => i?.method === 'PUT');
    expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
      to: 'rob@icloud.com', host: 'smtp.mail.me.com', port: 587, security: 'starttls', password: 'abcd-efgh',
    });
    // The password isn't shown again; blank keeps it.
    await waitFor(() => expect((getByTestId('email-password') as HTMLInputElement).value).toBe(''));
    expect((getByTestId('email-password') as HTMLInputElement).placeholder).toBe('Kept (type to change)');
  });

  it('warns that without security the password goes as it is', async () => {
    const { fetchFn } = studio({ kept: { ...NONE, host: 'mail.example.com', security: 'none' } });
    const { findByTestId, queryByTestId, getByTestId } = render(Email, { props: { fetchFn } });
    await findByTestId('email-save');
    expect(queryByTestId('email-insecure')).toBeNull(); // no user name, no password
    await fireEvent.input(getByTestId('email-user'), { target: { value: 'rob' } });
    expect(await findByTestId('email-insecure')).toHaveTextContent('the password goes over the network');
  });

  it("doesn't fill over a server already given", async () => {
    const { fetchFn } = studio({ kept: { ...NONE, host: 'mail.example.com' } });
    const { findByTestId, getByTestId } = render(Email, { props: { fetchFn } });
    await waitFor(async () => expect(((await findByTestId('email-host')) as HTMLInputElement).value).toBe('mail.example.com'));
    const to = getByTestId('email-to') as HTMLInputElement;
    await fireEvent.input(to, { target: { value: 'rob@gmail.com' } });
    await fireEvent.change(to);
    expect((getByTestId('email-host') as HTMLInputElement).value).toBe('mail.example.com');
  });

  it('sends a test once set up, and says what went wrong', async () => {
    const ready = { ...NONE, to: 'rob@example.com', host: 'smtp.gmail.com', user: 'rob', has_password: true, ready: true };
    const { fetchFn } = studio({ kept: ready });
    const { findByTestId } = render(Email, { props: { fetchFn } });
    await fireEvent.click(await findByTestId('email-test'));
    expect(await findByTestId('email-note')).toHaveTextContent('Sent a test to rob@example.com');
    cleanup();
    const failing = studio({ kept: ready, test: json({ detail: "The mail server didn't accept the user name and password." }, 400) });
    const second = render(Email, { props: { fetchFn: failing.fetchFn } });
    await fireEvent.click(await second.findByTestId('email-test'));
    expect(await second.findByTestId('email-error')).toHaveTextContent("didn't accept the user name and password");
  });

  it("no test before it is set up, and what's missing is said", async () => {
    const { fetchFn } = studio();
    const { findByTestId, queryByTestId, getByTestId } = render(Email, { props: { fetchFn } });
    await findByTestId('email-save');
    expect(queryByTestId('email-test')).toBeNull();
    await fireEvent.input(getByTestId('email-host'), { target: { value: 'smtp.example.com' } });
    await fireEvent.click(getByTestId('email-save'));
    expect(await findByTestId('email-error')).toHaveTextContent('Enter the address to send to');
  });
});
