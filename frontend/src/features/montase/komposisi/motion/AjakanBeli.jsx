/**
 * Ajakan beli untuk video affiliate ("Cek keranjang kuning"): tombol
 * berdenyut dengan ikon dan panah yang menunjuk ke bawah, tempat tombol
 * keranjang atau tautan biasanya ada di aplikasi.
 */
import React from 'react';
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { z } from 'zod';
import { zColor } from '@remotion/zod-types';

export const skema = z.object({
  teks: z.string().max(40),
  ikon: z.enum(['keranjang', 'tautan', 'tas']),
  warna: zColor(),
});

export const contohProps = { teks: 'Cek keranjang kuning', ikon: 'keranjang', warna: '#FFB800' };
export const durasiBawaan = 90;
export const kategori = 'affiliate';

const IKON = {
  keranjang: 'M3 4h2l2.4 10.2a1 1 0 0 0 1 .8h8.8a1 1 0 0 0 1-.8L20 7H6.2M9 20a1.5 1.5 0 1 0 0-.01M17 20a1.5 1.5 0 1 0 0-.01',
  tautan: 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1',
  tas: 'M5 8h14l-1 12H6L5 8zM9 8V6a3 3 0 0 1 6 0v2',
};

export default function AjakanBeli({ teks, ikon, warna }) {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const masuk = spring({ frame, fps, config: { damping: 11 } });
  const denyut = 1 + 0.05 * Math.sin((frame / fps) * Math.PI * 3);
  const panah = Math.sin((frame / fps) * Math.PI * 4) * 18;
  const keluar = interpolate(frame, [durationInFrames - 8, durationInFrames], [1, 0], {
    extrapolateLeft: 'clamp', extrapolateRight: 'clamp',
  });
  return (
    <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'flex-end', paddingBottom: '22%', opacity: keluar }}>
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', transform: `translateY(${(1 - masuk) * 300}px)` }}>
        <div style={{
          display: 'flex', alignItems: 'center', gap: 22, padding: '26px 44px', borderRadius: 999, background: warna,
          color: '#111', fontFamily: 'sans-serif', fontWeight: 900, fontSize: 58, transform: `scale(${denyut})`,
          boxShadow: '0 18px 60px rgba(0,0,0,0.45)',
        }}
        >
          <svg width="72" height="72" viewBox="0 0 24 24" fill="none" stroke="#111" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
            <path d={IKON[ikon] || IKON.keranjang} />
          </svg>
          {teks}
        </div>
        <svg width="90" height="90" viewBox="0 0 24 24" style={{ marginTop: 18, transform: `translateY(${panah}px)` }}>
          <path d="M12 3v15M5 12l7 7 7-7" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </div>
    </AbsoluteFill>
  );
}
