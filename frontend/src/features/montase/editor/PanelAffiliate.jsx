/**
 * Tab "Affiliate" di panel Bahan: dari data produk menjadi draf video promosi.
 *
 * Pemilik menempel nama, harga, dan fitur produk, memilih foto/video produk
 * (termasuk klip persona dari Flow) di Bahan saya, lalu menekan Susun. Naskah
 * ditulis koneksi AI yang ada, atau lewat salin-tempel ke Claude.ai, atau
 * templat lokal; narasinya dibacakan suara gratis. Hasilnya OPERASI usulan
 * yang sama dengan asisten penyunting (garis putus, terima/tolak), ditambah
 * judul, caption, dan tagar siap salin untuk diunggah sendiri.
 */
import React, { useEffect, useMemo, useState } from 'react';
import {
  ClipboardCopy, ClipboardPaste, Clapperboard, Loader2, ShoppingBag, Sparkles, Wand2,
} from 'lucide-react';
import { useT } from '../../../lib/i18n';
import { formatTime } from '../../../utils/timeFormat';
import { useJobRunner } from '../../../hooks/useJob';
import JobProgress from '../../../components/JobProgress';
import {
  bacaProdukAffiliate, catatUjiAb, daftarGayaToko, daftarSuara, daftarUjiAb, hapusGayaToko, hapusUjiAb,
  infoVideoAi, simpanGayaToko, permintaanAffiliate, promptVideoAi, simpanTokenHf,
} from '../api.js';
import { DaftarUsulan } from './PanelAsisten.jsx';

const KOSONG = {
  nama: '', harga: '', harga_coret: '', fitur: '', untuk_siapa: '', platform: 'tiktok', ajakan: '',
};

function angka(teks) {
  const n = Number(String(teks || '').replace(/[^\d]/g, ''));
  return n > 0 ? n : null;
}

/** Isian form -> badan permintaan; fitur satu per baris. */
export function isiProduk(f) {
  return {
    nama: f.nama.trim(),
    harga: angka(f.harga),
    harga_coret: angka(f.harga_coret),
    fitur: f.fitur.split('\n').map((x) => x.trim()).filter(Boolean).slice(0, 6),
    untuk_siapa: f.untuk_siapa.trim(),
    platform: f.platform,
    ajakan: f.ajakan.trim(),
  };
}

function KartuTerbit({ terbit }) {
  const t = useT();
  const [tersalin, setTersalin] = useState(false);
  if (!terbit) return null;
  const teks = `${terbit.caption}\n\n${(terbit.tagar || []).join(' ')}`;
  const salin = async () => {
    await navigator.clipboard?.writeText(`${terbit.judul}\n\n${teks}`).catch(() => {});
    setTersalin(true);
  };
  return (
    <section className="montase-bagian montase-affiliate-terbit">
      <h3><span>{t('montase.affiliate.terbit')}</span></h3>
      <p><b>{terbit.judul}</b></p>
      <p className="montase-petunjuk" style={{ whiteSpace: 'pre-wrap' }}>{teks}</p>
      <button type="button" className="btn-secondary" onClick={salin}>
        <ClipboardCopy size={13} />{t(tersalin ? 'montase.affiliate.tersalin' : 'montase.affiliate.salin_terbit')}
      </button>
      <p className="montase-petunjuk">{t('montase.affiliate.label_ai_ingat')}</p>
    </section>
  );
}

/**
 * Klip video AI gratis dari satu foto produk (Space ZeroGPU Hugging Face).
 * Kuota GPU harian kecil (2 menit tanpa akun, 5 menit dengan token akun
 * gratis), jadi satu tombol = satu klip, dan hasilnya masuk Bahan saya untuk
 * dipilih di video affiliate seperti foto lain.
 */
