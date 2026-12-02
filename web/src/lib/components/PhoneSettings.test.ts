import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import '@testing-library/jest-dom/vitest';
import Phone from './PhoneSettings.svelte';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function studio(opts: { kept?: string; test?: Response } = {}) {
  let kept = opts.kept ?? '';
  const calls: [string, RequestInit | undefined][] = [];
  const fetchFn = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push([url, init]);
    if (url === '/api/phone' && init?.method === 'PUT') {
      const { ntfy } = JSON.parse(String(init.body));
      if (ntfy && !/^https?:\/\/[^/\s]+\/[\w-]{1,64}$/.test(ntfy.trim())) {
        return json({ detail: 'The phone notification topic is a link like https://ntfy.sh/your-topic-name' }, 400);
      }
      kept = ntfy.trim();
      return json({ ntfy: kept });
    }
    if (url === '/api/phone') return json({ ntfy: kept });
    if (url === '/api/phone/test') return opts.test ?? json({ sent: kept });
    return json({ detail: 'not found' }, 404);
  }) as unknown as typeof fetch;
  return { fetchFn, calls };
}

describe('Settings › Phone', () => {
  afterEach(() => cleanup());

  it('makes up a topic name hard to guess, and saves it', async () => {
    const { fetchFn, calls } = studio();
    const { findByTestId, getByTestId, queryByTestId } = render(Phone, { props: { fetchFn } });
    const topic = (await findByTestId('phone-topic')) as HTMLInputElement;
    expect(queryByTestId('phone-test')).toBeNull(); // nothing to test yet
    expect((getByTestId('phone-save') as HTMLButtonElement).disabled).toBe(true); // nothing changed
    await fireEvent.click(getByTestId('phone-suggest'));
    expect(topic.value).toMatch(/^https:\/\/ntfy\.sh\/station-[a-z2-9]{9}$/);
    const made = topic.value;
    await fireEvent.click(getByTestId('phone-save'));
    expect(await findByTestId('phone-note')).toHaveTextContent('Saved.');
    const put = calls.find(([, i]) => i?.method === 'PUT');
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({ ntfy: made });
    expect(queryByTestId('phone-suggest')).toBeNull();
    expect(getByTestId('phone-test')).toBeInTheDocument();
  });

  it('says what a topic looks like', async () => {
    const { fetchFn } = studio();
    const { findByTestId, getByTestId } = render(Phone, { props: { fetchFn } });
    await fireEvent.input(await findByTestId('phone-topic'), { target: { value: 'my-topic' } });
    await fireEvent.click(getByTestId('phone-save'));
    expect(await findByTestId('phone-error')).toHaveTextContent('a link like https://ntfy.sh/your-topic-name');
  });

  it('sends a test, and says why one went wrong', async () => {
    const kept = 'https://ntfy.sh/station-k7m2q';
    const ok = studio({ kept });
    const first = render(Phone, { props: { fetchFn: ok.fetchFn } });
    await waitFor(() => expect((first.getByTestId('phone-topic') as HTMLInputElement).value).toBe(kept));
    const send = first.getByTestId('phone-test') as HTMLButtonElement;
    await fireEvent.input(first.getByTestId('phone-topic'), { target: { value: `${kept}-new` } });
    expect(send.disabled).toBe(true); // it'd test the saved one: save first
    expect(send.title).toBe('Save first, then send a test');
    await fireEvent.input(first.getByTestId('phone-topic'), { target: { value: kept } });
    expect(send.disabled).toBe(false);
    await fireEvent.click(send);
    expect(await first.findByTestId('phone-note')).toHaveTextContent('Sent a test: check it arrived on your phone.');
    cleanup();
    const bad = studio({ kept, test: json({ detail: 'ntfy.sh is turning notifications away, as too many were sent: try again later.' }, 400) });
    const { findByTestId } = render(Phone, { props: { fetchFn: bad.fetchFn } });
    await fireEvent.click(await findByTestId('phone-test'));
    expect(await findByTestId('phone-error')).toHaveTextContent('too many were sent');
  });

  it('turns off when emptied', async () => {
    const { fetchFn } = studio({ kept: 'https://ntfy.sh/station-k7m2q' });
    const { findByTestId, getByTestId, queryByTestId } = render(Phone, { props: { fetchFn } });
    const topic = await findByTestId('phone-topic');
    await waitFor(() => expect(getByTestId('phone-test')).toBeInTheDocument());
    await fireEvent.input(topic, { target: { value: '' } });
    await fireEvent.click(getByTestId('phone-save'));
    expect(await findByTestId('phone-note')).toHaveTextContent('Saved: phone notifications are off.');
    expect(queryByTestId('phone-test')).toBeNull();
  });
});
