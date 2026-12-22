import { describe, it, expect } from 'vitest';
import { animasiCampur, gayaTekan, peta_animasi_campur } from './ClipPreview';

// Urutan yang SAMA dihitung backend di tests/test_kata_tekan.py
// (KembarPratinjau). Bila salah satunya berubah, keduanya harus berubah.
const MULAI = [0.0, 0.25, 1.2, 2.4, 3.65, 4.8, 6.0, 7.15];
const HARAP = ['pop_in', 'geser_kanan', 'pop_in', 'slide_up', 'geser_kiri',
               'pop_in', 'slide_up', 'pop_in'];

describe('animasiCampur (kembar dengan subtitles.animasi_campur)', () => {
  it('urutannya sama dengan backend', () => {
    let sebelum = null;
    const hasil = MULAI.map((m) => { sebelum = animasiCampur(m, sebelum, false); return sebelum; });
    expect(hasil).toEqual(HARAP);
  });
  it('baris berkata penting memantul', () => {
    expect(animasiCampur(3, 'pop_in', true)).toBe('pantul');
  });
  it('peta dihitung per baris, urut waktu mulai', () => {
    const lines = MULAI.map((m) => ({ start: m, end: m + 1, words: [] })).reverse();
    const peta = peta_animasi_campur(lines, {});
    expect(lines.slice().reverse().map((l) => peta.get(l))).toEqual(HARAP);
  });
  it('tanda tekan dimatikan gaya: tidak memantul', () => {
    const l = { start: 1, end: 2, words: [{ w: 'x', tekan: true }] };
    expect(peta_animasi_campur([l], { tekan: false }).get(l)).not.toBe('pantul');
    expect(peta_animasi_campur([l], {}).get(l)).toBe('pantul');
  });
});

describe('gayaTekan (kembar dengan subtitles._tag_tekan)', () => {
  const lain = { highlight: '#FFE500', kotakTeks: '#101010' };
  it('diam: warna dan ukuran sendiri', () => {
    expect(gayaTekan(false, 'warna', '#3DFF7A', 115, lain)).toEqual({ color: '#3DFF7A', fontSize: '115%' });
  });
  it('kotak aktif memakai warna huruf kotak', () => {
    expect(gayaTekan(true, 'kotak', '#3DFF7A', 120, lain).color).toBe('#101010');
  });
});
