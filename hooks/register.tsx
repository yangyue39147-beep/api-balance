import type { Register } from '@minimax/mcode-plugin-extension';
import { Box, Button, Link, Text } from '@minimax/mcode-plugin-extension/ui';

import { state, type BalanceInfo } from './state';

export { state };

type RawBalance = {
  ok?: boolean;
  provider_name?: string;
  model?: string;
  currency?: string;
  total?: number | null;
  source?: string;
  message?: string;
  hint?: string;
};

const SYMBOLS: Record<string, string> = { CNY: '\u00a5', USD: '$', EUR: '\u20ac', tokens: '' };

// How often a conversation asks for its balance again.
const REFRESH_MS = 10_000;
// Two events of the same conversation must not fire two requests at once.
const MIN_GAP_MS = 3_000;
// The host allows 60 MCP calls a minute for the whole plugin and many conversations can be open
// at the same time, so every poll takes a slot from one shared budget.
const POLL_BUDGET_PER_MIN = 18;

// Module state is shared by every conversation, so each map is keyed by session id.
const lastRequestAt = new Map<string, number>();
const inFlight = new Set<string>();
const timers = new Map<string, { dispose: () => void }>();
const pollSlots: number[] = [];

function takePollSlot(now: number): boolean {
  const cutoff = now - 60_000;
  while (pollSlots.length && pollSlots[0] < cutoff) pollSlots.shift();
  if (pollSlots.length >= POLL_BUDGET_PER_MIN) return false;
  pollSlots.push(now);
  return true;
}

function formatAmount(raw: RawBalance): string {
  const total = raw.total;
  if (total === undefined || total === null || Number.isNaN(total)) return '--';
  const currency = raw.currency ?? 'CNY';
  if (currency === 'credits') return '';
  if (currency === 'percent') return total + '%';
  const symbol = SYMBOLS[currency] ?? '';
  return symbol + total.toFixed(2);
}

function toInfo(raw: RawBalance): BalanceInfo {
  return {
    ok: raw.ok === true,
    providerName: raw.provider_name ?? raw.source ?? 'API',
    model: raw.model ?? '',
    currency: raw.currency ?? '',
    amount: formatAmount(raw),
    source: raw.source ?? '',
    message: raw.message ?? '',
    hint: raw.hint ?? '',
    updatedAt: Date.now(),
  };
}

function parse(raw: string): RawBalance {
  try {
    return JSON.parse(raw) as RawBalance;
  } catch {
    return { ok: false, message: '\u4f59\u989d\u8fd4\u56de\u4e0d\u662f JSON', hint: '\u89e3\u6790\u5931\u8d25' };
  }
}

// One failed poll is not evidence that the balance is gone: keep the last good figure by default.
function failureInfo(error: unknown, previous: BalanceInfo | null): BalanceInfo {
  if (previous && previous.ok) return previous;
  return {
    ok: false,
    providerName: 'API',
    model: '',
    currency: '',
    amount: '--',
    source: 'error',
    message: error instanceof Error ? error.message : String(error),
    hint: '\u67e5\u8be2\u5931\u8d25',
    updatedAt: Date.now(),
  };
}

