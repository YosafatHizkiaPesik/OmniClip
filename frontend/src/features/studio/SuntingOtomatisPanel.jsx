import React, { useState } from 'react';
import { Loader2, Wand2 } from 'lucide-react';
import { apiPost } from '../../lib/api';
import { useT } from '../../lib/i18n';

let urutId = 0;
const idBaru = () => `o${Date.now().toString(36)}${(urutId += 1)}`;

/**
 * Menggeser hal-hal berwaktu klip sejauh `detik`, karena teaser yang dipasang
 * di depan mendorong seluruh klip ke belakang. Tanda di detik nol tetap di
 * detik nol: ia berarti "sejak awal", sama seperti aturan `remapPersonKeys`.
 */
export function geserWaktu(daftar, detik) {
  if (!detik) return daftar ?? [];
  return (daftar ?? []).map((x) => {
    const waktu = Number(x?.t) || 0;
    return waktu <= 1e-6 ? x : { ...x, t: Math.round((waktu + detik) * 1000) / 1000 };
  });
}

/**
 * Sunting otomatis sekali klik (backend services/sunting_otomatis.py): teaser,
 * subtitle dengan kata penting, punch-in, dan efek suara dari pustaka, dalam
 * urutan yang benar. Semua hasilnya usulan bertanda otomatis yang bisa dihapus
 * satu per satu; sisipan buatan tangan tidak disentuh, hanya digeser bila
 * teaser mendorong klip ke belakang.
 */
export default function SuntingOtomatisPanel({ clip, videoId, busy = false, onApply }) {
  const t = useT();
  const [sibuk, setSibuk] = useState(false);
  const [teaser, setTeaser] = useState(true);
  const [catatan, setCatatan] = useState('');
  const [galat, setGalat] = useState('');
  if (!clip) return null;

  const jalan = async () => {
    setSibuk(true); setGalat(''); setCatatan('');
    try {
      const r = await apiPost('/clip-sunting-otomatis', {
        video_id: videoId,
        segments: (clip.segments || []).map((s) => ({ start: s.start, end: s.end })),
        teaser,
      }, { timeout: 300000 });
      const geser = Number(r.geser) || 0;
      const tangan = (clip.media_layers ?? []).filter(
        (l) => !(l.asal === 'otomatis' && l.jenis === 'audio'));
      const segs = r.segments ?? clip.segments;
      onApply?.({
        segments: segs,
        subtitles: r.subtitles ?? clip.subtitles,
        duration: r.duration,
        start_seconds: segs[0].start,
        end_seconds: segs[segs.length - 1].end,
        punch_in: r.punch_in ?? [],
        frame_keys: geserWaktu(clip.frame_keys, geser),
        person_keys: geserWaktu(clip.person_keys, geser),
        media_layers: [...geserWaktu(tangan, geser),
                       ...(r.media_layers ?? []).map((l) => ({ ...l, id: idBaru(), mulai_sumber: 0 }))],
        ...(r.hook_text ? { hook_text: r.hook_text } : {}),
      });
      const rk = r.ringkasan ?? {};
      const kosong = (r.peran_kosong ?? []).map((p) => t(`peran.${p}`)).join(', ');
      setCatatan([
        t('sunting_oto.hasil', {
          teaser: rk.teaser ? t('sunting_oto.ya') : t('sunting_oto.tidak'),
          punch: rk.punch_in ?? 0, efek: rk.efek ?? 0, kata: rk.kata_penting ?? 0,
        }),
        kosong ? t('efek_oto.peran_kosong', { daftar: kosong }) : '',
      ].filter(Boolean).join(' '));
    } catch (e) {
      setGalat(e.message || t('sunting_oto.gagal'));
    } finally { setSibuk(false); }
  };

  return (
    <div style={{ border: '1px solid var(--rule-2)', borderRadius: 'var(--r-sm)',
                  padding: '10px 11px', marginBottom: '14px', display: 'flex',
                  flexDirection: 'column', gap: '7px' }}>
      <b style={{ fontSize: '.84rem', display: 'flex', alignItems: 'center', gap: '6px' }}>
        <Wand2 size={14} /> {t('sunting_oto.judul')}
      </b>
      <span style={{ fontSize: '.74rem', color: 'var(--ink-3)', lineHeight: 1.5 }}>
        {t('sunting_oto.ket')}
      </span>
      <label style={{ display: 'flex', gap: '6px', alignItems: 'center', fontSize: '.74rem' }}>
        <input type="checkbox" checked={teaser} onChange={(e) => setTeaser(e.target.checked)} />
        {t('sunting_oto.dengan_teaser')}
      </label>
      <button className="btn-primary" onClick={jalan} disabled={sibuk || busy}
              style={{ fontSize: '.78rem', alignSelf: 'flex-start', display: 'inline-flex',
                       gap: '6px', alignItems: 'center' }}>
        {sibuk ? <Loader2 size={13} className="animate-spin" /> : <Wand2 size={13} />}
        {sibuk ? t('sunting_oto.sedang') : t('sunting_oto.tombol')}
      </button>
      {galat && <span style={{ fontSize: '.74rem', color: 'var(--danger)' }}>{galat}</span>}
      {catatan && <span style={{ fontSize: '.74rem', color: 'var(--ink-2)' }}>{catatan}</span>}
    </div>
  );
}
