import React, { useEffect, useState } from 'react';
import { Check, Loader2, Plus, Trash2 } from 'lucide-react';
import { apiGet, apiPost } from '../lib/api';
import { useT } from '../lib/i18n';

/** Baris yang layak dikirim: kedua sisinya berisi. Server tetap membersihkan. */
export function pasanganSiap(daftar) {
  return (daftar || [])
    .map((p) => ({ salah: (p.salah || '').trim(), benar: (p.benar || '').trim() }))
    .filter((p) => p.salah && p.benar);
}

/**
 * Kamus koreksi subtitle (backend/app/services/kamus_koreksi.py).
 *
 * Nama yang selalu salah dengar ("omni klip" untuk OmniClip) ditulis sekali di
 * sini, lalu dibetulkan sendiri di setiap klip yang disusun sesudahnya,
 * termasuk dari transkrip yang sudah ada. Kata benarnya juga dikirim ke
 * Whisper sebagai kosakata saat menyalin video baru.
 */
export default function KamusKoreksi({ helpText }) {
  const t = useT();
  const [daftar, setDaftar] = useState(null);
  const [sibuk, setSibuk] = useState(false);
  const [tersimpan, setTersimpan] = useState(false);
  const [galat, setGalat] = useState(null);

  useEffect(() => {
    let batal = false;
    apiGet('/settings')
      .then((r) => { if (!batal) setDaftar(r?.kamus_koreksi || []); })
      .catch(() => { if (!batal) setDaftar([]); });
    return () => { batal = true; };
  }, []);

  const ubah = (i, sisi, nilai) => {
    setTersimpan(false);
    setDaftar(daftar.map((p, j) => (j === i ? { ...p, [sisi]: nilai } : p)));
  };
  const tambah = () => { setTersimpan(false); setDaftar([...(daftar || []), { salah: '', benar: '' }]); };
  const hapus = (i) => { setTersimpan(false); setDaftar(daftar.filter((_, j) => j !== i)); };

  const simpan = async () => {
    setSibuk(true);
    setGalat(null);
    try {
      const r = await apiPost('/settings/kamus-koreksi', { pasangan: pasanganSiap(daftar) });
      setDaftar(r.pasangan || []);
      setTersimpan(true);
    } catch (e) {
      setGalat(e.message);
    } finally {
      setSibuk(false);
    }
  };

  return (
    <div style={{
      border: '1px solid var(--rule-2)', borderRadius: 'var(--r-sm)',
      padding: '11px 13px', background: 'var(--plate-3)', marginTop: '10px',
    }}>
      <b style={{ fontSize: '0.82rem' }}>{t('kamus_koreksi.judul')}</b>
      <p className="bantu" style={{ ...helpText, fontSize: '0.72rem', color: 'var(--text-muted)',
                                    margin: '6px 0 10px', lineHeight: 1.55 }}>
        {t('kamus_koreksi.ket')}
      </p>
      {daftar === null ? (
        <Loader2 size={14} className="animate-spin" style={{ color: 'var(--ink-3)' }} />
      ) : (
        <>
          {daftar.map((p, i) => (
            <div key={i} style={{ display: 'flex', gap: '6px', alignItems: 'center', marginBottom: '6px' }}>
              <input className="field" value={p.salah} maxLength={60}
                     placeholder={t('kamus_koreksi.salah')} aria-label={t('kamus_koreksi.salah')}
                     onChange={(e) => ubah(i, 'salah', e.target.value)} style={{ flex: 1, minWidth: 0 }} />
              <span aria-hidden="true" style={{ color: 'var(--ink-3)' }}>→</span>
              <input className="field" value={p.benar} maxLength={60}
                     placeholder={t('kamus_koreksi.benar')} aria-label={t('kamus_koreksi.benar')}
                     onChange={(e) => ubah(i, 'benar', e.target.value)} style={{ flex: 1, minWidth: 0 }} />
              <button className="ikon-btn is-bahaya" onClick={() => hapus(i)}
                      aria-label={t('umum.hapus')} title={t('umum.hapus')}>
                <Trash2 size={14} />
              </button>
            </div>
          ))}
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center', marginTop: '6px' }}>
            <button className="btn-secondary" onClick={tambah}>
              <Plus size={14} /> {t('kamus_koreksi.tambah')}
            </button>
            <button className="btn-primary" onClick={simpan} disabled={sibuk}>
              {sibuk ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
              {' '}{t('kamus_koreksi.simpan')}
            </button>
            {tersimpan && <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
              {t('kamus_koreksi.tersimpan')}
            </span>}
          </div>
          {galat && <div style={{ color: 'var(--danger, #e5484d)', fontSize: '0.75rem', marginTop: '6px' }}>{galat}</div>}
        </>
      )}
    </div>
  );
}
