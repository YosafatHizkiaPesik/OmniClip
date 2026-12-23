/**
 * Kartu harga untuk video affiliate: harga coret (bila ada) tercoret pelan,
 * harga baru memantul masuk, dan lencana diskon dihitung dari keduanya.
 * Angkanya selalu dari isian pemilik, tidak pernah dari AI.
 */
import React from 'react';
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { z } from 'zod';
import { zColor } from '@remotion/zod-types';

export const skema = z.object({
  harga: z.string().max(24),
  coret: z.string().max(24),
  label: z.string().max(40),
  warna: zColor(),
});

export const contohProps = { harga: 'Rp89.000', coret: 'Rp129.000', label: 'Harga sekarang', warna: '#FF3355' };
export const durasiBawaan = 90;
export const kategori = 'affiliate';

const angka = (teks) => Number(String(teks || '').replace(/\D/g, '')) || 0;

export default function KartuHarga({ harga, coret, label, warna }) {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const masuk = spring({ frame, fps, config: { damping: 13 } });
  const hargaMasuk = spring({ frame: frame - 10, fps, config: { damping: 9, mass: 0.7 } });
  const garis = interpolate(frame, [6, 18], [0, 100], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const keluar = interpolate(frame, [durationInFrames - 8, durationInFrames], [1, 0], {
    extrapolateLeft: 'clamp', extrapolateRight: 'clamp',
  });
  const a = angka(harga);
  const b = angka(coret);
  const diskon = b > a && a > 0 ? Math.round((1 - a / b) * 100) : 0;
  return (
    <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'flex-end', paddingBottom: '30%', opacity: keluar }}>
      <div style={{
        position: 'relative', background: 'rgba(255,255,255,0.97)', borderRadius: 28, padding: '28px 48px 34px',
        boxShadow: '0 20px 70px rgba(0,0,0,0.5)', fontFamily: 'sans-serif', textAlign: 'center',
        transform: `translateY(${(1 - masuk) * 320}px)`,
      }}
      >
        <div style={{ fontSize: 40, fontWeight: 700, color: '#444' }}>{label}</div>
        {coret && (
          <div style={{ position: 'relative', display: 'inline-block', fontSize: 50, fontWeight: 600, color: '#888', marginTop: 6 }}>
            {coret}
            <div style={{ position: 'absolute', left: 0, top: '52%', height: 6, width: `${garis}%`, background: warna, borderRadius: 3 }} />
          </div>
        )}
        <div style={{ fontSize: 112, fontWeight: 900, color: warna, lineHeight: 1.05, transform: `scale(${0.6 + 0.4 * hargaMasuk})` }}>
          {harga}
        </div>
        {diskon > 0 && (
          <div style={{
            position: 'absolute', top: -34, right: -34, width: 120, height: 120, borderRadius: '50%', background: warna,
            color: '#fff', fontWeight: 900, fontSize: 40, display: 'flex', alignItems: 'center', justifyContent: 'center',
            transform: `rotate(12deg) scale(${spring({ frame: frame - 22, fps, config: { damping: 8 } })})`,
          }}
          >
            -{diskon}%
          </div>
        )}
      </div>
    </AbsoluteFill>
  );
}
