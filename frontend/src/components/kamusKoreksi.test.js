import { describe, it, expect } from 'vitest';
import { pasanganSiap } from './KamusKoreksi';

describe('pasanganSiap', () => {
  it('membuang baris yang belum lengkap dan merapikan spasi', () => {
    expect(pasanganSiap([
      { salah: ' omni klip ', benar: 'OmniClip ' },
      { salah: 'windah', benar: '' },
      { salah: '', benar: '' },
    ])).toEqual([{ salah: 'omni klip', benar: 'OmniClip' }]);
    expect(pasanganSiap(null)).toEqual([]);
  });
});
