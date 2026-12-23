/**
 * Label kecil "Dibuat dengan AI" di pojok kiri atas, sepanjang video.
 * TikTok mewajibkan label untuk konten AI yang menampilkan orang realistis;
 * label di dalam video tetap terbaca walau videonya diunggah ulang di tempat
 * lain yang tidak punya sakelar label.
 */
import React from 'react';
import { AbsoluteFill, interpolate, useCurrentFrame } from 'remotion';
import { z } from 'zod';

export const skema = z.object({
  teks: z.string().max(30),
});

export const contohProps = { teks: 'Dibuat dengan AI' };
export const durasiBawaan = 300;
export const kategori = 'affiliate';

export default function LabelAi({ teks }) {
  const frame = useCurrentFrame();
  const muncul = interpolate(frame, [0, 8], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  return (
    <AbsoluteFill style={{ alignItems: 'flex-start', justifyContent: 'flex-start', padding: '9% 0 0 5%' }}>
      <div style={{
        opacity: 0.85 * muncul, background: 'rgba(0,0,0,0.55)', color: '#fff', fontFamily: 'sans-serif',
        fontWeight: 600, fontSize: 30, padding: '8px 18px', borderRadius: 999, border: '2px solid rgba(255,255,255,0.5)',
      }}
      >
        {teks}
      </div>
    </AbsoluteFill>
  );
}
