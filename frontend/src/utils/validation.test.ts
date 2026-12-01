import { describe, expect, it } from 'vitest';
import { keepDigits } from './validation';

describe('keepDigits', () => {
  it('converts full-width digits typed with a Chinese IME instead of dropping them', () => {
    // 原本用 /\D/ 過濾時，這組會變成空字串，輸入框看起來像壞掉
    expect(keepDigits('４５６７８', 5)).toBe('45678');
  });

  it('keeps only digits and cuts to the max length', () => {
    expect(keepDigits('12-34 5', 5)).toBe('12345');
    expect(keepDigits('1234567', 5)).toBe('12345');
    expect(keepDigits('１２3４5６', 5)).toBe('12345');
  });

  it('returns an empty string when nothing is a digit', () => {
    expect(keepDigits('abc', 5)).toBe('');
  });
});
