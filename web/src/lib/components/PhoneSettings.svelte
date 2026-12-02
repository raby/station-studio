<script lang="ts">
  /**
   * Settings › Phone: the ntfy topic a station's Every week, by itself
   * tells the phone through, how each week went (engine/week_notify.py),
   * as Station Server's alerts do. Send a test checks it reaches them.
   */
  import { onMount } from 'svelte';
  import { errorText, getPhoneSetting, savePhoneSetting, sendTestNotification } from '$lib/api';

  export let fetchFn: typeof fetch = (...args) => fetch(...args);

  let kept: string | null = null;
  let topic = '';
  let saving = false;
  let testing = false;
  let note: string | null = null;
  let error: string | null = null;

  onMount(async () => {
    try {
      kept = (await getPhoneSetting(fetchFn)).ntfy;
      topic = kept;
    } catch (e) {
      error = errorText(e);
    }
  });

  /** A name nobody would guess, as anyone who knows a topic can read it. */
  function suggest(): void {
    const bytes = crypto.getRandomValues(new Uint8Array(9));
    const tail = Array.from(bytes, (b) => 'abcdefghijkmnpqrstuvwxyz23456789'[b % 32]).join('');
    topic = `https://ntfy.sh/station-${tail}`;
  }

  async function save(): Promise<void> {
    saving = true;
    error = null;
    note = null;
    try {
      kept = (await savePhoneSetting({ ntfy: topic }, fetchFn)).ntfy;
      topic = kept;
      note = kept ? 'Saved.' : 'Saved: phone notifications are off.';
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
      await sendTestNotification(fetchFn);
      note = 'Sent a test: check it arrived on your phone.';
    } catch (e) {
      error = errorText(e);
    } finally {
      testing = false;
    }
  }
</script>

<section class="card" aria-labelledby="phone-heading" data-testid="phone-settings">
  <h2 id="phone-heading">Phone</h2>
  <p class="help first">
    A station's <em>Every week, by itself</em> can tell your phone how each week went: made and sent, or what went
    wrong. It's through ntfy, as Station Server's alerts are, so the same topic can take both.
  </p>

  {#if kept !== null}
    <form class="fields" on:submit|preventDefault={save}>
      <label>
        ntfy topic
        <input
          type="text"
          bind:value={topic}
          placeholder="https://ntfy.sh/your-topic-name"
          autocomplete="off"
          spellcheck="false"
          data-testid="phone-topic"
        />
      </label>
      <div class="actions">
        {#if !topic}
          <button type="button" on:click={suggest} data-testid="phone-suggest">Make up a topic name</button>
        {/if}
        <button type="submit" class="btn-primary" disabled={saving || topic === kept} data-testid="phone-save">
          {saving ? 'Saving…' : 'Save'}
        </button>
        {#if kept}
          <!-- the saved topic's tested: save a changed one first -->
          <button
            type="button"
            on:click={test}
            disabled={testing || saving || topic !== kept}
            title={topic !== kept ? 'Save first, then send a test' : undefined}
            data-testid="phone-test"
          >
            {testing ? 'Sending…' : 'Send a test'}
          </button>
        {/if}
      </div>
    </form>
  {/if}

  {#if note}
    <p class="note" role="status" data-testid="phone-note">{note}</p>
  {/if}
  {#if error}
    <p class="error" role="alert" data-testid="phone-error">{error}</p>
  {/if}
  <p class="help">
    Install the free ntfy app (iPhone or Android), tap +, and subscribe to the same topic name. Anyone who knows the
    name can read the notifications, so use one that's hard to guess. A topic on an ntfy server of your own works too.
    Empty it, and save, to turn phone notifications off.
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
    grid-template-columns: minmax(260px, 1fr) auto;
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
  .note {
    margin: 12px 0 0;
  }
  .error {
    color: var(--danger);
    margin: 12px 0 0;
  }
  @media (max-width: 560px) {
    .fields {
      grid-template-columns: 1fr;
    }
  }
</style>
