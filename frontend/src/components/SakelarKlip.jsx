import React, { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { apiGet, apiPost } from '../lib/api';
import { useT } from '../lib/i18n';

/**
 * Sakelar peningkatan klip (22-24 Desember 2026): waktu subtitle dirapikan ke
 * suara, kata penting diusulkan otomatis, dan tawa di seluruh video ikut
 * memilih klip. Ketiganya menyala secara bawaan dan berlaku untuk analisis
 * berikutnya. Nama dan kuncinya sama dengan `SAKELAR_KLIP` di
 * backend/app/routers/settings.py.
 *
 * Rupanya sengaja sama dengan `SakelarGumam`: sakelar yang bersebelahan dan
 * berbeda rupa membuat orang mengira cara kerjanya juga berbeda.
 */
const DAFTAR = ['selaras_waktu', 'kata_tekan', 'dengar_tawa', 'kosakata'];

export default function SakelarKlip({ helpText }) {
  const t = useT();
  const [nilai, setNilai] = useState(null);
  const [sibuk, setSibuk] = useState('');

  useEffect(() => {
    let batal = false;
    apiGet('/settings')
      .then((r) => {
        if (!batal) setNilai(Object.fromEntries(DAFTAR.map((n) => [n, r?.[n] !== false])));
      })
      .catch(() => { if (!batal) setNilai(Object.fromEntries(DAFTAR.map((n) => [n, true]))); });
    return () => { batal = true; };
  }, []);

  const ubah = async (nama, aktif) => {
    const sebelum = nilai;
    setNilai({ ...nilai, [nama]: aktif });
    setSibuk(nama);
    try {
      await apiPost('/settings/sakelar-klip', { nama, aktif });
    } catch {
      setNilai(sebelum);          // gagal disimpan: jangan berbohong di layar
    } finally {
      setSibuk('');
    }
  };

  return (
    <>
      {DAFTAR.map((nama) => {
        const menyala = nilai?.[nama] === true;
        return (
          <div key={nama} style={{
            border: '1px solid var(--rule-2)', borderRadius: 'var(--r-sm)',
            padding: '11px 13px', background: 'var(--plate-3)', marginTop: '10px',
          }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: '9px', cursor: 'pointer' }}>
              <input type="checkbox" checked={menyala} disabled={nilai === null || sibuk === nama}
                     onChange={(e) => ubah(nama, e.target.checked)}
                     style={{ width: '15px', height: '15px', flex: 'none' }} />
              <b style={{ fontSize: '0.82rem', flex: 1 }}>{t(`sakelar_klip.${nama}`)}</b>
              {sibuk === nama && <Loader2 size={12} className="animate-spin" style={{ color: 'var(--ink-3)' }} />}
              <span style={{
                fontSize: '0.64rem', fontWeight: 800, padding: '2px 8px', borderRadius: '99px',
                flex: 'none',
                background: menyala ? 'var(--reh)' : 'var(--bg-glass)',
                color: menyala ? '#fff' : 'var(--text-muted)',
              }}>
                {nilai === null ? '…' : menyala ? t('umum.nyala') : t('umum.mati')}
              </span>
            </label>
            <p className="bantu" style={{ ...helpText, fontSize: '0.72rem', color: 'var(--text-muted)',
                                          margin: '6px 0 0', lineHeight: 1.55 }}>
              {t(`sakelar_klip.${nama}_ket`)}
            </p>
          </div>
        );
      })}
    </>
  );
}
