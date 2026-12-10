import { defineState } from '@minimax/mcode-plugin-extension';

export interface BalanceInfo {
  ok: boolean;
  providerName: string;
  model: string;
  currency: string;
  amount: string;
  source: string;
  message: string;
  hint: string;
  updatedAt: number;
  loading: boolean;
}

export const state = defineState({
  balance: { default: null as BalanceInfo | null },
});

declare module '@minimax/mcode-plugin-extension' {
  interface ExtensionStateRegistry {
    readonly spec: typeof state.spec;
  }
}