export function KlipAi({ bahan, namaProduk, onSelesai }) {
  const t = useT();
  const foto = useMemo(() => bahan.filter((b) => b.jenis === 'gambar'), [bahan]);
  const [info, setInfo] = useState(null);
  const [fotoId, setFotoId] = useState('');
  const [gerak, setGerak] = useState('putar');
  const [detik, setDetik] = useState(4);
  const [prompt, setPrompt] = useState('');
  const [token, setToken] = useState('');
  const [galat, setGalat] = useState(null);
  const kerja = useJobRunner();
  useEffect(() => { infoVideoAi().then(setInfo).catch(() => {}); }, []);
  useEffect(() => {
    promptVideoAi({ bahan: '-', nama_produk: namaProduk || '', gerak }).then(setPrompt).catch(() => {});
  }, [namaProduk, gerak]);
  useEffect(() => { if (kerja.result) onSelesai?.(kerja.result.bahan); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [kerja.result]);
  const pilihFoto = fotoId || foto[0]?.id || '';
  const buat = () => {
    setGalat(null);
    kerja.run('/montase/video-ai', { bahan: pilihFoto, prompt, nama_produk: namaProduk || '', gerak, detik: Number(detik) || 4 })
      .catch((e) => setGalat(e.message));
  };
  const simpan = async () => {
    setGalat(null);
    try {
      setInfo({ ...info, ...(await simpanTokenHf(token)) });
      setToken('');
    } catch (e) {
      setGalat(e.message);
    }
  };
  return (
    <section className="montase-bagian">
      <h3><span><Clapperboard size={13} /> {t('montase.videoai.judul')}</span></h3>
      <p className="montase-petunjuk">{t(info?.ada_token ? 'montase.videoai.ket_token' : 'montase.videoai.ket')}</p>
      {galat && <p className="montase-galat" role="alert">{galat}</p>}
      {foto.length === 0 ? <p className="montase-petunjuk">{t('montase.videoai.tanpa_foto')}</p> : (
        <>
          <div className="montase-baris-tombol">
            <label className="montase-kolom">
              <span>{t('montase.videoai.foto')}</span>
              <select value={pilihFoto} onChange={(e) => setFotoId(e.target.value)}>
                {foto.map((b) => <option key={b.id} value={b.id}>{b.nama}</option>)}
              </select>
            </label>
            <label className="montase-kolom">
              <span>{t('montase.videoai.gerak')}</span>
              <select value={gerak} onChange={(e) => setGerak(e.target.value)}>
                {(info?.gerak || ['putar']).map((g) => <option key={g} value={g}>{t(`montase.videoai.gerak_${g}`)}</option>)}
              </select>
            </label>
            <label className="montase-kolom">
              <span>{t('montase.videoai.detik')}</span>
              <input type="number" min={1} max={5} value={detik} className="montase-angka-kecil"
                     onChange={(e) => setDetik(e.target.value)} />
            </label>
          </div>
          <label className="montase-kolom">
            <span>{t('montase.videoai.prompt')}</span>
            <textarea rows={3} maxLength={400} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          </label>
          <button type="button" className="btn-secondary" onClick={buat} disabled={kerja.active || !pilihFoto}>
            {kerja.active ? <Loader2 size={13} className="animate-spin" /> : <Clapperboard size={13} />}
            {t('montase.videoai.buat')}
          </button>
          {(kerja.job || kerja.error) && <JobProgress job={kerja.job} error={kerja.error} onCancel={kerja.cancel} compact />}
        </>
      )}
      {info && !info.ada_token && (
        <div className="montase-baris-tombol">
          <label className="montase-kolom">
            <span>{t('montase.videoai.token')}</span>
            <input type="password" value={token} placeholder="hf_..." onChange={(e) => setToken(e.target.value)} />
          </label>
          <button type="button" className="btn-secondary" onClick={simpan} disabled={token.length < 10}>
            {t('montase.videoai.simpan_token')}
          </button>
        </div>
      )}
    </section>
  );
}

/**
 * Isi otomatis: teks halaman produk yang disalin dari toko online -> isian form.
 * Hasilnya hanya mengisi form (masih bisa diubah), tidak langsung menyusun video.
 */
function IsiOtomatis({ onIsi }) {
  const t = useT();
  const [teks, setTeks] = useState('');
  const [sibuk, setSibuk] = useState(false);
  const [pesan, setPesan] = useState(null);
  const baca = async () => {
    setSibuk(true);
    setPesan(null);
    try {
      const r = await bacaProdukAffiliate(teks);
      onIsi(r.produk);
      setPesan([t(r.sumber === 'ai' ? 'montase.affiliate.isi_ai' : 'montase.affiliate.isi_lokal'), ...(r.catatan || [])].join(' '));
    } catch (e) {
      setPesan(e.message);
    } finally {
      setSibuk(false);
    }
  };
  return (
    <details className="montase-affiliate-isi">
      <summary>{t('montase.affiliate.isi_judul')}</summary>
      <textarea rows={4} maxLength={12000} value={teks} placeholder={t('montase.affiliate.isi_contoh')}
                aria-label={t('montase.affiliate.isi_judul')} onChange={(e) => setTeks(e.target.value)} />
      <button type="button" className="btn-secondary" onClick={baca} disabled={sibuk || teks.trim().length < 10}>
        {sibuk ? <Loader2 size={13} className="animate-spin" /> : <Wand2 size={13} />}
        {t('montase.affiliate.isi_tombol')}
      </button>
      {pesan && <p className="montase-petunjuk">{pesan}</p>}
    </details>
  );
}

const WARNA_GAYA = ['warna_harga', 'warna_ajakan', 'warna_sorot', 'warna_teks'];

/**
 * Gaya visual per toko: warna kartu harga, tombol ajakan, sorot hook, dan teks
 * disimpan dengan nama toko lalu dipilih lagi, supaya video satu toko seragam.
 */
function GayaToko({ gaya, onGaya, onPilih, foto }) {
  const t = useT();
  const [daftar, setDaftar] = useState([]);
  const [nama, setNama] = useState('');
  const [pesan, setPesan] = useState(null);
  useEffect(() => {
    daftarGayaToko().then((r) => {
      setDaftar(r.gaya || []);
      if (!gaya) onGaya(r.bawaan);
    }).catch(() => {});
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const pilih = (n) => {
    const g = daftar.find((x) => x.nama === n);
    if (!g) return;
    setNama(g.nama);
    onGaya({ ...Object.fromEntries(WARNA_GAYA.map((k) => [k, g[k]])), logo: g.logo || '' });
    onPilih?.(g);
  };
  const simpan = async () => {
    setPesan(null);
    try {
      setDaftar(await simpanGayaToko({ nama: nama.trim(), ...gaya }));
      setPesan(t('montase.affiliate.gaya_tersimpan'));
    } catch (e) {
      setPesan(e.message);
    }
  };
  const hapus = async () => {
    setDaftar(await hapusGayaToko(nama.trim()).catch(() => daftar));
    setNama('');
  };
  if (!gaya) return null;
  return (
    <details className="montase-affiliate-gaya">
      <summary>{t('montase.affiliate.gaya_toko')}</summary>
      {daftar.length > 0 && (
        <label className="montase-kolom">
          <span>{t('montase.affiliate.gaya_pilih')}</span>
          <select value={daftar.some((x) => x.nama === nama) ? nama : ''} onChange={(e) => pilih(e.target.value)}>
            <option value="">{t('montase.affiliate.gaya_bawaan')}</option>
            {daftar.map((g) => <option key={g.nama} value={g.nama}>{g.nama}</option>)}
          </select>
        </label>
      )}
      <div className="montase-baris-tombol">
        {WARNA_GAYA.map((k) => (
          <label key={k} className="montase-kolom">
            <span>{t(`montase.affiliate.${k}`)}</span>
            <input type="color" value={gaya[k]} onChange={(e) => onGaya({ ...gaya, [k]: e.target.value.toUpperCase() })} />
          </label>
        ))}
      </div>
      <label className="montase-kolom">
        <span>{t('montase.affiliate.logo')}</span>
        <select value={gaya.logo || ''} onChange={(e) => onGaya({ ...gaya, logo: e.target.value })}>
          <option value="">{t('montase.affiliate.logo_tanpa')}</option>
          {foto.map((b) => <option key={b.id} value={b.id}>{b.nama}</option>)}
        </select>
      </label>
      <div className="montase-baris-tombol">
        <label className="montase-kolom">
          <span>{t('montase.affiliate.gaya_nama')}</span>
          <input value={nama} maxLength={40} onChange={(e) => setNama(e.target.value)} />
        </label>
        <button type="button" className="btn-secondary" onClick={simpan} disabled={!nama.trim()}>
          {t('montase.affiliate.gaya_simpan')}
        </button>
        {daftar.some((x) => x.nama === nama) && (
          <button type="button" className="btn-secondary" onClick={hapus}>{t('montase.affiliate.gaya_hapus')}</button>
        )}
      </div>
      {pesan && <p className="montase-petunjuk">{pesan}</p>}
    </details>
  );
}

/**
 * Catatan uji A/B: satu baris per video varian. Tanggal unggah dan tayangan
 * diketik sendiri dari aplikasinya; OmniClip tidak membaca akun TikTok/Shopee.
 */
function CatatanUji() {
  const t = useT();
  const [data, setData] = useState({ uji: [], ringkasan: [] });
  useEffect(() => { daftarUjiAb().then(setData).catch(() => {}); }, []);
  const ubah = (proyekId, kolom, nilai) => catatUjiAb({ proyek_id: proyekId, [kolom]: nilai }).then(setData).catch(() => {});
  if (!data.uji.length) return null;
  return (
    <details className="montase-affiliate-uji">
      <summary>{t('montase.affiliate.uji_judul', { n: data.uji.length })}</summary>
      {data.ringkasan.filter((r) => r.juara).map((r) => (
        <p key={r.produk} className="montase-petunjuk">
          {t('montase.affiliate.uji_juara', { produk: r.produk, varian: r.juara.varian, n: r.juara.tayangan.toLocaleString() })}
        </p>
      ))}
      <ul className="montase-asisten-klip">
        {data.uji.map((u) => (
          <li key={u.proyek_id}>
            <span title={u.hook}><b>{u.produk} {u.varian}</b> {u.hook}</span>
            <div className="montase-baris-tombol">
              <input type="date" defaultValue={u.tanggal_unggah || ''} aria-label={t('montase.affiliate.uji_tanggal')}
                     onBlur={(e) => ubah(u.proyek_id, 'tanggal_unggah', e.target.value)} />
              <input type="number" min={0} defaultValue={u.tayangan ?? ''} className="montase-angka-kecil"
                     placeholder={t('montase.affiliate.uji_tayangan')} aria-label={t('montase.affiliate.uji_tayangan')}
                     onBlur={(e) => e.target.value !== '' && ubah(u.proyek_id, 'tayangan', Number(e.target.value))} />
              <button type="button" className="btn-secondary"
                      onClick={() => hapusUjiAb(u.proyek_id).then(setData).catch(() => {})}>
                {t('montase.affiliate.gaya_hapus')}
              </button>
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}

export default function PanelAffiliate({
  proyekId, bahan, fps, usulan, onUsulan, onTerima, onTolak, onSimpanDulu, onMuatUlang,
}) {
  const t = useT();
  const [form, setForm] = useState(KOSONG);
  const [gaya, setGaya] = useState('fitur');
  const [pilih, setPilih] = useState(null);
  const [narasi, setNarasi] = useState(true);
  const [labelAi, setLabelAi] = useState(true);
  const [musik, setMusik] = useState('');
  const [gayaVisual, setGayaVisual] = useState(null);
  const [subtitle, setSubtitle] = useState(true);
  const [suara, setSuara] = useState('');
  const [daftar, setDaftar] = useState([]);
  const [modeTempel, setModeTempel] = useState(false);
  const [tempel, setTempel] = useState('');
  const [tersalin, setTersalin] = useState(false);
  const [terbit, setTerbit] = useState(null);
  const [hasil, setHasil] = useState(null);
  const [catatanKe, setCatatanKe] = useState(0);
  const [galat, setGalat] = useState(null);
  const kerja = useJobRunner();

  const visual = useMemo(() => bahan.filter((b) => b.jenis === 'video' || b.jenis === 'gambar'), [bahan]);
  // Musik latar: berkas suara di Bahan saya, kecuali narasi dan rekaman buatan Montase.
  const daftarMusik = useMemo(() => bahan.filter((b) => b.jenis === 'audio' && b.asal !== 'tts' && b.asal !== 'rekam'),
    [bahan]);
  const dipilih = pilih ?? new Set(visual.map((b) => b.id));
  const urutPilih = visual.filter((b) => dipilih.has(b.id)).map((b) => b.id);
  const produk = isiProduk(form);
  const siap = produk.nama.length >= 2 && produk.fitur.length > 0 && urutPilih.length > 0;
  useEffect(() => { daftarSuara().then(setDaftar).catch(() => {}); }, []);

  useEffect(() => {
    const h = kerja.result;
    if (!h) return;
    setTerbit(h.terbit || null);
    setHasil(h);
    if (!h.operasi?.length) {
      setGalat(t('montase.asisten.tanpa_usulan'));
      return;
    }
    onUsulan({ ...h, pilih: new Set(h.operasi.map((o) => o.id)) });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kerja.result]);

  const ubah = (kunci) => (e) => setForm((f) => ({ ...f, [kunci]: e.target.value }));
  // Isian yang sudah diketik pemilik tidak ditimpa, kecuali yang masih kosong.
  const isiDari = (p) => setForm((f) => ({
    ...f,
    nama: f.nama || p.nama || '',
    harga: f.harga || (p.harga ? String(p.harga) : ''),
    harga_coret: f.harga_coret || (p.harga_coret ? String(p.harga_coret) : ''),
    fitur: f.fitur.trim() ? f.fitur : (p.fitur || []).join('\n'),
    untuk_siapa: f.untuk_siapa || p.untuk_siapa || '',
  }));
  const centang = (id, nyala) => {
    const baru = new Set(dipilih);
    if (nyala) baru.add(id); else baru.delete(id);
    setPilih(baru);
  };
  const salinPermintaan = async () => {
    setGalat(null);
    try {
      const r = await permintaanAffiliate({ produk, bahan: urutPilih, gaya });
      await navigator.clipboard?.writeText(r.teks).catch(() => {});
      setTersalin(true);
    } catch (e) {
      setGalat(e.message);
    }
  };
  const susun = async (lanjutan = {}) => {
    setGalat(null);
    setTerbit(null);
    await onSimpanDulu();
    kerja.run(`/montase/proyek/${proyekId}/affiliate`, {
      produk, bahan: urutPilih, gaya, narasi, suara, label_ai: labelAi, musik, subtitle: narasi && subtitle,
      gaya_visual: gayaVisual,
      naskah_tempel: modeTempel && !lanjutan.naskah ? tempel : '',
      ...lanjutan,
    }).catch((e) => setGalat(e.message));
  };
  // Ganti hook: naskah yang sama dikirim balik (tidak ditulis ulang AI), hanya
  // hook-nya yang ditukar. Usulan lama ditolak dulu supaya tidak menumpuk.
  const gantiHook = (ke) => {
    if (!hasil?.naskah) return;
    onTolak();
    susun({ naskah: hasil.naskah, sumber: hasil.sumber === 'ai' ? 'ai' : 'lokal', hook_ke: ke });
  };

  if (usulan) {
    return (
      <div className="montase-asisten">
        <DaftarUsulan usulan={usulan} fps={fps} onPilih={(p) => onUsulan({ ...usulan, pilih: p })}
                      onTerima={onTerima} onTolak={onTolak} />
        {hasil?.hook_varian?.length > 1 && (
          <section className="montase-bagian">
            <h3><span>{t('montase.affiliate.varian_judul')}</span></h3>
            <p className="montase-petunjuk">{t('montase.affiliate.varian_ket')}</p>
            <ul className="montase-asisten-klip">
              {hasil.hook_varian.map((v, i) => (
                <li key={v.teks_layar}>
                  <span><b>{String.fromCharCode(65 + i)}.</b> {v.teks_layar}</span>
                  {i === (hasil.hook_ke || 0)
                    ? <small>{t('montase.affiliate.varian_dipakai')}</small>
                    : (
                      <button type="button" className="btn-secondary" disabled={kerja.active} onClick={() => gantiHook(i)}>
                        {t('montase.affiliate.varian_pakai')}
                      </button>
                    )}
                </li>
              ))}
            </ul>
          </section>
        )}
        <KartuTerbit terbit={terbit} />
        {hasil?.naskah && (
          <section className="montase-bagian">
            <button type="button" className="btn-secondary" onClick={() => catatUjiAb({
              proyek_id: String(proyekId), produk: produk.nama.slice(0, 80), varian: String.fromCharCode(65 + (hasil.hook_ke || 0)),
              hook: (hasil.naskah.segmen?.[0]?.teks_layar || '').slice(0, 80), platform: produk.platform,
            }).then(() => setCatatanKe((n) => n + 1)).catch((e) => setGalat(e.message))}>
              {t('montase.affiliate.uji_catat')}
            </button>
            <p className="montase-petunjuk">{t('montase.affiliate.uji_catat_ket')}</p>
          </section>
        )}
      </div>
    );
  }
  return (
    <div className="montase-asisten montase-affiliate">
      {galat && <p className="montase-galat" role="alert">{galat}</p>}
      <section className="montase-bagian">
        <h3><span><ShoppingBag size={13} /> {t('montase.affiliate.judul')}</span></h3>
        <p className="montase-petunjuk">{t('montase.affiliate.ket')}</p>
        <IsiOtomatis onIsi={isiDari} />
        <GayaToko gaya={gayaVisual} onGaya={setGayaVisual} foto={visual.filter((b) => b.jenis === 'gambar')}
                  onPilih={(g) => setForm((f) => ({
                    ...f, ajakan: f.ajakan || g.ajakan || '', platform: g.platform || f.platform,
                  }))} />
        <label className="montase-kolom">
          <span>{t('montase.affiliate.nama')}</span>
          <input value={form.nama} maxLength={80} onChange={ubah('nama')} placeholder={t('montase.affiliate.nama_contoh')} />
        </label>
        <div className="montase-baris-tombol">
          <label className="montase-kolom">
            <span>{t('montase.affiliate.harga')}</span>
            <input inputMode="numeric" value={form.harga} onChange={ubah('harga')} placeholder="89000" />
          </label>
          <label className="montase-kolom">
            <span>{t('montase.affiliate.harga_coret')}</span>
            <input inputMode="numeric" value={form.harga_coret} onChange={ubah('harga_coret')} placeholder="129000" />
          </label>
        </div>
        <label className="montase-kolom">
          <span>{t('montase.affiliate.fitur')}</span>
          <textarea rows={4} maxLength={800} value={form.fitur} onChange={ubah('fitur')}
                    placeholder={t('montase.affiliate.fitur_contoh')} />
        </label>
        <label className="montase-kolom">
          <span>{t('montase.affiliate.untuk_siapa')}</span>
          <input value={form.untuk_siapa} maxLength={100} onChange={ubah('untuk_siapa')}
                 placeholder={t('montase.affiliate.untuk_siapa_contoh')} />
        </label>
        <div className="montase-baris-tombol">
          <label className="montase-kolom">
            <span>{t('montase.affiliate.platform')}</span>
            <select value={form.platform} onChange={ubah('platform')}>
              <option value="tiktok">TikTok Shop</option>
              <option value="shopee">Shopee</option>
              <option value="lainnya">{t('montase.affiliate.platform_lain')}</option>
            </select>
          </label>
          <label className="montase-kolom">
            <span>{t('montase.affiliate.gaya')}</span>
            <select value={gaya} onChange={(e) => setGaya(e.target.value)}>
              <option value="fitur">{t('montase.affiliate.gaya_fitur')}</option>
              <option value="alasan">{t('montase.affiliate.gaya_alasan')}</option>
              <option value="masalah">{t('montase.affiliate.gaya_masalah')}</option>
            </select>
          </label>
        </div>
        <label className="montase-kolom">
          <span>{t('montase.affiliate.ajakan')}</span>
          <input value={form.ajakan} maxLength={60} onChange={ubah('ajakan')}
                 placeholder={t(`montase.affiliate.ajakan_${form.platform}`)} />
        </label>
      </section>
      <KlipAi bahan={bahan} namaProduk={form.nama} onSelesai={() => onMuatUlang?.()} />
      <section className="montase-bagian">
        <p className="montase-petunjuk">{t('montase.affiliate.pilih_bahan')}</p>
        {visual.length === 0 && <p className="montase-petunjuk">{t('montase.affiliate.tanpa_bahan')}</p>}
        <ul className="montase-asisten-klip">
          {visual.map((b) => (
            <li key={b.id}>
              <label className="montase-centang">
                <input type="checkbox" checked={dipilih.has(b.id)} onChange={(e) => centang(b.id, e.target.checked)} />
                <span title={b.nama}>{b.nama}</span>
                <small>{b.jenis === 'gambar' ? t('montase.affiliate.foto') : formatTime(b.durasi || 0)}</small>
              </label>
            </li>
          ))}
        </ul>
        <label className="montase-centang">
          <input type="checkbox" checked={narasi} onChange={(e) => setNarasi(e.target.checked)} />
          {t('montase.affiliate.narasi')}
        </label>
        {narasi && daftar.length > 0 && (
          <label className="montase-kolom">
            <span>{t('montase.asisten.suara')}</span>
            <select value={suara} onChange={(e) => setSuara(e.target.value)}>
              <option value="">{t('montase.asisten.suara_bawaan')}</option>
              {daftar.map((s) => <option key={s.id} value={s.id} disabled={!s.siap}>{s.label}</option>)}
            </select>
          </label>
        )}
        {narasi && (
          <label className="montase-centang">
            <input type="checkbox" checked={subtitle} onChange={(e) => setSubtitle(e.target.checked)} />
            {t('montase.affiliate.subtitle')}
          </label>
        )}
        <label className="montase-kolom">
          <span>{t('montase.affiliate.musik')}</span>
          <select value={musik} onChange={(e) => setMusik(e.target.value)}>
            <option value="">{t('montase.affiliate.musik_tanpa')}</option>
            {daftarMusik.map((b) => <option key={b.id} value={b.id}>{b.nama}</option>)}
          </select>
        </label>
        {musik && <p className="montase-petunjuk">{t('montase.affiliate.musik_ket')}</p>}
        <label className="montase-centang">
          <input type="checkbox" checked={labelAi} onChange={(e) => setLabelAi(e.target.checked)} />
          {t('montase.affiliate.label_ai')}
        </label>
      </section>
      <section className="montase-bagian">
        <label className="montase-centang">
          <input type="checkbox" checked={modeTempel} onChange={(e) => setModeTempel(e.target.checked)} />
          {t('montase.affiliate.mode_claude')}
        </label>
        {modeTempel && (
          <>
            <p className="montase-petunjuk">{t('montase.affiliate.mode_claude_ket')}</p>
            <button type="button" className="btn-secondary" onClick={salinPermintaan} disabled={!siap}>
              <ClipboardCopy size={13} />{t(tersalin ? 'montase.affiliate.tersalin' : 'montase.affiliate.salin_permintaan')}
            </button>
            <label className="montase-kolom">
              <span><ClipboardPaste size={12} /> {t('montase.affiliate.tempel')}</span>
              <textarea rows={4} value={tempel} onChange={(e) => setTempel(e.target.value)} />
            </label>
          </>
        )}
        <button type="button" className="btn-primary" onClick={() => susun()}
                disabled={kerja.active || !siap || (modeTempel && tempel.trim().length < 10)}
        >
          {kerja.active ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}
          {t('montase.affiliate.susun')}
        </button>
        {(kerja.job || kerja.error) && <JobProgress job={kerja.job} error={kerja.error} onCancel={kerja.cancel} compact />}
      </section>
      <CatatanUji key={catatanKe} />
    </div>
  );
}
