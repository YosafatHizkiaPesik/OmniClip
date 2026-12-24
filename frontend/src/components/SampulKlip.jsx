import React, { useEffect, useState } from 'react';
import { Check, Download, ImageIcon, Loader2, RefreshCw, Sparkles, Trash2, X } from 'lucide-react';
import { apiPost, downloadToDisk, kategoriKlip } from '../lib/api';
import { formatTime } from '../utils/timeFormat';
import { useT } from '../lib/i18n';

// Alasan dari services/sampul.py. Kuncinya tetap; labelnya lewat t().
export const ALASAN_SAMPUL = ['wajah', 'tawa', 'kaget', 'suara', 'tajam', 'bersih'];

/** Momen usulan yang dikirim balik saat hanya teksnya yang diganti. */
export function momenUlang(usulan) {
  return (usulan || []).map((u) => ({
    t: u.t, wajah_y: u.wajah_y ?? null, alasan: u.alasan || [], skor: u.skor ?? null,
  }));
}

/**
 * Sampul klip dari momen terkuatnya.
 *
 * Tiga usulan, masing-masing dengan alasannya, digambar dari klip JADI. Seperti
 * fitur otomatis lain di OmniClip, tidak ada yang dipakai sampai pengguna
 * memilih: tanpa pilihan, klipnya tetap tanpa sampul. Mengganti teks hanya
 * menggambar ulang tiga bingkai yang sama, tanpa menilai ulang klipnya.
 */
export default function SampulKlip({ clip, onClose, onSelesai }) {
  const t = useT();
  const [data, setData] = useState(null);
  const [teks, setTeks] = useState('');
  const [sibuk, setSibuk] = useState(false);
  const [galat, setGalat] = useState(null);
  const [terpilih, setTerpilih] = useState(clip.sampul || null);

  const minta = async (badan) => {
    setSibuk(true);
    setGalat(null);
    try {
      const r = await apiPost('/clip-sampul', { clip_name: clip.file_name, ...badan },
                              { timeout: 180000 });
      setData(r);
      setTeks(r.teks || '');
    } catch (e) {
      setGalat(e.message);
    } finally {
      setSibuk(false);
    }
  };
  useEffect(() => { minta({}); /* eslint-disable-next-line */ }, [clip.file_name]);

  const gambarUlang = () => minta({ teks, waktu: momenUlang(data?.usulan) });

  const pakai = async (n) => {
    setSibuk(true);
    setGalat(null);
    try {
      const r = await apiPost('/clip-sampul/pilih', { clip_name: clip.file_name, n });
      setTerpilih(r.terpilih);
      if (n) setData(null);
      onSelesai?.();
    } catch (e) {
      setGalat(e.message);
    } finally {
      setSibuk(false);
    }
  };

  const unduh = async () => {
    try {
      await downloadToDisk(kategoriKlip(), terpilih);
    } catch (e) {
      setGalat(e.message);
    }
  };

  return (
    <div onClick={onClose} style={{
      position: 'fixed', inset: 0, zIndex: 80, background: 'rgba(3,7,14,.66)',
      display: 'grid', placeItems: 'center', padding: '18px',
    }}>
      <div onClick={(e) => e.stopPropagation()} style={{
        width: 'min(760px, 100%)', maxHeight: '92vh', overflowY: 'auto',
        background: 'var(--plate)', border: '1px solid var(--rule-2)',
        borderRadius: 'var(--radius-lg)', padding: '18px',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '6px' }}>
          <ImageIcon size={18} style={{ color: 'var(--reh)' }} />
          <b style={{ fontSize: '0.96rem', flex: 1 }}>{t('sampul.judul')}</b>
          <button onClick={onClose} aria-label={t('umum.tutup')}
                  style={{ background: 'none', border: 0, cursor: 'pointer',
                           color: 'var(--text-secondary)', display: 'flex' }}>
            <X size={18} />
          </button>
        </div>
        <p style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', margin: '0 0 14px',
                    lineHeight: 1.5 }}>
          {t('sampul.ket')}
        </p>

        {terpilih && (
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap',
                        marginBottom: '14px', fontSize: '0.8rem' }}>
            <span className="tanda tanda--siap"><Check size={12} /> {t('sampul.dipakai')}</span>
            <button className="btn-secondary" onClick={unduh} disabled={sibuk}>
              <Download size={14} /> {t('sampul.unduh')}
            </button>
            <button className="btn-secondary" onClick={() => pakai(0)} disabled={sibuk}>
              <Trash2 size={14} /> {t('sampul.buang')}
            </button>
            {!data && (
              <button className="btn-secondary" onClick={() => minta({})} disabled={sibuk}>
                <RefreshCw size={14} /> {t('sampul.usul_baru')}
              </button>
            )}
          </div>
        )}

        {data && (
          <div style={{ display: 'flex', gap: '8px', marginBottom: '14px', alignItems: 'center' }}>
            <input className="field" value={teks} maxLength={200}
                   onChange={(e) => setTeks(e.target.value)}
                   placeholder={t('sampul.teks_kosong')} aria-label={t('sampul.teks')}
                   style={{ flex: 1 }} />
            <button className="btn-secondary" onClick={gambarUlang}
                    disabled={sibuk || teks === data.teks}>
              <RefreshCw size={14} /> {t('sampul.ganti_teks')}
            </button>
          </div>
        )}

        {sibuk && (
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.8rem',
                        color: 'var(--text-secondary)', marginBottom: '12px' }}>
            <Loader2 size={15} className="animate-spin" /> {t('sampul.mencari')}
          </div>
        )}
        {galat && (
          <div style={{ color: 'var(--danger, #e5484d)', fontSize: '0.8rem', marginBottom: '12px' }}>
            {galat}
          </div>
        )}

        {data?.usulan?.length > 0 && (
          <div style={{ display: 'grid', gap: '12px',
                        gridTemplateColumns: 'repeat(auto-fill, minmax(190px, 1fr))' }}>
            {data.usulan.map((u) => (
              <figure key={u.n} style={{ margin: 0, display: 'flex', flexDirection: 'column', gap: '6px' }}>
                <img src={u.url} alt={t('sampul.usulan_n', { n: u.n })}
                     style={{ width: '100%', aspectRatio: '9 / 16', objectFit: 'cover',
                              borderRadius: '10px', border: '1px solid var(--rule-2)',
                              background: '#000', opacity: sibuk ? 0.5 : 1 }} />
                <figcaption style={{ fontSize: '0.72rem', color: 'var(--text-secondary)',
                                     display: 'flex', flexWrap: 'wrap', gap: '4px', alignItems: 'center' }}>
                  <span className="tanda" title={t('sampul.otomatis_ket')}>
                    <Sparkles size={10} /> {t('sampul.otomatis')}
                  </span>
                  <span>{formatTime(u.t)}</span>
                  {(u.alasan || []).filter((a) => ALASAN_SAMPUL.includes(a)).map((a) => (
                    <span key={a} className="chip">{t(`sampul.alasan.${a}`)}</span>
                  ))}
                </figcaption>
                <button className="btn-primary" onClick={() => pakai(u.n)} disabled={sibuk}>
                  <Check size={14} /> {t('sampul.pakai')}
                </button>
              </figure>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
