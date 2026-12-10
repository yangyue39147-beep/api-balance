import { expect, find, mount, press, test } from '@minimax/mcode-plugin-extension/testing';

import { register } from './register';

const PAYLOAD = JSON.stringify({
  ok: true,
  provider_name: 'DeepSeek',
  model: 'deepseek-flash',
  currency: 'CNY',
  total: 26.92,
  source: 'deepseek',
});

test('shows the provider and its balance in the band', async () => {
  const calls: string[] = [];
  const site = await mount({
    register,
    site: 'above-prompt',
    mcp: async (server, tool) => {
      calls.push(`${server}/${tool}`);
      return { content: [{ type: 'text', text: PAYLOAD }] };
    },
  });

  expect(find(site, { text: 'DeepSeek \u00b7 \u00a526.92' })).toBeDefined();
  expect(calls).toEqual(['balance/balance']);
});

test('polls again on its own', async () => {
  const calls: string[] = [];
  const site = await mount({
    register,
    site: 'above-prompt',
    mcp: async (server, tool) => {
      calls.push(`${server}/${tool}`);
      return { content: [{ type: 'text', text: PAYLOAD }] };
    },
  });

  expect(calls.length).toBe(1);
  await site.advance(10_000);
  expect(calls.length).toBe(2);
  await site.advance(10_000);
  expect(calls.length).toBe(3);
});

test('a failed poll keeps the last good figure', async () => {
  let fail = false;
  const site = await mount({
    register,
    site: 'above-prompt',
    mcp: async () => {
      if (fail) throw new Error('network down');
      return { content: [{ type: 'text', text: PAYLOAD }] };
    },
  });

  expect(find(site, { text: 'DeepSeek \u00b7 \u00a526.92' })).toBeDefined();
  fail = true;
  await site.advance(10_000);
  expect(find(site, { text: 'DeepSeek \u00b7 \u00a526.92' })).toBeDefined();
});

test('the refresh button asks the server right away', async () => {
  const calls: string[] = [];
  const site = await mount({
    register,
    site: 'above-prompt',
    mcp: async (server, tool) => {
      calls.push(`${server}/${tool}`);
      return { content: [{ type: 'text', text: PAYLOAD }] };
    },
  });

  await press(site, { label: '\u5237\u65b0\u4f59\u989d' });

  expect(calls.length).toBe(2);
});

test('shows the money balance of a MiniMax API key', async () => {
  const site = await mount({
    register,
    site: 'above-prompt',
    mcp: async () => ({
      content: [
        {
          type: 'text',
          text: JSON.stringify({
            ok: true,
            provider_name: 'MiniMax',
            currency: 'CNY',
            total: 18.8,
            source: 'minimax_balance',
          }),
        },
      ],
    }),
  });

  expect(find(site, { text: 'MiniMax \u00b7 \u00a518.80' })).toBeDefined();
});

test('never draws credits as a balance', async () => {
  const site = await mount({
    register,
    site: 'above-prompt',
    mcp: async () => ({
      content: [
        {
          type: 'text',
          text: JSON.stringify({
            ok: true,
            provider_name: 'MiniMax',
            currency: 'credits',
            total: 1134.4,
            source: 'minimax_credits',
          }),
        },
      ],
    }),
  });

  expect(find(site, { text: 'MiniMax \u00b7 \u4f59\u989d\u89c1\u63a7\u5236\u53f0' })).toBeDefined();
});

test('reports a provider whose balance was never read', async () => {
  const site = await mount({
    register,
    site: 'above-prompt',
    mcp: async () => ({
      content: [
        {
          type: 'text',
          text: JSON.stringify({ ok: false, provider_name: 'MiniMax', hint: '\u9700\u67e5\u770b' }),
        },
      ],
    }),
  });

  expect(find(site, { text: 'MiniMax \u00b7 \u9700\u67e5\u770b' })).toBeDefined();
});
