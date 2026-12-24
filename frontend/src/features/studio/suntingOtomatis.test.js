import { describe, it, expect } from 'vitest';
import { geserWaktu } from './SuntingOtomatisPanel';

describe('geserWaktu (teaser mendorong klip ke belakang)', () => {
  it('menggeser semua kecuali tanda di detik nol', () => {
    expect(geserWaktu([{ t: 0, mode: 'a' }, { t: 4, mode: 'b' }], 2.5))
      .toEqual([{ t: 0, mode: 'a' }, { t: 6.5, mode: 'b' }]);
  });
  it('tanpa geser tidak mengubah', () => {
    const isi = [{ t: 1 }];
    expect(geserWaktu(isi, 0)).toBe(isi);
  });
  it('daftar kosong aman', () => {
    expect(geserWaktu(undefined, 3)).toEqual([]);
  });
});
