import React, { useState } from 'react';
import { Loader2, Sparkles, Check } from 'lucide-react';
import { apiPost } from '../../lib/api';
import { formatTime } from '../../utils/timeFormat';
import { useT } from '../../lib/i18n';

/**
 * Teaser di awal klip: kalimat terkuat di dalam klip diputar lebih dulu.
 *
 * Usulannya dari backend (services/teaser.py), beserta alasannya. Memasangnya
 * berarti menaruh satu segmen pendek di depan daftar segmen klip — jalur yang
 * sama dengan menyambung potongan dari menit lain — jadi subtitle dihitung
 * ulang dan teaser bisa dihapus seperti segmen lain. Teks hook ikut diganti
 * hanya bila pengguna memintanya, karena hook yang sudah ditulis tangan tidak
 * boleh tertimpa diam-diam.
 */
export default function TeaserPanel({ clip, videoId, busy = false, onSegments, onHookText }) {
  const t = useT();
  const [sibuk, setSibuk] = useState(false);
  const [usul, setUsul] = useState(null);
  const [catatan, setCatatan] = useState('');
  const [galat, setGalat] = useState('');
  const [gantiHook, setGantiHook] = useState(true);
  if (!clip) return null;

  const cari = async () => {
    setSibuk(true); setGalat(''); setCatatan(''); setUsul(null);
    try {
      const r = await apiPost('/clip-teaser', {
        video_id: videoId,
        segments: (clip.segments || []).map((s) => ({ start: s.start, end: s.end })),
      }, { timeout: 120000 });
      if (r.sudah_ada) setCatatan(t('teaser.sudah_ada'));
      else if (!r.teaser) setCatatan(t('teaser.tidak_ada'));
      else setUsul(r.teaser);
    } catch (e) {
      setGalat(e.message || t('teaser.gagal'));
    } finally { setSibuk(false); }
  };

  const pasang = () => {
    if (!usul) return;
    onSegments?.(usul.segments);
    if (gantiHook && usul.hook_text) onHookText?.(usul.hook_text);
    setCatatan(t('teaser.terpasang'));
    setUsul(null);
  };

  const alasan = (usul?.alasan ?? []).map((k) => t(`teaser.alasan.${k}`)).filter(Boolean);

  return (
    <div style={{ borderTop: '1px solid var(--rule-2)', marginTop: '14px', paddingTop: '12px',
                  display: 'flex', flexDirection: 'column', gap: '8px' }}>
      <b style={{ fontSize: '.84rem', display: 'flex', alignItems: 'center', gap: '6px' }}>
        <Sparkles size={14} /> {t('teaser.judul')}
      </b>
      <span style={{ fontSize: '.74rem', color: 'var(--ink-3)', lineHeight: 1.5 }}>
        {t('teaser.ket')}
      </span>
      <button className="btn-secondary" onClick={cari} disabled={sibuk || busy}
              style={{ fontSize: '.76rem', alignSelf: 'flex-start', display: 'inline-flex',
                       gap: '6px', alignItems: 'center' }}>
        {sibuk ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}
        {t('teaser.cari')}
      </button>
      {galat && <span style={{ fontSize: '.74rem', color: 'var(--danger)' }}>{galat}</span>}
      {catatan && <span style={{ fontSize: '.74rem', color: 'var(--ink-2)' }}>{catatan}</span>}
      {usul && (
        <div style={{ border: '1px solid var(--rule-2)', borderRadius: 'var(--r-sm)',
                      padding: '9px 10px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
          <span style={{ fontSize: '.8rem', fontWeight: 700 }}>“{usul.teks}”</span>
          <span style={{ fontSize: '.7rem', color: 'var(--ink-3)' }}>
            {t('teaser.dari', { waktu: formatTime(usul.t),
                                lama: (usul.end - usul.start).toFixed(1).replace('.', ',') })}
            {alasan.length ? ` · ${alasan.join(', ')}` : ''}
          </span>
          {usul.hook_text && (
            <label style={{ display: 'flex', gap: '6px', alignItems: 'center', fontSize: '.72rem' }}>
              <input type="checkbox" checked={gantiHook} onChange={(e) => setGantiHook(e.target.checked)} />
              {t('teaser.ganti_hook', { hook: usul.hook_text })}
            </label>
          )}
          <button className="btn-primary" onClick={pasang}
                  style={{ fontSize: '.76rem', alignSelf: 'flex-start', display: 'inline-flex',
                           gap: '6px', alignItems: 'center' }}>
            <Check size={13} /> {t('teaser.pasang')}
          </button>
        </div>
      )}
    </div>
  );
}
