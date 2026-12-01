<script lang="ts">
  /**
   * Settings › Email: the person's own email account (its outgoing, SMTP,
   * server), that a station's Every week, by itself emails each week
   * through (engine/week_email.py), as Station Server's alerts do. Send a
   * test checks it reaches them. The password is kept by Studio and never
   * comes back: a blank one keeps it.
   */
  import { onMount } from 'svelte';
  import {
    errorText,
    getEmailAccount,
    saveEmailAccount,
    sendTestEmail,
    type EmailAccount,
    type EmailAccountIn,
  } from '$lib/api';

  export let fetchFn: typeof fetch = (...args) => fetch(...args);

  /** Common accounts' outgoing servers, filled in from the address. */
  const KNOWN: Record<string, { host: string; port: number; security: EmailAccount['security'] }> = {
    'gmail.com': { host: 'smtp.gmail.com', port: 587, security: 'starttls' },
    'googlemail.com': { host: 'smtp.gmail.com', port: 587, security: 'starttls' },
    'icloud.com': { host: 'smtp.mail.me.com', port: 587, security: 'starttls' },
    'me.com': { host: 'smtp.mail.me.com', port: 587, security: 'starttls' },
    'mac.com': { host: 'smtp.mail.me.com', port: 587, security: 'starttls' },
    'outlook.com': { host: 'smtp-mail.outlook.com', port: 587, security: 'starttls' },
    'hotmail.com': { host: 'smtp-mail.outlook.com', port: 587, security: 'starttls' },
    'live.com': { host: 'smtp-mail.outlook.com', port: 587, security: 'starttls' },
    'yahoo.com': { host: 'smtp.mail.yahoo.com', port: 465, security: 'ssl' },
  };

  let account: EmailAccount | null = null;
  let form: EmailAccountIn = { to: '', sender: '', host: '', port: 587, security: 'starttls', user: '', password: '' };
  let saving = false;
  let testing = false;
  let note: string | null = null;
  let error: string | null = null;

  /** The form, from what Studio keeps (its password never comes back). */
  const formOf = (a: EmailAccount): EmailAccountIn => ({
    to: a.to,
    sender: a.sender,
    host: a.host,
    port: a.port,
    security: a.security,
    user: a.user,
    password: '',
  });

  onMount(async () => {
    try {
      account = await getEmailAccount(fetchFn);
      form = formOf(account);
    } catch (e) {
      error = errorText(e);
    }
  });

  /** Typing the address of a common account fills in its server. */
  function filled(): void {
    const domain = form.to.split('@')[1]?.toLowerCase().trim() ?? '';
    const known = KNOWN[domain];
    if (known && !form.host) form = { ...form, ...known, user: form.user || form.to };
  }

  async function save(): Promise<void> {
    saving = true;
    error = null;
    note = null;
    try {
      account = await saveEmailAccount(form, fetchFn);
      form = formOf(account);
      note = account.ready ? 'Saved.' : 'Saved: email is off.';
    } catch (e) {
      error = errorText(e);
    } finally {
      saving = false;
    }
  }

  async function test(): Promise<void> {
    testing = true;
    error = null;
    note = null;
    try {
      const { sent } = await sendTestEmail(fetchFn);
      note = `Sent a test to ${sent}: check it arrived (and its spam folder).`;
    } catch (e) {
      error = errorText(e);
    } finally {
      testing = false;
    }
  }
</script>

<section class="card" aria-labelledby="email-heading" data-testid="email-settings">
  <h2 id="email-heading">Email</h2>
  <p class="help first">
    A station's <em>Every week, by itself</em> can email you each week it makes, with the week's playlist attached.
    It's sent through your own email account, as Station Server's alerts are.
  </p>

  {#if account}
    <form class="fields" on:submit|preventDefault={save}>
      <label>
        Send to
        <input type="email" bind:value={form.to} on:change={filled} placeholder="you@example.com" data-testid="email-to" />
      </label>
      <label>
        <span>From <span class="muted">(optional)</span></span>
        <input type="email" bind:value={form.sender} placeholder="station@example.com" data-testid="email-from" />
      </label>
      <label>
        Mail server
        <input type="text" bind:value={form.host} placeholder="smtp.gmail.com" spellcheck="false" data-testid="email-host" />
      </label>
      <label>
        Port
        <input type="text" inputmode="numeric" bind:value={form.port} data-testid="email-port" />
      </label>
      <label>
        Security
        <select bind:value={form.security} data-testid="email-security">
          <option value="starttls">STARTTLS (port 587)</option>
          <option value="ssl">SSL (port 465)</option>
          <option value="none">None</option>
        </select>
      </label>
      <label>
        User name
        <input
          type="text"
          bind:value={form.user}
          placeholder="usually your email address"
          autocomplete="off"
          spellcheck="false"
          data-testid="email-user"
        />
      </label>
      <label>
        Password
        <input
          type="password"
          bind:value={form.password}
          placeholder={account?.has_password ? 'Kept (type to change)' : ''}
          autocomplete="new-password"
          data-testid="email-password"
        />
      </label>
      {#if form.security === 'none' && form.user}
        <p class="warn" data-testid="email-insecure">
          Without security, the password goes over the network as it is: choose STARTTLS or SSL unless the mail
          server is on this computer.
        </p>
      {/if}
      <div class="actions">
        <button type="submit" class="btn-primary" disabled={saving} data-testid="email-save">
          {saving ? 'Saving…' : 'Save'}
        </button>
        {#if account?.ready}
          <button type="button" on:click={test} disabled={testing || saving} data-testid="email-test">
            {testing ? 'Sending…' : 'Send a test'}
          </button>
        {/if}
      </div>
    </form>
  {/if}

  {#if note}
    <p class="note" role="status" data-testid="email-note">{note}</p>
  {/if}
  {#if error}
    <p class="error" role="alert" data-testid="email-error">{error}</p>
  {/if}
  <p class="help">
    Your email provider's outgoing (SMTP) server. For Gmail or iCloud, make an app password in your account's
    security settings and use that, not your usual password. Empty Send to and Mail server, and save, to turn email
    off.
  </p>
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
  .fields {
    display: grid;
    gap: 10px 14px;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    margin-top: 14px;
  }
  .fields label {
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-weight: 600;
  }
  .actions {
    align-items: flex-end;
    display: flex;
    gap: 8px;
  }
  .help {
    color: var(--muted);
    margin: 14px 0 0;
  }
  .help.first {
    margin-top: 0;
  }
  .muted {
    color: var(--muted);
    font-weight: 400;
  }
  .note {
    margin: 12px 0 0;
  }
  .warn {
    border-left: 3px solid var(--warn);
    grid-column: 1 / -1;
    margin: 0;
    padding: 2px 0 2px 10px;
  }
  .error {
    color: var(--danger);
    margin: 12px 0 0;
  }
</style>