export const register: Register = (on) => {
  on('session.start', async (ctx) => {
    const sessionId = ctx.session.id;
    lastRequestAt.set(sessionId, 0);
    inFlight.delete(sessionId);
    try {
      const result = await ctx.mcp.call('balance', 'balance', { sessionId, model: ctx.session.model });
      const first = result.content[0];
      const text = first?.type === 'text' ? String(first.text) : '{}';
      await ctx.state.set('balance', toInfo(parse(text)));
    } catch (error) {
      await ctx.state.set('balance', failureInfo(error, ctx.state.get('balance')));
    }
    await ctx.ui.invalidate();

    // One timer per conversation, replacing any left over by an earlier activation.
    const existing = timers.get(sessionId);
    if (existing) {
      try {
        existing.dispose();
      } catch {
        // The earlier activation is gone; its timer went with it.
      }
    }
    timers.set(
      sessionId,
      ctx.clock.every(REFRESH_MS, async () => {
        try {
          if (inFlight.has(sessionId)) return;
          const now = ctx.clock.now();
          if (now - (lastRequestAt.get(sessionId) ?? 0) < MIN_GAP_MS) return;
          if (!takePollSlot(now)) return;
          inFlight.add(sessionId);
          lastRequestAt.set(sessionId, now);
          try {
            const result = await ctx.mcp.call('balance', 'balance', { sessionId, model: ctx.session.model });
            const first = result.content[0];
            const text = first?.type === 'text' ? String(first.text) : '{}';
            await ctx.state.set('balance', toInfo(parse(text)));
          } catch (error) {
            await ctx.state.set('balance', failureInfo(error, ctx.state.get('balance')));
          } finally {
            inFlight.delete(sessionId);
          }
          await ctx.ui.invalidate();
        } catch {
          // A settled invocation (its conversation closed) must not surface as an error.
        }
      }),
    );
  });

  on('turn.complete', async (ctx) => {
    const sessionId = ctx.session.id;
    if (inFlight.has(sessionId)) return;
    const now = ctx.clock.now();
    if (now - (lastRequestAt.get(sessionId) ?? 0) < MIN_GAP_MS) return;
    inFlight.add(sessionId);
    lastRequestAt.set(sessionId, now);
    try {
      const result = await ctx.mcp.call('balance', 'balance', { sessionId, model: ctx.session.model });
      const first = result.content[0];
      const text = first?.type === 'text' ? String(first.text) : '{}';
      await ctx.state.set('balance', toInfo(parse(text)));
    } catch (error) {
      await ctx.state.set('balance', failureInfo(error, ctx.state.get('balance')));
    } finally {
      inFlight.delete(sessionId);
    }
    await ctx.ui.invalidate();
  });

  on('session.measure', async (ctx) => {
    const sessionId = ctx.session.id;
    if (inFlight.has(sessionId)) return;
    const now = ctx.clock.now();
    if (now - (lastRequestAt.get(sessionId) ?? 0) < MIN_GAP_MS) return;
    inFlight.add(sessionId);
    lastRequestAt.set(sessionId, now);
    try {
      const result = await ctx.mcp.call('balance', 'balance', { sessionId, model: ctx.session.model });
      const first = result.content[0];
      const text = first?.type === 'text' ? String(first.text) : '{}';
      await ctx.state.set('balance', toInfo(parse(text)));
    } catch (error) {
      await ctx.state.set('balance', failureInfo(error, ctx.state.get('balance')));
    } finally {
      inFlight.delete(sessionId);
    }
    await ctx.ui.invalidate();
  });

  on('ui.render', { site: 'above-prompt' }, (ctx) => {
    const info = ctx.state.get('balance');
    if (!info) {
      return Box({
        direction: 'row',
        gap: '2',
        align: 'center',
        children: [Text({ size: 'sm', tone: 'secondary', children: 'API \u4f59\u989d\u52a0\u8f7d\u4e2d\u2026' })],
      });
    }
    return Box({
      direction: 'row',
      gap: '2',
      align: 'center',
      children: [
        Text({
          size: 'sm',
          tone: info.ok ? 'secondary' : 'danger',
          children: info.ok
            ? info.providerName + ' \u00b7 ' + (info.amount || '\u4f59\u989d\u89c1\u63a7\u5236\u53f0')
            : info.providerName + ' \u00b7 ' + (info.hint || '\u4f59\u989d\u4e0d\u53ef\u7528'),
        }),
        info.ok
          ? undefined
          : Link({
              href: 'https://platform.minimax.cn/user-center/payment/balance',
              label: '\u63a7\u5236\u53f0',
              size: 'sm',
            }),
        Button({
          key: 'refresh-balance',
          label: '\u5237\u65b0\u4f59\u989d',
          icon: 'refresh',
          variant: 'plain',
          onPress: async () => {
            // A press is the user asking right now, so it skips the de-duplication window.
            const sessionId = ctx.session.id;
            if (inFlight.has(sessionId)) return;
            inFlight.add(sessionId);
            lastRequestAt.set(sessionId, ctx.clock.now());
            try {
              const result = await ctx.mcp.call('balance', 'balance', { sessionId, model: ctx.session.model });
              const first = result.content[0];
              const text = first?.type === 'text' ? String(first.text) : '{}';
              await ctx.state.set('balance', toInfo(parse(text)));
            } catch (error) {
              await ctx.state.set('balance', failureInfo(error, null));
            } finally {
              inFlight.delete(sessionId);
            }
            await ctx.ui.invalidate();
            const latest = ctx.state.get('balance');
            if (latest && !latest.ok && latest.message) {
              await ctx.ui.toast(latest.message, { tone: 'warning' });
            }
          },
        }),
      ],
    });
  });
};
