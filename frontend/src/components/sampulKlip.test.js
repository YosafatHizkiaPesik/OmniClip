import { describe, it, expect } from 'vitest';
import { ALASAN_SAMPUL, momenUlang } from './SampulKlip';
import id from '../locales/id';
import en from '../locales/en';

describe('momenUlang (ganti teks tanpa menilai ulang bingkai)', () => {
  it('hanya membawa waktu, letak wajah, alasan, dan skor', () => {
    expect(momenUlang([{ n: 1, t: 7.25, wajah_y: 0.3, alasan: ['wajah'], skor: 0.5,
                         url: '/api/media/x', berkas: 'a.jpg' }]))
      .toEqual([{ t: 7.25, wajah_y: 0.3, alasan: ['wajah'], skor: 0.5 }]);
  });
  it('mengisi yang kosong dengan null', () => {
    expect(momenUlang([{ t: 2 }])).toEqual([{ t: 2, wajah_y: null, alasan: [], skor: null }]);
    expect(momenUlang(undefined)).toEqual([]);
  });
});

describe('label alasan sampul', () => {
  it('setiap alasan dari server punya label di dua bahasa', () => {
    for (const a of ALASAN_SAMPUL) {
      expect(id[`sampul.alasan.${a}`]).toBeTruthy();
      expect(en[`sampul.alasan.${a}`]).toBeTruthy();
    }
  });
});
