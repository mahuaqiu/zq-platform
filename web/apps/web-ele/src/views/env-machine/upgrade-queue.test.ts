import { describe, expect, it } from 'vitest';

import { countWaiting } from './upgrade-queue';

describe('countWaiting', () => {
  it('counts only waiting items', () => {
    expect(
      countWaiting([
        { status: 'waiting' },
        { status: 'completed' },
        { status: 'waiting' },
        { status: 'failed' },
        { status: 'processing' },
      ]),
    ).toBe(2);
  });

  it('returns 0 for an empty queue', () => {
    expect(countWaiting([])).toBe(0);
  });
});
