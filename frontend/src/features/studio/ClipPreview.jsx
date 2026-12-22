import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Play, Pause, RotateCcw, Loader2, Move, Maximize2, Minimize2, Frame } from 'lucide-react';
import { apiPost } from '../../lib/api';
import { fontStack } from '../../lib/fonts';
import { CARD_VARIANTS } from './cardStyles';
import { CANVAS_ASPECT, clipTimeFor, coverPercent, followX, frameInk } from './frames';
import { beginRectDrag } from './rectDrag';
import MediaOverlay from './MediaOverlay';
import { sensorTeks } from '../../lib/sensor';
import { LapisJudul, iniTema, useDaftarTema } from './JudulTema';
import { useT } from '../../lib/i18n';

// `r` adalah rasio yang sama dengan `aspect`, dalam bentuk angka. Batas tinggi
// kanvas dinyatakan lewat lebar (lebar = tinggi x rasio) karena membatasi
// tingginya langsung akan membuat kotak lebih lebar daripada gambarnya, dan
// kotak bingkai di atasnya berhenti menunjuk tempat yang benar.
const RATIO_BOX = {
  '9:16': { width: 300, aspect: '9 / 16', r: 9 / 16 },
  '1:1': { width: 380, aspect: '1 / 1', r: 1 },
  '4:5': { width: 340, aspect: '4 / 5', r: 4 / 5 },
  '16:9': { width: 520, aspect: '16 / 9', r: 16 / 9 },
};

// Ukuran dan margin subtitle disimpan dalam satuan kanvas setinggi 1920 —
// satuan yang sama yang dipakai render, yang menyekalakan gaya ke tinggi kanvas
// sebenarnya. Karena Fontsize pada ASS relatif terhadap PlayResY, pecahan
// nilai/1920 berlaku untuk SEMUA rasio, jadi pratinjau bisa memakai satu rumus.
const CANVAS_H = 1920;

// Plafon jumlah piksel kanvas pratinjau: sebesar bingkai yang akan dirender.
const PIKSEL_KANVAS_MAKS = 1080 * 1920;

// Sama persis dengan WARNA_BAWAAN di backend/app/services/subtitles.py.
// Kalibrasi CSS -> libass. Dipakai subtitle DAN tanda air, karena keduanya
// memakai satuan yang sama di berkas ASS.
const ASS_FONT_RATIO = 0.521 / 0.756;

const WARNA_BAWAAN = ['#FFFFFF', '#7CFFB2', '#FFB3C7', '#B39DFF',
                      '#FFD166', '#5BC8FF', '#FF9F1C', '#B8FF3A'];

/** '#RRGGBB' + ketembusan -> 'rgba(...)'. Diekspor supaya petak contoh preset
 *  memakai perhitungan yang sama — dua salinan berarti dua warna. */
export function hexAlpha(hex, opacity) {
  const c = String(hex || '').trim().replace('#', '');
  if (c.length !== 6) return `rgba(255,255,255,${opacity})`;
  const n = parseInt(c, 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${opacity})`;
}

function padPalette(warna) {
  const out = [...(warna ?? [])];
  for (let i = out.length; i < WARNA_BAWAAN.length; i += 1) out.push(WARNA_BAWAAN[i]);
  return out;
}

/** m:dd — satuan yang sama dengan yang tertulis di bilah transport. */
function clockTime(seconds) {
  const det = Math.max(0, Number(seconds) || 0);
  return `${Math.floor(det / 60)}:${String(Math.floor(det % 60)).padStart(2, '0')}`;
}

/**
 * Pemutar pratinjau klip.
 *
 * Tiga tugasnya:
 *
 * 1. Klip bisa terdiri dari beberapa segmen dari bagian video yang berbeda,
 *    jadi pemutar melompat sendiri ke segmen berikutnya saat segmen berjalan
 *    habis — inilah yang membuat gabungan menit 10 + menit 50 bisa ditonton
 *    utuh sebelum dirender.
 *
 * 2. Menampilkan BINGKAI yang sebenarnya, bukan frame 16:9 apa adanya, memakai
 *    rencana crop yang sama persis yang nanti dikirim ke ffmpeg.
 *
 * 3. Menampilkan subtitle pada ukuran dan posisi yang sebanding dengan hasil
 *    akhirnya, dan membiarkannya digeser serta diubah ukurannya langsung di
 *    atas gambar.
 */
// Perbesaran punch-in pada detik `t`, kembar dengan backend/app/services/punch.py
// (naik 0,12 dtk, turun 0,35 dtk, beberapa titik digabung dengan maksimum).
const PUNCH_NAIK = 0.12;
const PUNCH_TURUN = 0.35;
export function zoomPunch(titik, t) {
  let puncak = 0;
  for (const p of titik || []) {
    const a = Number(p.t) || 0;
    const b = a + (Number(p.dur) || 1);
    const k = (Number(p.skala) || 1.15) - 1;
    const naik = Math.min(1, Math.max(0, (t - a) / PUNCH_NAIK));
    const turun = Math.min(1, Math.max(0, (b + PUNCH_TURUN - t) / PUNCH_TURUN));
    puncak = Math.max(puncak, k * naik * turun);
  }
  return 1 + puncak;
}

/**
 * Bayangan teks pratinjau, cermin dari libass: `pendar` mengaburkan garis luar
 * berwarna (\\blur), dan bayangan berwarna (`bayang_warna`, `shadow_px`)
 * digeser tegas tanpa kabur seperti Shadow pada ASS.
 */
export function bayanganTeks(style, scale, fontPx) {
  const lapis = [];
  const pendar = Number(style?.pendar) || 0;
  if (pendar > 0) {
    const warna = style?.garis_warna || '#000000';
    const r = Math.max(2, pendar * scale * 3.2);
    lapis.push(`0 0 ${r.toFixed(1)}px ${warna}`, `0 0 ${(r * 1.8).toFixed(1)}px ${warna}`);
  }
  const geser = Number(style?.shadow_px) || 0;
  const bayang = style?.bayang_warna;
  if (geser > 3 || (bayang && bayang.toUpperCase() !== '#000000' && geser > 0)) {
    const d = (geser * scale * 1.3).toFixed(1);
    lapis.push(`${d}px ${d}px 0 ${bayang || '#000000'}`);
  } else if (!pendar) {
    lapis.push(`0 ${(fontPx * 0.06).toFixed(1)}px ${(fontPx * 0.2).toFixed(1)}px rgba(0,0,0,0.55)`);
  }
  return lapis.join(', ');
}

export default function ClipPreview({
  src, clip, aspectRatio = '9:16', style,
  videoRef: externalRef,
  constrained = true,
  frameMode = 'smart',
  // Kotak sumber mode "box", dalam persen, dari potongan lajur Bingkai.
  boxRect = null,
  reframe = null,          // {available, crop_w, source_w, keyframes:[[t,x]]}
  reframeLoading = false,
  layout = null,           // {background, frames:[{id,label,src,dst,fit}]}
  cerminSiap = 0,          // bidang terbanyak di potongan Susun/game klip ini
  onKeduaStyleChange = null, // menggeser/mengubah ukuran subtitle KEDUA di atas gambar
  onLayoutChange = null,   // menggeser kotak TUJUAN langsung di atas hasil
  // Mode Main game: menyeret garis pembatas antara bidang wajah dan bidang
  // permainan. Menyeret salah satu kotaknya sendiri hanya memindahkan kotak
  // itu dan meninggalkan celah; pembatas ini menggerakkan KEDUANYA, karena
  // dua bidang yang bertemu di satu garis memang satu angka, bukan dua.
  onGamingWajah = null,
  frameEditing = false,    // kotak bingkai hanya bisa dipegang di tab Bingkai
  selectedFrameId = null,
  onSelectFrame = null,
  onStyleChange = null,    // menggeser/mengubah ukuran subtitle di atas gambar
  // Memindahkan SATU baris subtitle ke tempatnya sendiri di kanvas.
  // Dipanggil dengan {x, y} dalam persen; null berarti baris tidak bisa
  // dipindah sendiri-sendiri (mis. pratinjau di luar Studio).
  onLinePos = null,
  // Melepaskan baris yang sedang tampil dari gaya klip, atau mengembalikannya.
  onLepasBaris = null,
  onCardChange = null,     // menggeser/mengubah ukuran JUDUL kartu di atas gambar
  onJudulVideoChange = null,  // sama, untuk judul yang menempel di dalam video
  // Sisipan: yang sedang dipilih, cara menyimpan petak barunya, dan cara
  // memilihnya dengan mengklik di atas gambar. Ketiganya kosong di luar tab
  // Sisipan, dan di sana pratinjau tidak menggambar pegangan apa pun.
  sisipanTerpilih = null,
  onSisipanRect = null,
  onPilihSisipan = null,
  // Perbesaran bingkai wajah dan geseran tegaknya. 1 dan 0 = seperti sebelum
  // setelan ini ada. Ruang untuk menggeser tegak baru ada begitu bingkainya
  // diperbesar: tanpa perbesaran, potongannya sudah setinggi gambarnya.
  frameZoom = 1,
  frameGeserY = 0,
}) {
  const t = useT();
  const innerRef = useRef(null);
  const videoRef = externalRef ?? innerRef;
  const bgRef = useRef(null);
  const boxRef = useRef(null);
  // Pemutar cermin untuk TIAP bidang susunan. Selalu terpasang (disembunyikan
  // saat tidak dipakai) dan tetap disinkronkan, supaya masuk ke potongan
  // "Susun" tidak memuat video dari nol — dulu terlihat sebagai setengah
  // detik hitam tiap kali sutradara berpindah ke bidikan reaksi. Suara dan
  // waktu klip selalu datang dari satu pemutar utama yang tidak pernah diganti.
  const extraRefs = useRef([]);
  // Elemen video tiap bingkai, dipetakan dari id-nya. Bingkai pengikut
  // menggeser videonya tiap frame lewat ref.
  const frameVideoRefs = useRef({});
  // Rasio sumber dibaca dari berkasnya. Geometri 'cover' tiap bingkai bergantung
  // padanya, dan menebak 16:9 akan menggeser potongan pada sumber 4:3.
  const [sourceAspect, setSourceAspect] = useState(16 / 9);
  const [segIndex, setSegIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [clipTime, setClipTime] = useState(0);
  const [boxH, setBoxH] = useState(0);
  const [boxW, setBoxW] = useState(0);
  const wellRef = useRef(null);
  const [well, setWell] = useState({ w: 0, h: 0 });
  const [dragging, setDragging] = useState(null);   // 'move' | 'size' | null
  const stageRef = useRef(null);
  const [fullscreen, setFullscreen] = useState(false);
  // Panduan area aman: ingat pilihannya, karena yang menyalakannya sedang
  // menata subtitle dan akan berpindah klip berkali-kali.
  const [panduan, setPanduan] = useState(() => {
    try { return localStorage.getItem('omniclip_area_aman') === '1'; } catch { return false; }
  });
  const sakelarPanduan = () => setPanduan((v) => {
    try { localStorage.setItem('omniclip_area_aman', v ? '0' : '1'); } catch { /* mode privat */ }
    return !v;
  });
  // Kartu judul sebagai LAPISAN WAKTU tersendiri di depan klip.
  //
  // Sebelumnya kartunya digambar di atas detik-detik pertama klip yang sedang
  // berjalan: judulnya terlihat, tapi videonya jalan terus di belakangnya dan
  // suaranya tidak dibacakan sama sekali. Itu bukan yang akan dirender — pada
  // mode foto-diam dan foto-merayap ffmpeg menyambung kartunya DI DEPAN,
  // sehingga klipnya baru mulai setelah judulnya selesai dibaca.
  //
  // `cardLeft` null berarti tidak sedang di kartu. Angka berarti sekian detik
  // lagi klipnya mulai, dan selama itu videonya ditahan.
  const [cardLeft, setCardLeft] = useState(null);
  const [cardBusy, setCardBusy] = useState(false);
  const cardAudioRef = useRef(null);
  const cardTimerRef = useRef(null);
  const [cardDrag, setCardDrag] = useState(null);   // 'move' | 'size' | null
  const [batasSeret, setBatasSeret] = useState(null);  // tinggi wajah saat diseret

  const card = clip?.title_card;
  const daftarTema = useDaftarTema();
  const gerakTema = (id) => daftarTema.find((tm) => tm.id === id)?.gerak || '';
  const cardText = ((card?.text || '').trim() || (clip?.title || '').trim());
  const cardSeconds = Math.max(1.2, Number(card?.card_seconds || card?.seconds || 3));
  const cardOn = !!card?.enabled && !!cardText;
  // Hanya dua mode yang benar-benar menahan layar. "Klip langsung jalan"
  // sengaja tidak: itulah artinya.
  const cardHolds = cardOn && card?.mode !== 'overlay';
  // Tanda pengenal bacaan: teks, suara, dan temponya. Begitu salah satunya
  // berubah, berkas suara yang tersimpan sudah membacakan judul yang lain —
  // dan memutarnya berarti penonton mendengar judul lama di atas judul baru.
  const cardSig = `${cardText}|${card?.voice_id || ''}|${card?.rate || 1}`;

  const segments = clip?.segments ?? [];
  const offsets = useMemo(() => {
    let acc = 0;
    return segments.map((s) => {
      const o = acc;
      acc += Math.max(0, s.end - s.start);
      return o;
    });
  }, [segments]);
  const totalDuration = useMemo(
    () => segments.reduce((a, s) => a + Math.max(0, s.end - s.start), 0),
    [segments],
  );

  useEffect(() => {
    setSegIndex(0);
    setClipTime(0);
    const v = videoRef.current;
    if (v && segments[0]) v.currentTime = segments[0].start;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clip?.clip_id, segments[0]?.start, segments.length]);

  // Ruang yang tersedia untuk kanvas, diamati sekali per perubahan ukuran.
  useLayoutEffect(() => {
    const el = wellRef.current;
    if (!el) return undefined;
    const ro = new ResizeObserver(([entry]) => {
      setWell({ w: entry.contentRect.width, h: entry.contentRect.height });
    });
    ro.observe(el);
    const r = el.getBoundingClientRect();
    setWell({ w: r.width, h: r.height });
    return () => ro.disconnect();
  }, []);

  // Tinggi kotak diukur, bukan ditebak, supaya ukuran teks pratinjau benar-benar
  // sebanding dengan hasil render pada rasio apa pun.
  useLayoutEffect(() => {
    const el = boxRef.current;
    if (!el) return undefined;
    const ro = new ResizeObserver(([entry]) => {
      setBoxH(entry.contentRect.height);
      setBoxW(entry.contentRect.width);
    });
    ro.observe(el);
    const rect = el.getBoundingClientRect();
    setBoxH(rect.height);
    setBoxW(rect.width);
    return () => ro.disconnect();
  }, [aspectRatio, frameMode]);

  // Tombol Esc dan tombol layar-penuh bawaan browser sama-sama bisa keluar dari
  // mode ini, jadi keadaannya dibaca dari dokumen — bukan ditebak dari klik.
  useEffect(() => {
    const sync = () => setFullscreen(document.fullscreenElement === stageRef.current);
    document.addEventListener('fullscreenchange', sync);
    return () => document.removeEventListener('fullscreenchange', sync);
  }, []);

  const toggleFullscreen = useCallback(() => {
    if (document.fullscreenElement) document.exitFullscreen?.();
    else stageRef.current?.requestFullscreen?.().catch(() => { /* ditolak browser */ });
  }, []);

  const frames = layout?.frames ?? [];
  // Mode gaming ikut memakai jalur susunan: susunannya memang dua bidang, dan
  // satu-satunya bedanya dari "Susun sendiri" adalah siapa yang menyusunnya.
  const useLayout = (frameMode === 'layout' || frameMode === 'gaming') && frames.length > 0;
  // Susunan bidang digambar di KANVAS dari satu dekoder. Alasannya panjang dan
  // ada di catatan `jumlahCermin` di bawah.
  const pakaiKanvas = (frameMode === 'layout' || frameMode === 'gaming') && frames.length > 0;
  const kanvasRef = useRef(null);
  // Kanvas kecil untuk latar kabur, dan salinan satu bingkai video yang
  // dipakai bersama ketiga gambar; lihat `gambarKanvas`.
  const kaburRef = useRef(null);
  const bufRef = useRef(null);
  // Sidik bingkai yang TERAKHIR digambar, supaya pratinjau yang dijeda tidak
  // menggambar ulang gambar yang sama enam puluh kali sedetik.
  const sidikGambarRef = useRef(null);
  // Detik yang terakhir benar-benar digambar. Dipakai membedakan gambar yang
  // DIAM dari gambar yang sedang berganti; lihat `gambarKanvas`.
  const waktuGambarRef = useRef(null);
  // Sudah pernah ada satu bingkai yang benar-benar tergambar?
  //
  // Sebelum itu kanvasnya hitam pekat, dan hitam tidak mengatakan apa-apa.
  // Pemiliknya bertanya persis itu, 1 Oktober 2026: "apakah layar hitam ini
  // pertanda bahwa sistem sedang menyiapkan preview, jika iya hingga kapan
  // saya harus menunggu". Jawabannya tidak boleh ditebak dari warna.
  const [kanvasSiap, setKanvasSiap] = useState(false);
  // Cermin `kanvasSiap` yang bisa dibaca dari dalam loop rAF tanpa membuat
  // `gambarKanvas` dibangun ulang tiap kali nilainya berubah.
  const kanvasSiapRef = useRef(false);
  // Bentuk susunan yang sedang digambar, dalam satu teks. Ikut ke dalam sidik
  // di atas supaya menggeser sebuah kotak langsung menggambar ulang.
  const tandaFrames = useMemo(
    () => (frames ?? []).map((f) => `${f.src?.x},${f.src?.y},${f.src?.w},${f.src?.h}`
      + `:${f.dst?.x},${f.dst?.y},${f.dst?.w},${f.dst?.h}`).join('|')
      + `#${layout?.background ?? ''}`,
    [frames, layout?.background]);
  const useReframe = (frameMode === 'smart' || frameMode === 'motion')
    && reframe?.available && constrained && !useLayout;
  const useCenter = frameMode === 'center' && !useLayout;
  const useOriginal = frameMode === 'original' && !useLayout;
  // Kotak tetap: dipotong persis seperti yang akan dilakukan ffmpeg. Tanpa
  // cabang ini ia jatuh ke bilah kabur — pratinjaunya menyebut "Bilah kabur"
  // sementara linimasanya menyebut "Kotak tetap", dan yang dipercaya orang
  // adalah yang terlihat.
  const useBox = frameMode === 'box' && boxRect && !useLayout;
  const useBlur = !useReframe && !useCenter && !useOriginal && !useLayout && !useBox;
  // Susunan bingkai jarang menutupi seluruh kanvas, celah di antaranya diisi
  // versi kabur dari sumbernya, kecuali bila pengguna memilih hitam pekat.
  //
  // Tapi susunan "Main game" MENUTUPI kanvas seluruhnya: bidang wajah di atas
  // dan bidang permainan mengisi sisanya. Latar kaburnya tidak pernah terlihat
  // satu piksel pun, dan ia sebuah pemutar video Full HD yang mendekode terus.
  // Pada laptop 15 watt milik pemiliknya itu bukan kemewahan yang bisa
  // diabaikan: lima pemutar serentak membuat pratinjaunya tinggal hitam saat
  // berpindah klip.
  const bidangMenutupKanvas = useLayout && frames.length > 0 && frames.some(
    (f) => f.dst.x <= 0.01 && f.dst.y <= 0.01
           && f.dst.w >= 99.99 && f.dst.h >= 99.99,
  );
  const petakTertutup = useLayout && frames.length > 1 && (() => {
    // Dua bidang yang bertumpuk vertikal dan bersama-sama setinggi kanvas.
    const urut = [...frames].sort((a, b) => a.dst.y - b.dst.y);
    let y = 0;
    for (const f of urut) {
      if (f.dst.x > 0.01 || f.dst.w < 99.99 || f.dst.y > y + 0.01) return false;
      y = Math.max(y, f.dst.y + f.dst.h);
    }
    return y >= 99.99;
  })();
  // Latar kabur: kanvas menggambarnya sendiri dari bingkai yang sama, jadi
  // elemen videonya tidak perlu dibuat sama sekali di jalur kanvas. Itu satu
  // dekoder 1080p60 yang hilang begitu saja.
  const showBlurBg = !pakaiKanvas
    && (useBlur || (useLayout && layout?.background !== 'black'
                    && !bidangMenutupKanvas && !petakTertutup));
  const canvasAspect = CANVAS_ASPECT[aspectRatio] ?? 9 / 16;

  const secondaries = useCallback(
    () => [bgRef.current, ...extraRefs.current.filter((el) => el && el.dataset.tampil === '1')]
      .filter(Boolean), []);
  const cerminTersembunyi = useCallback(
    () => extraRefs.current.filter((el) => el && el.dataset.tampil !== '1'), []);

  /**
   * Memasang pemutar utama, dan MENYERAHKAN posisinya saat elemennya berganti.
   *
   * Mode biasa dan mode susunan memakai elemen <video> yang berbeda. Saat
   * pemutaran melewati batas kunci "Susun" — misalnya bidikan reaksi dari
   * sutradara — elemen lama dilepas dan yang baru dipasang di detik NOL video
   * sumber, dalam keadaan berhenti. Jam editor membacanya, kuncinya kembali ke
   * mode dasar, elemennya berganti lagi: pratinjau hitam lalu terlempar ke awal
   * klip. Di sini posisi dan status putar elemen lama dicatat saat ia dilepas,
   * lalu dipulihkan pada elemen penggantinya.
   *
   * React memanggil ref-callback sebaris ulang pada setiap render (null lalu
   * elemen yang SAMA). Pemulihan hanya dilakukan bila elemennya memang lain —
   * kalau tidak, video akan diseek ke posisinya sendiri sepuluh kali sedetik.
   */
  const lepasRef = useRef(null);
  const posisiRef = useRef(null);
  const pasangUtama = useCallback((el) => {
    if (!el) {
      const lama = videoRef.current;
      if (lama) {
        lepasRef.current = lama;
        posisiRef.current = { t: lama.currentTime, main: !lama.paused };
      }
      videoRef.current = null;
      return;
    }
    const lama = lepasRef.current;
    lepasRef.current = null;
    videoRef.current = el;
    if (!lama || lama === el || !posisiRef.current) return;
    const { t: tk, main } = posisiRef.current;
    posisiRef.current = null;
    // Disetel SEKETIKA, bahkan sebelum metadatanya ada: browser menyimpannya
    // sebagai posisi awal. Menunggu `loadedmetadata` saja tidak cukup — di
    // sela itu penjaga "parkir" Editor melihat elemen baru di detik 0 sumber,
    // memindahkannya ke awal klip, dan jam editor ikut terlempar ke sana.
    // Terlacak lewat penyadap currentTime: 142,47 → 134,36 dalam satu denyut.
    el.currentTime = tk;
    const lanjut = () => {
      if (Math.abs(el.currentTime - tk) > 0.3) el.currentTime = tk;
      if (main) el.play().catch(() => {});
    };
    if (el.readyState >= 1) lanjut();
    else el.addEventListener('loadedmetadata', lanjut, { once: true });
  }, [videoRef]);

  const readAspect = useCallback((e) => {
    const { videoWidth: w, videoHeight: h } = e.currentTarget;
    if (w > 0 && h > 0) setSourceAspect(w / h);
  }, []);

  // Daftar cermin dipangkas saat jumlah bingkai berkurang. Tanpa ini, elemen
  // yang sudah dilepas React tetap tercatat di sini dan loop sinkronisasi
  // menyetel `currentTime` pada node yang tidak lagi ada di halaman.

  /**
   * SATU dekoder, digambar berkali-kali.
   *
   * Susunan dua bidang dulu dibuat dengan satu elemen `<video>` per bidang,
   * masing-masing memutar BERKAS YANG SAMA. Terukur di mesin pemiliknya pada
   * klip gaming 1920x1080 60 fps: EMPAT pemutar hidup sekaligus — pemutar
   * utama, latar kabur, bidang wajah, bidang permainan — menuntut 210 bingkai
   * per detik didekode, dan yang berhasil cuma sebagian. Dari 2.517 bingkai
   * dalam 12 detik, 1.043 jatuh: 41%. Itulah yang terlihat sebagai gambar
   * tersendat, dan saat dekodernya kehabisan napas sama sekali, sebagai bidang
   * yang kosong. Dilaporkan pemiliknya 30 September 2026: "maju mundur
   * tersendat sendat" dan "gamenya menjadi putih".
   *
   * Satu berkas tidak perlu didekode empat kali untuk digambar di empat
   * tempat. Pemutar utama tetap satu-satunya yang mendekode; kanvas menyalin
   * bingkainya ke tiap bidang dengan `drawImage`. Menyalin sudah dikerjakan
   * GPU dan ongkosnya tidak sebanding dengan mendekode.
   *
   * Ini sekaligus menghapus seluruh persoalan penyerentakan: tidak ada lagi
   * cermin yang bisa tertinggal, jadi tidak ada lagi yang perlu dikejar dengan
   * kecepatan putar atau dilompatkan.
   *
   * HARGANYA, dan kenapa ia tetap dibayar. Memindahkan bingkai dari elemen
   * <video> ke kanvas memakan 11 ms dan angkanya sama saja berapa pun ukuran
   * tujuannya — terukur 30 September 2026, menggambar ke kanvas 48 piksel pun
   * 10,78 ms. Elemen <video> tidak menanggung itu karena disusun langsung oleh
   * GPU tanpa pernah melewati CPU. Jadi jalur kanvas menahan pratinjau di
   * sekitar 30 fps.
   *
   * Keduanya diukur berdampingan di mesin yang sama, dan kanvas tetap menang:
   *
   *   kanvas         : 30 fps, 2 pemutar, 68-90 bingkai jatuh di satu pemutar
   *   elemen <video> : 23 fps, 4 pemutar, 179-180 jatuh di TIGA pemutar
   *
   * Membatasi ukuran salinan tidak menolong (30,1 -> 29,0 fps), yang
   * menegaskan ongkosnya murni pembacaan, bukan pengisian piksel.
   *
   * Tuas berikutnya bukan di sini melainkan di SUMBERNYA: ongkos pembacaan
   * ikut resolusi video, dan pratinjau memutar berkas 1080p60 apa adanya.
   * `services/proksi.py` sudah bisa membuat salinan yang lebih kecil, tapi
   * `AMBANG_PUTAR = 1920` menahannya untuk sumber yang lebih lebar dari 1920.
   * Aturan itu ditulis demi kualitas gambar dan masih benar untuk satu
   * dekoder; ia hanya tidak melihat laju bingkai.
   */
  // CERMIN SIAGA DIHAPUS.
  //
  // Ia ada supaya potongan "Susun" berikutnya tampil tanpa jeda hitam: satu
  // pemutar dihangatkan lebih dulu di belakang layar. Harganya satu dekoder
  // 1080p60 yang berjalan terus untuk sesuatu yang mungkin tidak pernah tiba.
  //
  // Dengan jalur kanvas tidak ada lagi yang perlu dihangatkan. Begitu potongan
  // bersusun tiba, kanvas menggambar dari pemutar utama yang memang sudah
  // berjalan, pada bingkai layar berikutnya. Menunggu satu bingkai jauh lebih
  // murah daripada mendekode 60 bingkai per detik sepanjang klip.
  const jumlahCermin = pakaiKanvas ? 0 : (useLayout ? frames.length : 0);

  /**
   * Menggambar seluruh susunan ke kanvas dari SATU bingkai video.
   *
   * Geometrinya diambil dari `coverPercent` yang sama persis dengan yang dulu
   * dipakai untuk menempatkan elemen `<video>` cermin. Itu disengaja: kalau
   * rumusnya ditulis ulang di sini, pratinjau bisa bergeser diam-diam dari
   * apa yang sudah terbukti benar.
   */
  const gambarKanvas = useCallback(() => {
    const cv = kanvasRef.current;
    const v = videoRef.current;
    if (!cv || !v || !v.videoWidth) return;
    const lebar = cv.clientWidth;
    const tinggi = cv.clientHeight;
    if (!lebar || !tinggi) return;
    // KANVAS DIGAMBAR LEBIH RAPAT DARIPADA LAYAR.
    //
    // Terukur 1 Oktober 2026 di Studio pemiliknya: kanvas pratinjau 287x511
    // piksel, di sebelah panel VIDEO SUMBER selebar 913. Ukurannya tidak bisa
    // dinaikkan — `fit` sudah mengambil seluruh tinggi yang tersedia — jadi
    // yang bisa dinaikkan kerapatannya. Pada satu piksel per piksel, tepi
    // huruf subtitle dan garis di dalam permainan jatuh persis di antara dua
    // piksel dan hilang; itu yang terbaca sebagai "kualitas video preview yang
    // masih jelek", dua kali dilaporkan.
    //
    // Menggambar lebih rapat lalu membiarkan peramban mengecilkannya memberi
    // perata-rataan yang benar untuk tiap piksel layar.
    //
    // DIJEDA: serapat ukuran render. BERJALAN: dua kali kerapatan layar.
    //
    // Pemiliknya meminta mutu tertinggi, 1 Oktober 2026: "lebih baik jika
    // membuat video preview dengan kualitas terbaik daripada lancar tapi
    // kualitasnya jelek". Lalu, sesudah kerapatan dinaikkan sampai ukuran
    // render, ia melaporkan kembalinya "video looping atau hitam". Keduanya
    // benar, dan keduanya bisa dipenuhi sekaligus — tapi tidak dengan satu
    // angka.
    //
    // Sebabnya ongkos yang SAYA UKUR DI PERAMBAN YANG SALAH. Angka pertama
    // (0,25 / 0,69 / 1,34 ms) datang dari Chromium headless. Pada Firefox,
    // yang dipakai pemiliknya, penskalaan kanvas tiga puluh kali lebih mahal.
    // Ketiga penggambaran satu bingkai, mesin yang sama, 1 Oktober 2026:
    //
    //                      Firefox    Chromium
    //   287x511            2,07 ms     0,09 ms
    //   574x1022           6,27 ms     0,23 ms
    //   1080x1920         15,33 ms     0,49 ms
    //
    // `imageSmoothingQuality` hampir tidak berpengaruh di Firefox (15,33
    // lawan 14,67), jadi yang mahal memang jumlah pikselnya.
    //
    // 15,3 ms di atas 10,8-12,3 ms untuk membaca bingkai dari dekoder berarti
    // plafon 38 fps sebelum apa pun yang lain dihitung — dan pada mesin yang
    // sedang memindai wajah di latar, itu runtuh jadi hitam dan tersendat.
    // Pada 574x1022 ongkosnya 17 ms, yaitu plafon 58 fps: aman.
    //
    // Yang menjadikannya bukan kompromi: saat DIJEDA tidak ada bingkai
    // berikutnya yang dikejar, jadi 15 ms boleh dibayar — sekali saja, lihat
    // penjaga `diam` di bawah. Dan dijeda itulah saat orang benar-benar
    // memeriksa mutu gambarnya. Yang bergerak dibuat lancar, yang diam dibuat
    // setajam hasil rendernya.
    const dprLayar = Math.min(2, window.devicePixelRatio || 1);
    const luas = Math.max(1, lebar * tinggi);
    // "Diam" berarti gambarnya BENAR-BENAR tidak berganti: berhenti, dan
    // detiknya sama dengan yang terakhir digambar.
    //
    // Memakai `paused` saja tidak cukup. Menggeser garis main pada pratinjau
    // yang berhenti mengganti bingkainya puluhan kali sedetik, dan tiap
    // bingkai itu akan dibayar penuh 15 ms — persis beban yang sedang
    // dihindari, hanya pindah dari memutar ke menggeser. Yang berganti
    // digambar cepat; begitu ia berhenti berganti, denyut rAF berikutnya
    // menggambarnya sekali lagi dengan rapat penuh.
    const berubah = v.currentTime !== waktuGambarRef.current;
    const diam = v.paused && !berubah;
    const dpr = diam
      ? Math.max(dprLayar, Math.sqrt(PIKSEL_KANVAS_MAKS / luas))
      : Math.min(Math.max(dprLayar, 2), Math.sqrt(PIKSEL_KANVAS_MAKS / luas));
    const bw = Math.round(lebar * dpr);
    const bh = Math.round(tinggi * dpr);

    // GAMBAR YANG SAMA TIDAK DIGAMBAR DUA KALI.
    //
    // Loop rAF memanggil fungsi ini enam puluh kali sedetik, juga saat
    // videonya berhenti. Tanpa penjaga ini, pratinjau yang dijeda membakar
    // 15 ms tiap bingkai layar untuk menggambar gambar yang sama persis —
    // dan mesin yang sibuk begitu tidak punya sisa untuk pekerjaan yang
    // benar-benar ditunggu orang. Terukur sesudah penjaga ini dipasang: nol
    // penggambaran dalam tiga detik pratinjau yang berhenti.
    //
    // Ukuran kanvas ikut ke dalam sidiknya, dan itu yang membuat peningkatan
    // mutu di atas terjadi: bingkai yang sama pada rapat yang lebih tinggi
    // bersidik lain, jadi ia digambar sekali lagi lalu berhenti.
    const sidik = `${v.currentTime}|${bw}x${bh}|${tandaFrames}`;
    if (sidikGambarRef.current === sidik) return;
    sidikGambarRef.current = sidik;
    waktuGambarRef.current = v.currentTime;

    if (cv.width !== bw) cv.width = bw;
    if (cv.height !== bh) cv.height = bh;
    const g = cv.getContext('2d', { alpha: false });
    if (!g) return;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    // Penyaring penskalaan yang BAIK, disetel sekali di sini.
    //
    // Bawaan kanvas untuk `imageSmoothingQuality` adalah 'low', yaitu bilinear
    // dua titik. Untuk memperbesar itu tidak apa-apa, tapi bidang permainan
    // justru DIKECILKAN — 1920 piksel sumber ke sekitar 560 piksel panel,
    // hampir 3,5 kali — dan bilinear yang mengecilkan sebanyak itu membuang
    // sebagian besar pikselnya tanpa dirata-rata dulu. Hasilnya tepi yang
    // bergerigi dan berkedip saat gambarnya bergerak. Di sebelahnya panel
    // VIDEO SUMBER menampilkan video yang sama, dikecilkan peramban dengan
    // penyaring yang benar, jadi bedanya berdampingan dan jelas: "kualitas
    // video preview yang masih jelek" (1 Oktober 2026).
    //
    // 'high' meminta penyaring bertahap milik peramban. Ongkosnya tidak
    // terukur di sini karena yang mahal tetap membaca bingkai dari dekoder
    // (10,8-12,3 ms), bukan mengisi pikselnya.
    g.imageSmoothingEnabled = true;
    g.imageSmoothingQuality = 'high';

    // BINGKAI VIDEO DIBACA SEKALI, lalu disalin dari salinannya.
    //
    // Terukur 30 September 2026 di mesin pemiliknya: `drawImage` dari sebuah
    // elemen <video> memakan 10,8-12,3 ms, dan angkanya SAMA saja berapa pun
    // ukuran tujuannya — menggambar ke kanvas 48 piksel pun 10,78 ms. Jadi
    // yang mahal bukan mengisi piksel melainkan memindahkan bingkainya dari
    // dekoder ke kanvas. `drawImage` dari kanvas ke kanvas cuma 1,07 ms.
    //
    // Versi sebelumnya membaca video TIGA KALI per bingkai (latar, bidang
    // wajah, bidang permainan): 33 ms, yang sendirian sudah menahan pratinjau
    // di sekitar 30 fps, dan terukur 21,8 fps. Membacanya sekali lalu menyalin
    // tiga kali: 11 + 3 = 14 ms.
    // Salinannya SEBESAR SUMBERNYA, bukan dikecilkan.
    //
    // Sempat dibatasi dua kali lebar kanvas dengan alasan menghemat pengisian
    // piksel. Itu dua kali salah. Pertama, ia tidak menghemat apa pun —
    // terukur 30,1 lawan 29,0 fps, di dalam batas galat — karena yang mahal
    // membaca bingkainya, bukan mengisinya. Kedua, dan ini yang merusak:
    // bidang wajah memotong sekitar 15% dari salinan itu lalu
    // MEMBESARKANNYA. Dari salinan 496 piksel, potongan itu lahir dari 74
    // piksel. Pemiliknya melihatnya langsung, 1 Oktober 2026: "kualitasnya
    // masih tetap jelek di preview".
    const sw = v.videoWidth;
    const sh = v.videoHeight;
    const buf = bufRef.current || (bufRef.current = document.createElement('canvas'));
    if (buf.width !== sw) buf.width = sw;
    if (buf.height !== sh) buf.height = sh;
    const gb = buf.getContext('2d', { alpha: false });
    if (!gb) return;
    try {
      gb.drawImage(v, 0, 0, sw, sh);
    } catch {
      // Bingkai belum siap. Kanvasnya dibiarkan apa adanya dan kabar
      // "menyiapkan" tetap terpampang; yang tidak boleh terjadi adalah
      // hitam diam-diam.
      sidikGambarRef.current = null;
      waktuGambarRef.current = null;
      return;
    }
    if (!kanvasSiapRef.current) {
      kanvasSiapRef.current = true;
      setKanvasSiap(true);
    }

    // Latar: hitam pekat, atau bingkai yang sama diperbesar dan dikaburkan —
    // sama seperti yang dilakukan ffmpeg saat merender.
    g.fillStyle = '#000';
    g.fillRect(0, 0, lebar, tinggi);
    if (layout?.background !== 'black') {
      const sa = v.videoWidth / v.videoHeight;
      const ka = lebar / tinggi;
      const w = sa > ka ? tinggi * sa : lebar;
      const h = sa > ka ? tinggi : lebar / sa;
      // DIKECILKAN LALU DIBESARKAN LAGI, bukan `ctx.filter = 'blur(...)'`.
      //
      // Blur kanvas di Firefox dikerjakan perangkat lunak dan mahalnya tidak
      // sebanding: terukur 19,4 ms per bingkai pada kanvas 248x441 saja, yang
      // sendirian sudah menahan pratinjau di bawah 51 fps. Digabung dengan
      // sisanya, pratinjau jatuh ke 12,6 fps sementara panel sumber tetap
      // lancar — persis yang dilaporkan pemiliknya 30 September 2026.
      //
      // Mengecilkan gambar ke 48 piksel lalu membesarkannya kembali memberi
      // pengaburan yang sama meyakinkannya, dikerjakan penskala bawaan
      // peramban, dan ongkosnya mendekati nol. Yang dilihat penonton di sini
      // memang cuma warna yang melebar di belakang bidang-bidangnya.
      const kecil = kaburRef.current || (kaburRef.current = document.createElement('canvas'));
      const kw = 48;
      const kh = Math.max(1, Math.round(kw / Math.max(0.2, sa)));
      if (kecil.width !== kw) kecil.width = kw;
      if (kecil.height !== kh) kecil.height = kh;
      try {
        const gk = kecil.getContext('2d');
        gk.drawImage(buf, 0, 0, kw, kh);
        g.drawImage(kecil, (lebar - w) / 2, (tinggi - h) / 2, w, h);
      } catch { /* bingkai belum siap */ }
    }

    for (const f of frames) {
      const geo = coverPercent(f.src, f.dst, sourceAspect, canvasAspect, f.fit);
      if (!geo) continue;
      const kx = (f.dst.x / 100) * lebar;
      const ky = (f.dst.y / 100) * tinggi;
      const kw = (f.dst.w / 100) * lebar;
      const kh = (f.dst.h / 100) * tinggi;
      // Bingkai pengikut: geser mendatar mengikuti jejak wajah, rumus yang
      // sama dengan yang dipakai render.
      let kiri = geo.left;
      if (f.follow && reframe?.people?.length) {
        const tk = clipTimeFor(clip?.segments, v.currentTime);
        const x = followX(reframe, f, tk);
        if (x !== null) kiri = geo.left + ((f.src.x - x) / 100) * geo.width;
      }
      g.save();
      g.beginPath();
      g.rect(kx, ky, kw, kh);
      g.clip();
      try {
        g.drawImage(buf,
          kx + (kiri / 100) * kw, ky + (geo.top / 100) * kh,
          (geo.width / 100) * kw, (geo.height / 100) * kh);
      } catch { /* bingkai belum siap */ }
      g.restore();
    }
  }, [frames, sourceAspect, canvasAspect, layout?.background, reframe,
      clip?.segments, videoRef]);

  /**
   * Posisi crop pada waktu klip tertentu.
   *
   * Keyframe hanya ditulis saat nilainya berubah, jadi pencarian di sini
   * mengambil perintah terakhir yang berlaku — persis cara `sendcmd` ffmpeg
   * menafsirkannya, sehingga pratinjau dan hasil render tidak berbeda.
   */
  const cropXAt = useMemo(() => {
    const kf = reframe?.keyframes;
    if (!kf?.length) return null;
    return (tk) => {
      let lo = 0;
      let hi = kf.length - 1;
      if (tk <= kf[0][0]) return kf[0][1];
      while (lo < hi) {
        const mid = Math.ceil((lo + hi) / 2);
        if (kf[mid][0] <= tk) lo = mid;
        else hi = mid - 1;
      }
      return kf[lo][1];
    };
  }, [reframe]);

  /**
   * Geseran video, satu-satunya sumber kebenaran.
   *
   * Ada DUA pihak yang menulis `transform` ke elemen yang sama: React lewat
   * objek gaya, dan loop rAF mode ikut-wajah lewat DOM langsung. Keduanya
   * harus setuju, dan satu-satunya cara membuatnya setuju adalah satu nilai
   * yang dibaca keduanya.
   *
   * Versi sebelumnya menulis `transform = ''` untuk membersihkan sisa geseran
   * mode ikut-wajah. Itu memang membersihkannya — sekaligus MENGHAPUS geseran
   * yang dibutuhkan potong-tengah, yang baru saja dipasang React. Videonya
   * lalu duduk mulai dari tengah kotak, dan separuh kiri kanvas tergambar
   * hitam. Ini kambuhan dari bug bilah-kabur yang dulu, dengan arah terbalik.
   */
  // Perbesaran dijepit sama dengan `ZOOM_MAKS` di reframe.py.
  const zPerbesar = Math.max(1, Math.min(2, Number(frameZoom) || 1));
  const zoom = reframe?.source_w && reframe?.crop_w
    ? (reframe.source_w / reframe.crop_w) * 100 * zPerbesar : 100 * zPerbesar;
  // Tinggi potongan sesudah diperbesar, dan berapa persen tinggi ELEMEN yang
  // harus digeser supaya bagian yang dipilih yang terlihat. Rumusnya cermin
  // dari `petak_zoom` di reframe.py; kalau yang satu berubah, yang lain ikut.
  const zTinggiPct = 100 * zPerbesar;
  const zGeserPct = (() => {
    if (zPerbesar <= 1 || !reframe?.source_h) return 0;
    const h = reframe.source_h / zPerbesar;
    const sisa = Math.max(0, reframe.source_h - h);
    const bagian = Math.max(0, Math.min(1,
      // Tandanya MINUS: angkanya menyatakan ke mana gambarnya pindah, bukan
      // ke mana jendelanya pindah. Keduanya berlawanan.
      0.5 - Math.max(-100, Math.min(100, Number(frameGeserY) || 0)) / 200));
    return -((sisa * bagian) / reframe.source_h) * 100;
  })();

  const baseTransform = useReframe ? 'translateX(0) translateY(0)'
    : useCenter ? 'translateX(-50%)' : 'none';

  useEffect(() => {
    if (!useReframe && videoRef.current) {
      videoRef.current.style.transform = baseTransform;
    }
  }, [useReframe, videoRef, aspectRatio, frameMode, reframe, baseTransform]);

  // Loop rAF: menggerakkan crop lewat ref (tanpa state) dan menyegarkan waktu
  // klip pada ~20 Hz. `timeupdate` hanya menyala 4 Hz — terlalu kasar untuk
  // sorotan karaoke per kata, dan jauh terlalu kasar untuk gerakan kamera.
  /**
   * Memaksa sebuah pemutar yang BERHENTI menggambar ulang bingkainya.
   *
   * Menyetel `currentTime` pada video yang sedang berhenti memindahkan
   * posisinya, tapi tidak dijamin menampilkan bingkai baru: Firefox menyimpan
   * bingkai terakhir yang sudah didekode dan baru menggantinya saat ada yang
   * memaksa. Akibatnya jam pratinjau berjalan benar sementara GAMBARNYA
   * tertinggal di tempat lain, dan gambar basi itu ikut terbawa saat berpindah
   * klip. Dilaporkan pemiliknya 29 September 2026: "video preview tidak sama
   * dengan video asli... bahkan di klip klip lain juga tampilan preview sama".
   *
   * Memutar sekejap lalu berhenti lagi memaksa dekoder menyajikan bingkai di
   * posisi yang baru. Cerminnya bisu, jadi tidak ada suara yang bocor.
   */
  const segarkan = useCallback((el) => {
    if (!el || !el.paused) return;
    try {
      const p = el.play();
      if (p && typeof p.then === 'function') {
        p.then(() => { if (!el.paused) el.pause(); }).catch(() => {});
      } else if (!el.paused) {
        el.pause();
      }
    } catch { /* pemutar yang belum siap bukan kegagalan */ }
  }, []);

  useEffect(() => {
    let raf;
    let lastPushed = -1;
    const tick = () => {
      const v = videoRef.current;
      if (v) {
        const seg = segments[segIndex];
        // Sebelum pemutar sempat melompat ke awal segmen, currentTime masih 0
        // dan selisihnya negatif. Angka negatif di timecode terbaca sebagai
        // kerusakan, padahal ia hanya berarti "belum mulai".
        const tk = constrained && seg
          ? Math.max(0, (offsets[segIndex] ?? 0) + (v.currentTime - seg.start))
          : v.currentTime;

        if (useReframe && cropXAt) {
          const x = cropXAt(Math.max(0, tk));
          // Persen di `translate` dihitung terhadap ukuran ELEMEN, dan
          // elemen sudah ikut membesar bersama perbesarannya. Jadi pecahan
          // "x terhadap lebar sumber" tetap benar apa pun perbesarannya, dan
          // tidak ada faktor zoom yang perlu ditulis di sini.
          v.style.transform = `translateX(${(-x / reframe.source_w) * 100}%) `
            + `translateY(${zGeserPct}%)`;
        }
        // Bingkai pengikut: geser videonya mengikuti jejak wajah. Rumusnya
        // sama dengan yang dipakai render, dari jejak yang sama, jadi yang
        // terlihat di sini adalah yang akan keluar dari ffmpeg.
        if (useLayout && reframe?.people?.length) {
          for (const f of frames) {
            const entry = frameVideoRefs.current[f.id];
            if (!f.follow || !entry?.el || !entry.geo) continue;
            const x = followX(reframe, f, tk);
            if (x === null) continue;
            entry.el.style.left =
              `${entry.geo.left + ((f.src.x - x) / 100) * entry.geo.width}%`;
          }
        }

        // Jalur kanvas: satu gambar per bingkai layar, dari dekoder yang sama.
        // Tidak ada cermin yang perlu diserentakkan, jadi seluruh blok di
        // bawah ini dilewati.
        if (pakaiKanvas) {
          gambarKanvas();
        }

        // Semua elemen cermin — latar kabur dan bingkai kedua dan seterusnya —
        // dibetulkan hanya saat sudah menyimpang. Menyetel `currentTime` tiap
        // frame membuat dekoder mencari terus dan gambarnya tersendat.
        for (const m of secondaries()) {
          const beda = m.currentTime - v.currentTime;
          if (v.paused) {
            // Berhenti: satu-satunya cara menyamakan gambar adalah melompat.
            if (Math.abs(beda) > 0.25) {
              m.currentTime = v.currentTime;
              segarkan(m);
            }
            if (!m.paused) m.pause();
            continue;
          }
          if (m.paused) m.play().catch(() => { /* diabaikan */ });
          // Sedang berjalan: DIKEJAR dengan kecepatan, bukan dengan lompatan.
          //
          // Melompat tiap kali selisihnya lewat 0,25 detik adalah lingkaran
          // yang tidak pernah tertutup pada mesin yang pas-pasan: cermin yang
          // tertinggal dilompatkan, lompatan itu sendiri memaksa dekoder
          // mencari bingkai kunci dan membuatnya tertinggal lagi, lalu
          // dilompatkan lagi. Yang terlihat pemiliknya persis seperti
          // laporannya: "video tidak jalan dan hanya looping maju mundur".
          //
          // Mengubah kecepatan 4% tidak terlihat mata dan tidak memaksa
          // pencarian sama sekali. Lompatan disimpan untuk selisih yang memang
          // tidak bisa dikejar (pengguna menggeser garis main).
          if (Math.abs(beda) > 1.5) {
            m.currentTime = v.currentTime;
            m.playbackRate = 1;
          } else if (Math.abs(beda) > 0.04) {
            // Kecepatannya SEBANDING dengan selisihnya, bukan satu langkah
            // tetap 4%. Lihat catatan yang sama di FrameStage.jsx.
            m.playbackRate = Math.max(0.88, Math.min(1.12, 1 - beda * 0.35));
          } else if (m.playbackRate !== 1) {
            m.playbackRate = 1;
          }
        }
        // Cermin yang sedang tidak tampil: diam, tapi detiknya dijaga dekat
        // pemutar utama. Begitu potongan "Susun" tiba, gambarnya sudah ada.
        for (const m of cerminTersembunyi()) {
          if (!m.paused) m.pause();
          if (Math.abs(m.currentTime - v.currentTime) > 1.0) {
            m.currentTime = v.currentTime;
            segarkan(m);
          }
        }
        if (Math.abs(tk - lastPushed) > 0.05) {
          lastPushed = tk;
          setClipTime(tk);
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
    // `zGeserPct` WAJIB ada di daftar ini. Loop rAF menuliskan geseran tegak
    // dari nilai yang tertangkap saat efeknya dibuat; tanpa ia di sini,
    // penggeser di panel Bingkai mengubah angkanya sementara gambar di
    // pratinjau tetap diam pada nilai lama.
    // `pakaiKanvas` dan `gambarKanvas` WAJIB ada di daftar ini.
    //
    // Loop rAF menangkap nilainya saat efek dibuat. Saat pratinjau pertama
    // dipasang, susunan bingkainya belum sampai, jadi `pakaiKanvas` masih
    // false — dan tanpa keduanya di sini loop itu memakai false SELAMANYA.
    // Kanvasnya tetap terpasang menutupi video (yang di mode susunan memang
    // dibuat transparan), tapi tidak pernah ada yang menggambarinya. Yang
    // terlihat: pratinjau hitam yang tidak bisa diputar, sementara panel
    // Video sumber di sebelahnya sudah menunjukkan kotak-kotaknya. Dilaporkan
    // pemiliknya 30 September 2026.
  }, [videoRef, segments, segIndex, offsets, constrained, useReframe, cropXAt,
      reframe, secondaries, cerminTersembunyi, useLayout, frames, zGeserPct, segarkan,
      pakaiKanvas, gambarKanvas]);

  // Sekali gambar begitu kanvasnya terpasang atau susunannya berubah, tanpa
  // menunggu bingkai animasi berikutnya. Pratinjau yang sedang DIJEDA tidak
  // boleh menunggu apa pun untuk menampilkan gambarnya.
  useEffect(() => {
    if (!pakaiKanvas) return undefined;
    const id = requestAnimationFrame(gambarKanvas);
    return () => cancelAnimationFrame(id);
  }, [pakaiKanvas, gambarKanvas, frames]);

  // Berkas lain berarti dekoder lain: kesiapan yang lama tidak berlaku lagi.
  useEffect(() => {
    kanvasSiapRef.current = false;
    sidikGambarRef.current = null;
    waktuGambarRef.current = null;
    setKanvasSiap(false);
  }, [src]);

  const handleTimeUpdate = () => {
    const v = videoRef.current;
    const seg = segments[segIndex];
    if (!v || !seg) return;
    if (!constrained) return;
    // Batas klip hanya berlaku saat SEDANG DIPUTAR.
    //
    // Keduanya di bawah memulangkan playhead ke awal klip, dan selama ia juga
    // berjalan saat dijeda, mengklik dekat akhir klip di linimasa rekaman
    // mustahil: begitu playhead mendarat di sana, denyut berikutnya langsung
    // memulangkannya. Yang terlihat pengguna adalah klik yang tidak pernah
    // sampai. Saat dijeda, tempat playhead diletakkan adalah tempat yang
    // dimaksud — termasuk persis di ujung, tempat orang memeriksa apakah
    // kalimatnya terpotong.
    if (v.paused) return;

    // Mundur ke segmen SEBELUMNYA dikenali, bukan dilawan.
    //
    // `segIndex` dulu hanya pernah maju — disetel ke 0 atau ke segmen
    // berikutnya, tidak pernah ke belakang. Padahal memundurkan video bisa
    // mendaratkan playhead di segmen mana pun. Yang terjadi kemudian: penjaga
    // di bawah melihat waktu yang "sebelum awal segmen ini", lalu menyeretnya
    // maju ke awal segmen yang dianggapnya aktif — setiap denyut, berkali-kali
    // dalam sedetik. Yang dilihat pengguna adalah gambar yang mengulang-ulang
    // dirinya dengan cepat dan tidak bisa dimundurkan.
    //
    // Diperiksa lebih dulu daripada kedua penjaga di bawah, karena keduanya
    // menghitung dari `seg` yang justru sedang salah.
    const di = segments.findIndex((g) => v.currentTime >= g.start - 0.05
                                      && v.currentTime < g.end);
    if (di !== -1 && di !== segIndex) {
      setSegIndex(di);
      return;
    }

    if (v.currentTime >= seg.end - 0.03) {
      const next = segIndex + 1;
      if (next < segments.length) {
        setSegIndex(next);
        v.currentTime = segments[next].start;
      } else {
        v.pause();
        setPlaying(false);
        setSegIndex(0);
        v.currentTime = segments[0].start;
      }
      return;
    }
    // Hanya berlaku bila waktunya di luar SELURUH segmen — kalau ia masih di
    // dalam salah satunya, cabang di atas sudah memindahkan segmen aktifnya.
    if (di === -1 && v.currentTime < seg.start - 0.5) v.currentTime = seg.start;
  };

  /** Menghentikan kartu yang sedang berjalan dan membereskan sisanya. */
  const stopCard = useCallback(() => {
    if (cardTimerRef.current) {
      clearTimeout(cardTimerRef.current);
      cardTimerRef.current = null;
    }
    const a = cardAudioRef.current;
    if (a) { a.pause(); a.currentTime = 0; }
    setCardLeft(null);
  }, []);

  // Ganti klip, ganti judul, ganti suara — kartunya berhenti. Membiarkannya
  // berjalan berarti suara judul klip sebelumnya terus dibacakan di atas klip
  // yang sekarang.
  useEffect(() => stopCard, [stopCard]);
  useEffect(() => { stopCard(); }, [clip?.clip_id, cardSig, stopCard]);

  /**
   * Menjalankan kartu judul, lalu klipnya.
   *
   * Suaranya diambil saat dibutuhkan dan disimpan di klipnya bersama tanda
   * pengenalnya, jadi menekan putar dua kali tidak membuat dua permintaan.
   * Kalau pembuatan suaranya gagal — model belum terpasang, jaringan mati —
   * kartunya tetap menahan layar selama waktunya, tanpa suara. Diam itu jujur;
   * yang tidak jujur adalah melompati kartunya seolah ia tidak ada.
   */
  const runCard = useCallback(async () => {
    const v = videoRef.current;
    if (!v) return;
    v.pause();
    for (const m of secondaries()) m.pause();
    if (segments[0]) v.currentTime = segments[0].start;
    setSegIndex(0);
    setClipTime(0);

    let detik = cardSeconds;
    let url = card?.voice_url;
    if (card?.voice !== false && card?.voice_sig !== cardSig) url = null;

    if (card?.voice !== false && !url && cardText.trim()) {
      setCardBusy(true);
      try {
        const r = await apiPost('/title-voice', {
          text: cardText, rate: card?.rate ?? 1.05, voice_id: card?.voice_id,
        });
        url = r.url;
        detik = Math.max(1.2, Number(r.card_seconds) || detik);
        // Disimpan ke klipnya supaya render, linimasa, dan pratinjau semuanya
        // memakai panjang yang SAMA — panjang bacaan sungguhan, bukan angka
        // bawaan yang kebetulan tertulis di setelan.
        onCardChange?.({ card_seconds: r.card_seconds, voice_url: r.url,
                         voice_sig: cardSig });
      } catch {
        url = null;      // kartunya tetap tampil, hanya tanpa suara
      } finally {
        setCardBusy(false);
      }
    }

    setCardLeft(detik);
    setPlaying(true);

    const a = cardAudioRef.current;
    if (url && a) {
      a.src = url;
      a.currentTime = 0;
      try { await a.play(); } catch { /* peramban menahan; kartunya tetap jalan */ }
    }

    cardTimerRef.current = setTimeout(() => {
      cardTimerRef.current = null;
      setCardLeft(null);
      const vid = videoRef.current;
      if (!vid) return;
      vid.play().catch(() => { /* dibatalkan oleh pause berikutnya */ });
      for (const m of secondaries()) {
        m.play().catch(() => { /* cermin boleh gagal diam-diam */ });
      }
    }, detik * 1000);
  }, [videoRef, segments, cardSeconds, card?.voice, card?.voice_url,
      card?.voice_sig, card?.rate, card?.voice_id, cardText, cardSig,
      onCardChange, secondaries]);

  // --- Komentar pemilik kanal di pratinjau (JOB-2 F1-3..F1-6) ---------------
  // Disimulasikan seperti render: mode "bekukan" menjeda gambar selama
  // komentar (kartu + suaranya), lalu lanjut; mode "timpa" menampilkan kartu
  // dan suara tanpa menjeda. Sebelumnya komentar baru terlihat sesudah render.
  const [komentarTampil, setKomentarTampil] = useState(null);
  const komentarRef = useRef({ sudah: new Set(), beku: false, lalu: 0, timer: null, audio: null });

  const hentikanKomentar = useCallback(() => {
    const st = komentarRef.current;
    if (st.timer) clearTimeout(st.timer);
    st.timer = null;
    st.beku = false;
    if (st.audio) { st.audio.pause(); st.audio = null; }
    setKomentarTampil(null);
  }, []);

  useEffect(() => () => hentikanKomentar(), [hentikanKomentar]);

  // Suara klip mengecil selama sisipan bertanda `redam_utama` berbunyi
  // (reaksi kamera pemilik kanal), dengan rumus yang SAMA dengan render
  // (backend services/render.py rumus_redam: -11 dB, turun 0,18 dtk, naik
  // 0,45 dtk). Sebelumnya peredaman ini hanya ada di hasil render, jadi
  // pratinjau terdengar bertabrakan padahal hasil akhirnya tidak.
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    const DALAM = 0.28, TURUN = 0.18, NAIK = 0.45;
    let puncak = 0;
    for (const l of clip?.media_layers ?? []) {
      if (!l.redam_utama || !((l.volume ?? 1) > 0)) continue;
      const a = Number(l.t) || 0;
      const b = a + (Number(l.dur) || 0);
      const naik = Math.min(1, Math.max(0, (clipTime - (a - TURUN)) / TURUN));
      const turun = Math.min(1, Math.max(0, (b + NAIK - clipTime) / NAIK));
      puncak = Math.max(puncak, naik * turun);
    }
    const gain = 1 - (1 - DALAM) * puncak;
    if (Math.abs(v.volume - gain) > 0.01) v.volume = gain;
  }, [clipTime, clip?.media_layers, videoRef]);

  useEffect(() => {
    const st = komentarRef.current;
    const daftar = clip?.komentar ?? [];
    if (!daftar.length || !constrained) return;
    if (clipTime < st.lalu - 0.5) st.sudah.clear();
    st.lalu = clipTime;
    if (!playing || st.beku || st.timer) return;
    for (const [idx, k] of daftar.entries()) {
      const teks = (k.teks || '').trim();
      if ((!teks && !k.suara) || st.sudah.has(idx)) continue;
      const tk = k.posisi === 'pembuka' ? 0 : k.posisi === 'penutup' ? totalDuration : Number(k.t) || 0;
      const kena = k.posisi === 'pembuka' ? clipTime < 0.4
        : k.posisi === 'penutup' ? clipTime >= totalDuration - 0.25
          : clipTime >= tk && clipTime < tk + 0.6;
      if (!kena) continue;
      st.sudah.add(idx);
      const d = k.suara ? (Number(k.durasi_suara) || 2) + 0.3
        : Math.max(2.5, Math.min(8, teks.length / 14 + 1));
      const tampil = k.tampil_teks ?? !k.suara;
      const bekukan = (k.mode || 'bekukan') === 'bekukan';
      if (k.suara) {
        st.audio = new Audio(`/api/komentar/suara/${k.suara}`);
        st.audio.play().catch(() => {});
      }
      setKomentarTampil({ teks: tampil ? teks : '', posisi: k.posisi, bekukan, suara: !!k.suara });
      const v = videoRef.current;
      if (bekukan && v) {
        st.beku = true;
        v.pause();
        for (const m of secondaries()) m.pause();
      }
      st.timer = setTimeout(() => {
        st.timer = null;
        st.audio = null;
        setKomentarTampil(null);
        if (st.beku) {
          st.beku = false;
          if (k.posisi !== 'penutup' && videoRef.current) {
            videoRef.current.play().catch(() => {});
            for (const m of secondaries()) m.play().catch(() => {});
          }
        }
      }, d * 1000);
      break;
    }
  }, [clipTime, playing, clip?.komentar, constrained, totalDuration, videoRef, secondaries]);

  const toggle = () => {
    const v = videoRef.current;
    if (!v) return;
    // Menekan putar/jeda selama komentar berlangsung menghentikan komentarnya.
    if (komentarRef.current.timer) {
      const sedangBeku = komentarRef.current.beku;
      hentikanKomentar();
      if (sedangBeku) return;
    }
    // Sedang di kartu judul? Menekan putar berarti membatalkannya dan langsung
    // masuk ke klipnya — bukan menjeda sesuatu yang tidak sedang berjalan.
    if (cardLeft !== null) {
      stopCard();
      setPlaying(false);
      return;
    }
    if (playing) {
      v.pause();
      for (const m of secondaries()) m.pause();
    } else if (cardHolds && clipTime < 0.25 && !cardBusy) {
      runCard();
      return;
    } else {
      const seg = segments[segIndex];
      if (constrained && seg && (v.currentTime < seg.start || v.currentTime > seg.end)) {
        v.currentTime = seg.start;
      }
      // play() mengembalikan promise yang ditolak bila pause() menyusul
      // sebelum ia sempat selesai. Itu bukan kegagalan yang perlu ditangani —
      // hanya perlu tidak dibiarkan jadi penolakan promise yang menganggur.
      v.play().catch(() => { /* dibatalkan oleh pause berikutnya */ });
      for (const m of secondaries()) {
        m.play().catch(() => { /* cermin boleh gagal diam-diam */ });
      }
    }
  };

  const restart = () => {
    const v = videoRef.current;
    if (!v || !segments[0]) return;
    stopCard();
    setSegIndex(0);
    v.currentTime = segments[0].start;
    setClipTime(0);
    // Mengulang dari awal berarti dari awal KARTUNYA, bukan dari detik pertama
    // klip: kartu adalah bagian dari yang akan ditonton orang.
    if (cardHolds && !cardBusy) { runCard(); return; }
    v.play().catch(() => { /* dibatalkan oleh pause berikutnya */ });
  };

  const lines = clip?.subtitles ?? [];
  const activeLine = useMemo(() => {
    if (!constrained) return null;
    return lines.find((l) => clipTime >= l.start && clipTime <= l.end) ?? null;
  }, [lines, clipTime, constrained]);
  // Mode animasi "campur": cara masuk tiap baris dihitung untuk SELURUH daftar
  // sekaligus, karena tiap baris bergantung pada animasi baris sebelumnya.
  const animPerBaris = useMemo(
    () => (style?.animation === 'campur' ? peta_animasi_campur(lines, style) : null),
    [lines, style?.animation, style?.tekan]);

  // Saat dijeda dan tidak ada baris yang sedang diucapkan, baris pertama
  // ditampilkan redup. Tanpa ini, mengatur posisi dan ukuran teks hanya bisa
  // dilakukan pada detik-detik acak ketika kebetulan ada yang bicara.
  //
  // Hanya saat dijeda: memunculkannya di sela-sela ucapan selama pemutaran akan
  // membuat baris pertama berkedip terus di tempat yang salah.
  const ghostLine = !activeLine && constrained && !playing ? lines[0] ?? null : null;
  const shownLine = activeLine ?? ghostLine;

  // Subtitle kedua (terjemahan): baris utuh pada waktunya sendiri, gayanya
  // sendiri, tanpa sorotan per kata — sama persis dengan yang dirender.
  const kedua = clip?.subtitle_kedua;
  const barisKedua = useMemo(() => {
    if (!kedua || kedua.aktif === false) return null;
    const l = (kedua.lines ?? []).find((x) => clipTime >= x.start && clipTime < x.end);
    if (!l) return null;
    // Penuturnya dibaca dari subtitle UTAMA saat itu, bukan disimpan di baris
    // terjemahan: deteksi ulang jumlah orang mengubah label subtitle utama,
    // dan terjemahan yang menyimpan label lamanya akan berwarna orang lain.
    const tengah = (l.start + l.end) / 2;
    const asal = (clip?.subtitles ?? []).find((x) => tengah >= x.start && tengah < x.end);
    return { ...l, speaker: asal?.speaker ?? 0 };
  }, [kedua, clipTime, clip?.subtitles]);
  const gayaKedua = useMemo(() => {
    // Bila diminta, warna tiap orang ikut ke terjemahan memakai palet yang
    // SAMA dengan subtitle utama — satu orang, satu warna, di kedua baris.
    // Bukan bawaan: tanpa diminta, warna yang dipilih untuk terjemahan tidak
    // boleh diam-diam tertimpa warna orang pertama.
    const ikut = kedua?.style?.ikut_warna_orang === true
      && style?.per_speaker_colors !== false;
    return {
      font: 'Poppins', size: 72, primary: '#FFE500', uppercase: false, position: 'top',
      margin_v: 260, outline_px: 6, animation: 'fade',
      ...(kedua?.style ?? {}),
      highlight_words: false, aktif: true,
      per_speaker_colors: ikut,
      speaker_colors: ikut ? style?.speaker_colors : undefined,
    };
  }, [kedua?.style, style?.per_speaker_colors, style?.speaker_colors]);

  const activeWordIndex = useMemo(() => {
    const w = activeLine?.words;
    if (!w?.length) return -1;
    // Mode tanpa animasi memang tidak menyorot kata, di sini maupun di ASS.
    const anim = style?.animation ?? 'karaoke_pop';
    if (anim === 'none' || anim === 'block') return -1;
    // Sorotan bertahan sampai kata BERIKUTNYA mulai, bukan sampai kata ini
    // selesai — aturan yang sama dengan yang dipakai berkas ASS, tempat tiap
    // kejadian berakhir tepat saat kejadian berikutnya dimulai. Dengan aturan
    // lama, jeda antar kata (1,6% sampai 5,3% kata pada rekaman uji) membuat
    // sorotan padam sesaat di editor padahal di video ia menyala terus.
    if (clipTime < w[0].s) return -1;
    for (let i = w.length - 1; i >= 0; i -= 1) {
      if (clipTime >= w[i].s) return i;
    }
    return -1;
  }, [activeLine, clipTime, style?.animation]);

  /**
   * Menggeser dan mengubah ukuran subtitle langsung di atas gambar.
   *
   * Nilainya ditulis dalam satuan kanvas 1920 supaya apa yang terlihat di sini
   * benar-benar nilai yang dikirim ke ffmpeg — bukan angka pratinjau yang nanti
   * diterjemahkan lagi.
   */
  // Satu mesin seret untuk dua subtitle: `gaya` dan `ubah` milik subtitle
  // utama (gaya klip) atau subtitle kedua (terjemahan, gayanya sendiri).
  const seret = (gaya, ubah, penanda = '') => (mode) => (e) => {
    if (!ubah || !boxH || !boxW) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    setDragging(penanda + mode);

    const y0 = e.clientY;
    const x0 = e.clientX;
    // Kotak teks pada saat seretan dimulai. Diambil dari elemen induk gagang —
    // yaitu kotak subtitle itu sendiri — karena tingginya bergantung pada
    // berapa baris yang terbentuk, dan itu hanya diketahui setelah dirender.
    const captionRect = e.currentTarget.parentElement?.getBoundingClientRect();
    const startWmX = gaya?.wm_x ?? 92;
    const startWmY = gaya?.wm_y ?? 95;
    const startMargin = gaya?.margin_v ?? 300;
    const startPosX = gaya?.pos_x ?? 50;
    const startSize = gaya?.size ?? 96;
    const startBoxW = gaya?.box_w ?? 84;
    // Letak baris yang sedang diseret, bila ia memang punya letaknya sendiri.
    // Yang belum punya mulai dari tempat ia tampil sekarang, bukan dari nol —
    // kalau tidak, seretan pertama melemparkannya ke pojok kiri atas.
    const startLineX = Number.isFinite(shownLine?.x)
      ? shownLine.x : (gaya?.pos_x ?? 50);
    const startLineY = Number.isFinite(shownLine?.y) ? shownLine.y
      : (gaya?.position === 'top' ? 15 : gaya?.position === 'middle' ? 50 : 85);
    const anchorTop = gaya?.position === 'top';
    const perPx = CANVAS_H / boxH;      // piksel layar -> satuan kanvas

    // Tepi kotak saat seretan dimulai. Menahan salah satu tepi tetap di
    // tempatnya adalah yang membuat gagangnya terasa seperti kotak teks di
    // editor mana pun: menarik tepi kanan memperlebar ke kanan, bukan
    // memekarkan kotak dari tengah ke dua arah sekaligus.
    const left0 = startPosX - startBoxW / 2;
    const right0 = startPosX + startBoxW / 2;
    const MIN_W = 14;

    const onMove = (ev) => {
      const dy = (ev.clientY - y0) * perPx;
      const dx = ((ev.clientX - x0) / boxW) * 100;   // piksel layar -> persen lebar

      if (mode === 'wm-move') {
        // Tanda air digeser dalam PERSEN kedua sumbu, bukan lewat margin:
        // ia tidak berjangkar ke tepi mana pun, jadi tidak ada tepi yang
        // menjadi acuan. Dijepit 1% dari tiap sisi supaya tidak bisa
        // diseret sampai keluar bingkai dan hilang.
        const dyPct = ((ev.clientY - y0) / boxH) * 100;
        ubah({
          wm_x: Math.round(Math.max(1, Math.min(99, startWmX + dx)) * 10) / 10,
          wm_y: Math.round(Math.max(1, Math.min(99, startWmY + dyPct)) * 10) / 10,
        });
        return;
      }

      if (mode === 'baris-move') {
        // Memindahkan BARIS INI SAJA, dalam persen kedua sumbu.
        //
        // Diminta pemiliknya 5 Oktober 2026: "buat agar tiap baris subtitle itu
        // kita dapat pindahkan lokasinya di kanvas agar lebih menarik".
        // Satuannya sama dengan yang dikirim ke ffmpeg (`\pos` pada file ASS),
        // jadi yang terlihat di sini benar-benar yang akan dirender.
        //
        // Dijepit 2% dari tiap tepi: teks yang bisa diseret sampai keluar
        // bingkai hanya menghilang, dan tidak ada cara mengembalikannya selain
        // menebak.
        const dyPct = ((ev.clientY - y0) / boxH) * 100;
        onLinePos?.({
          x: Math.round(Math.max(2, Math.min(98, startLineX + dx)) * 10) / 10,
          y: Math.round(Math.max(2, Math.min(98, startLineY + dyPct)) * 10) / 10,
        });
        return;
      }

      if (mode === 'move') {
        // Dua sumbu sekaligus. Jangkar bawah: menyeret ke bawah mengecilkan
        // margin. Mendatar dibatasi setengah lebar kotak dari tiap tepi supaya
        // teksnya tidak bisa diseret sampai keluar bingkai.
        const half = startBoxW / 2;
        ubah({
          margin_v: Math.round(Math.max(20, Math.min(1700,
            anchorTop ? startMargin + dy : startMargin - dy))),
          pos_x: Math.round(Math.max(half, Math.min(100 - half, startPosX + dx)) * 10) / 10,
        });
        return;
      }

      if (mode === 'width-right') {
        const right = Math.max(left0 + MIN_W, Math.min(100, right0 + dx));
        ubah({
          box_w: Math.round((right - left0) * 10) / 10,
          pos_x: Math.round(((left0 + right) / 2) * 10) / 10,
        });
        return;
      }

      if (mode === 'width-left') {
        const left = Math.min(right0 - MIN_W, Math.max(0, left0 + dx));
        ubah({
          box_w: Math.round((right0 - left) * 10) / 10,
          pos_x: Math.round(((left + right0) / 2) * 10) / 10,
        });
        return;
      }

      if (mode === 'scale' && captionRect) {
        // Skala proporsional dari pojok kanan-bawah, dengan pojok kiri-atas
        // ditahan diam — perilaku yang sama dengan menarik sudut kotak teks di
        // Canva, Figma, atau editor mana pun.
        //
        // Faktornya diukur dari JARAK pointer ke jangkar, bukan dari selisih X
        // atau Y sendiri-sendiri. Mengambil salah satu sumbu saja membuat
        // gerakan diagonal terasa meleset, karena jari bergerak di dua sumbu
        // sekaligus sementara kotaknya hanya menanggapi satu.
        const ax = captionRect.left;
        const ay = captionRect.top;
        const d0 = Math.hypot(x0 - ax, y0 - ay);
        const d1 = Math.hypot(ev.clientX - ax, ev.clientY - ay);
        if (d0 < 8) return;
        const factor = Math.max(0.3, Math.min(3.2, d1 / d0));

        const width = Math.max(MIN_W, Math.min(100, startBoxW * factor));
        const left = Math.max(0, Math.min(100 - width, left0));
        ubah({
          box_w: Math.round(width * 10) / 10,
          pos_x: Math.round((left + width / 2) * 10) / 10,
          size: Math.round(Math.max(36, Math.min(220, startSize * factor))),
        });
        return;
      }

      // mode === 'size': ukuran huruf saja, menyeret ke atas memperbesar.
      ubah({ size: Math.round(Math.max(36, Math.min(220, startSize - dy))) });
    };
    const onUp = () => {
      setDragging(null);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };
  // Baris yang SUDAH punya letaknya sendiri diseret sendiri; sisanya menggeser
  // gaya klip seperti dulu. Jadi perilaku lama tidak berubah sampai sebuah
  // baris benar-benar dilepaskan dari gaya klipnya lewat panel Subtitle.
  const barisPunyaLetak = Boolean(onLinePos)
    && Number.isFinite(shownLine?.x) && Number.isFinite(shownLine?.y);
  const startDrag = seret(style, onStyleChange);
  const startDragKedua = seret(gayaKedua, onKeduaStyleChange, 'kedua-');

  // Bingkai orisinal mengabaikan pilihan rasio: kotaknya harus mengikuti bentuk
  // video sumber, bukan 9:16, atau pratinjaunya berbohong soal hasil akhir.
  const box = useOriginal
    ? RATIO_BOX['16:9']
    : (RATIO_BOX[aspectRatio] ?? RATIO_BOX['9:16']);
  /** Kanvas terbesar berasio `box.r` yang masih muat di ruang yang tersedia. */
  const fit = useMemo(() => {
    if (!well.w || !well.h) return { w: 0, h: 0 };
    const r = box.r ?? 9 / 16;
    const w = Math.min(well.w, well.h * r);
    return { w: Math.round(w), h: Math.round(w / r) };
  }, [well.w, well.h, box.r]);

  const showHook = constrained && clipTime < 3.5 && (clip?.hook_text || '').trim()
    && style?.showHook !== false;

  /**
   * Kartu judul, digambar di pratinjau seperti yang akan dirender.
   *
   * Sebelum ini kartunya hanya ada di setelan dan di berkas hasil — pengguna
   * menyalakannya lalu tidak melihat apa pun berubah, jadi satu-satunya cara
   * mengetahui bentuknya adalah merender. Di sini ia muncul di detik-detik awal
   * klip, dengan teks, ukuran, dan lama yang sama dengan yang dipakai ffmpeg.
   *
   * Untuk mode `freeze` dan `zoom` kartunya berdiri di DEPAN klip, jadi di
   * pratinjau ia menutupi seluruh kanvas dan videonya ditahan — sama seperti
   * bingkai beku yang nanti disambungkan.
   */
  // Mode "klip langsung jalan" memang menumpang di atas klip yang berjalan —
  // di situ kartunya bukan lapisan waktu, dan `cardLeft` tidak dipakai.
  const showCard = constrained && cardOn
    && (cardHolds ? cardLeft !== null : clipTime < cardSeconds);

  // Judul di dalam video: tampil dalam rentang waktunya, dan tidak selama
  // kartu judul menahan layar, karena saat dirender kartu itu berdiri di
  // DEPAN klip, bukan di atasnya.
  const jv = clip?.judul_video;
  const jvTeks = ((jv?.teks || '').trim() || (clip?.title || '').trim());
  const jvMulai = Math.max(0, Number(jv?.mulai || 0));
  const showJudulVideo = constrained && !!jv?.aktif && !!jvTeks
    && !(cardHolds && cardLeft !== null)
    && clipTime >= jvMulai
    && (jv?.durasi == null || clipTime < jvMulai + Number(jv.durasi));

  /**
   * Letak dan ukuran judul, dalam satuan yang SAMA dengan yang dipakai render.
   *
   * Versi sebelumnya menyatakan ukuran hurufnya dalam `vw` — satuan lebar
   * JENDELA PERAMBAN, bukan lebar kotak pratinjau. Karena itu judulnya
   * tergambar besar di kotak kecil dan mendadak "pas" begitu di-layar-penuh-
   * kan: yang berubah bukan judulnya, melainkan kotak di sekelilingnya.
   * Subtitle di berkas ini sudah lama memakai perbandingan terhadap tinggi
   * kotak; kartunya sekarang memakai perbandingan yang sama.
   */
  const cardBoxW = Math.max(20, Math.min(100, Number(card?.box_w ?? 84)));
  const cardBox = {
    w: cardBoxW,
    left: Math.max(0, Math.min(100 - cardBoxW,
      Number(card?.pos_x ?? 50) - cardBoxW / 2)),
    top: Math.max(6, Math.min(94, Number(card?.pos_y ?? 50))),
  };
  const cardStyleSpec = CARD_VARIANTS.find((v) => v.id === (card?.variant || 'garis'))
    ?? CARD_VARIANTS[0];
  const cardTextStyle = {
    display: 'inline-block',
    color: card?.color || '#FFFFFF',
    fontWeight: 900,
    fontFamily: fontStack(style?.font),
    // Tinggi kotak, bukan lebar jendela. Inilah perbaikannya.
    fontSize: `${Math.max(9, (Number(card?.size ?? 104) * boxH) / CANVAS_H)}px`,
    lineHeight: 1.14,
    textTransform: 'uppercase',
    letterSpacing: '0.005em',
    // Gerak masuknya, kembaran dari tag ASS yang dipakai saat render. Dijalankan
    // sekali saat kartunya muncul — elemennya memang baru lahir di situ.
    animation: cardStyleSpec.anim || undefined,
    ...cardStyleSpec.css(card?.shadow || '#000000', boxH / CANVAS_H),
  };

  /**
   * Menyeret garis pembatas wajah/permainan pada susunan Main game.
   *
   * Batasnya SATU angka, `gaming.wajah`, dan dari angka itu kedua bidang
   * dihitung ulang — termasuk potongan sumber bidang wajah, yang rasionya
   * ikut berubah begitu bidangnya berubah tinggi. Karena itu menyeretnya di
   * sini memanggil penyusun yang sama dengan penggeser di panel Bingkai, dan
   * bukan menulis `dst` kedua kotak sendiri: dua jalur yang menghitung susunan
   * yang sama adalah persis cara pratinjau mulai berbeda dari hasil render.
   */
  const gamingWajah = layout?.gaming?.wajah ?? null;
  const startBatasDrag = useCallback((e) => {
    if (!onGamingWajah || !boxH || gamingWajah == null) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture?.(e.pointerId);

    const y0 = e.clientY;
    const awal = gamingWajah;
    setBatasSeret(awal);

    const onMove = (ev) => {
      const dy = ((ev.clientY - y0) / boxH) * 100;
      // Batas yang sama dengan `susunGaming`: di bawah 15% wajahnya tinggal
      // sepotong dahi, di atas 75% permainannya yang tinggal sepotong.
      const nilai = Math.round(Math.max(15, Math.min(75, awal + dy)));
      setBatasSeret(nilai);
      onGamingWajah(nilai);
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      setBatasSeret(null);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  }, [onGamingWajah, boxH, gamingWajah]);

  /**
   * Menggeser dan mengubah ukuran judul langsung di atas gambar.
   *
   * Sengaja memakai perhitungan yang sama persis dengan subtitle: satu
   * kebiasaan tangan untuk dua hal yang terlihat sama di layar. Nilainya
   * ditulis dalam satuan kanvas 1920, yaitu satuan yang dikirim ke ffmpeg —
   * jadi yang terlihat di sini bukan terjemahan dari nilai sebenarnya,
   * melainkan nilai sebenarnya.
   */
  const startCardDrag = useCallback((mode) => (e) => {
    if (!onCardChange || !boxH || !boxW) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    setCardDrag(mode);

    const x0 = e.clientX;
    const y0 = e.clientY;
    const posX0 = Number(card?.pos_x ?? 50);
    const posY0 = Number(card?.pos_y ?? 50);
    const size0 = Number(card?.size ?? 104);
    const boxW0 = cardBoxW;

    const onMove = (ev) => {
      const dx = ((ev.clientX - x0) / boxW) * 100;
      const dy = ((ev.clientY - y0) / boxH) * 100;
      if (mode === 'move') {
        onCardChange({
          pos_x: Math.round(Math.max(boxW0 / 2,
            Math.min(100 - boxW0 / 2, posX0 + dx)) * 10) / 10,
          pos_y: Math.round(Math.max(6, Math.min(94, posY0 + dy)) * 10) / 10,
        });
      } else {
        // Gagang pojok mengubah DUA hal sekaligus, seperti gagang pojok pada
        // subtitle: menyeret ke kanan melebarkan kotak pembungkusnya, ke bawah
        // membesarkan hurufnya. Memisahkannya jadi dua gagang berarti mengubah
        // ukuran judul selalu butuh dua gerakan.
        onCardChange({
          box_w: Math.round(Math.max(20, Math.min(100, boxW0 + dx * 2))),
          size: Math.round(Math.max(28, Math.min(240,
            size0 + (dy / 100) * CANVAS_H * 0.55))),
        });
      }
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      setCardDrag(null);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  }, [onCardChange, boxH, boxW, card?.pos_x, card?.pos_y, card?.size, cardBoxW]);

  // Geometri crop. Lebar video dilebihkan sebesar rasio sumber terhadap crop,
  // lalu digeser; hasilnya jendela crop persis mengisi kotak pratinjau.

  // `transform` HARUS muncul di setiap cabang, termasuk yang tidak memakainya.
  //
  // Loop rAF mode ikut-wajah menulis translateX langsung ke elemen DOM. React
  // membandingkan objek gaya lama dengan yang baru, bukan dengan isi DOM
  // sebenarnya — jadi kalau kedua objek itu sama-sama TIDAK menyebut
  // `transform`, React tidak melihat perubahan apa pun dan geseran terakhir
  // tetap menempel. Bilah kabur lalu tampil melenceng ke kiri, dan baru pulih
  // setelah mampir ke potong-tengah, satu-satunya mode yang kebetulan menyebut
  // `transform` sehingga memaksa React menuliskannya ulang.
  const videoStyle = useReframe
    ? {
      position: 'absolute', top: 0, left: 0, height: `${zTinggiPct}%`, width: `${zoom}%`,
      objectFit: 'cover', willChange: 'transform', background: '#000',
      transform: baseTransform,         // ditimpa tiap frame oleh loop rAF
    }
    : useOriginal
      ? {
        position: 'absolute', inset: 0, width: '100%', height: '100%',
        objectFit: 'contain', background: '#000', transform: baseTransform,
      }
      : useBox
        ? (() => {
          // Kotak persen -> skala + geser. Videonya diperbesar sampai kotaknya
          // sepenuhi kanvas, lalu digeser supaya kotak itu yang terlihat.
          const bw = Math.max(1, Number(boxRect.w) || 100);
          const bh = Math.max(1, Number(boxRect.h) || 100);
          const bx = Number(boxRect.x) || 0;
          const by = Number(boxRect.y) || 0;
          return {
            position: 'absolute',
            left: `${-bx * (100 / bw)}%`, top: `${-by * (100 / bh)}%`,
            width: `${100 * (100 / bw)}%`, height: `${100 * (100 / bh)}%`,
            objectFit: 'cover', background: '#000',
          };
        })()
        : useCenter
        ? {
          position: 'absolute', top: 0, left: '50%', height: '100%', width: 'auto',
          transform: baseTransform, background: '#000',
        }
        : {
          position: 'absolute', top: 0, left: 0, width: '100%', height: '100%',
          objectFit: 'contain', background: 'transparent', transform: baseTransform,
        };

  return (
    <div className="clip-preview">
      {/* Yang di-layar-penuh-kan adalah PEMBUNGKUS, bukan kotak videonya.
          Elemen layar penuh dipaksa selebar dan setinggi layar oleh browser,
          yang akan menghapus rasio 9:16 kotaknya; membungkusnya membuat kotak
          tetap memegang rasionya sendiri dan sekadar dipusatkan. */}
      <div ref={(el) => { stageRef.current = el; wellRef.current = el; }}
           className="clip-preview-stage" style={{
        width: '100%', display: 'flex', justifyContent: 'center', alignItems: 'center',
        ...(fullscreen ? { background: '#000', height: '100%' } : {}),
      }}>
      <div ref={boxRef} className="clip-preview-box" style={{
        position: 'relative', background: '#000',
        aspectRatio: box.aspect,
        overflow: 'hidden', boxShadow: 'var(--shadow-card)',
        touchAction: dragging ? 'none' : 'auto',
        // Ukurannya DIHITUNG dari ruang yang tersedia, bukan diserahkan ke CSS.
        //
        // Dua percobaan sebelumnya gagal, dan keduanya gagal dengan cara yang
        // sama. `width: 100%` dengan plafon `46vh * rasio` mengabaikan tinggi
        // yang benar-benar tersisa di studio berlabuh, jadi bagian bawah kanvas
        // terpotong. Lalu `height: 100%` dengan `width: auto` membiarkan
        // `max-width` menjepit lebarnya sementara tingginya tetap 100% — dan
        // kotaknya jadi gepeng: terukur 166x424, rasio 0,39 untuk kanvas yang
        // seharusnya 0,563, sehingga apa yang dilihat pengguna bukan lagi
        // bentuk video yang akan dirender.
        //
        // Elemen ber-`aspect-ratio` tidak bisa "muat ke dalam kotak" dengan CSS
        // saja: sisi yang ditetapkan selalu menang atas rasionya. Jadi ruangnya
        // diukur dan ukurannya dihitung, sekali per perubahan.
        ...(fullscreen
          ? { height: '100vh', width: 'auto', maxWidth: 'none', borderRadius: 0 }
          : fit.w > 0
            ? { width: `${fit.w}px`, height: `${fit.h}px`, borderRadius: '14px' }
            : { width: '100%', borderRadius: '14px' }),
      }}>
        {src ? (
          <>
            {/* Latar kabur, mencerminkan bilah kabur pada hasil render, dan
                mengisi celah di antara bingkai pada susunan sendiri. */}
            {showBlurBg && (
              <video
                ref={bgRef}
                src={src}
                muted
                playsInline
                aria-hidden="true"
                style={{
                  position: 'absolute', inset: 0, width: '100%', height: '100%',
                  objectFit: 'cover', filter: 'blur(18px)', transform: 'scale(1.12)',
                }}
              />
            )}

            {/* Punch-in (JOB-2 F2-1) ikut terlihat di pratinjau: gambar saja
                yang membesar, subtitle dan sisipan di atasnya tidak, sama
                dengan hasil render. Rumusnya kembar dengan punch.py. */}
            <div style={{ position: 'absolute', inset: 0,
                          transform: `scale(${zoomPunch(clip?.punch_in, clipTime)})`,
                          transformOrigin: '50% 42%' }}>
            {/* Pemutar utama: SATU elemen yang tidak pernah diganti. Di mode
                susunan ia tetap memutar (suara dan jam klip) tapi tidak
                terlihat, gambarnya datang dari cermin di bawah. */}
            <video
              ref={pasangUtama}
              src={src}
              onTimeUpdate={handleTimeUpdate}
              onLoadedMetadata={readAspect}
              onPlay={() => setPlaying(true)}
              onPause={() => setPlaying(false)}
              playsInline
              style={useLayout ? { ...videoStyle, opacity: 0 } : videoStyle}
            />
            {pakaiKanvas && (
              <canvas
                ref={kanvasRef}
                aria-hidden="true"
                style={{ position: 'absolute', inset: 0, width: '100%', height: '100%',
                         display: 'block', pointerEvents: 'none' }} />
            )}
            {/* HITAM HARUS PUNYA KETERANGAN.
                Sampai bingkai pertama benar-benar tergambar, kanvasnya hitam
                pekat — dan hitam tidak bisa dibedakan dari rusak. Pemiliknya
                bertanya persis itu, 1 Oktober 2026: "apakah layar hitam ini
                pertanda bahwa sistem sedang menyiapkan preview, jika iya
                hingga kapan saya harus menunggu... sebaiknya tampilkan saja
                loading bar yang jelas".
                Bilahnya BERJALAN TERUS, tanpa persen: yang ditunggu di sini
                dekoder peramban, yang tidak melaporkan kemajuannya. Bilah
                berpersen yang angkanya dikarang lebih buruk daripada tidak
                ada. */}
            {pakaiKanvas && !kanvasSiap && (
              <div style={{
                position: 'absolute', inset: 0, display: 'flex', gap: '10px',
                flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
                background: 'rgba(0,0,0,.72)', pointerEvents: 'none', padding: '0 14px',
              }}>
                <div style={{ width: 'min(70%, 180px)', height: '4px', borderRadius: '99px',
                              background: 'rgba(255,255,255,.18)', overflow: 'hidden' }}>
                  <div className="pratinjau-merayap" style={{
                    width: '38%', height: '100%', borderRadius: '99px',
                    background: 'var(--reh, #E0473A)' }} />
                </div>
                <div style={{ fontSize: '.72rem', lineHeight: 1.5, textAlign: 'center',
                              color: 'rgba(255,255,255,.82)' }}>
                  {t('pratinjau.menyiapkan_judul')}
                  <div style={{ fontSize: '.66rem', color: 'rgba(255,255,255,.55)' }}>
                    {t('pratinjau.menunggu_bingkai')}
                  </div>
                </div>
              </div>
            )}
            {Array.from({ length: jumlahCermin }, (_, i) => {
              const f = useLayout ? frames[i] : null;
              // Semuanya persen kotak tujuan: tidak ada satu pun angka di sini
              // yang berasal dari pengukuran, jadi tidak ada yang bisa basi
              // ketika kotaknya berubah lebar.
              const geo = f ? coverPercent(f.src, f.dst, sourceAspect, canvasAspect, f.fit) : null;
              const inner = geo
                ? {
                  position: 'absolute',
                  left: `${geo.left}%`, top: `${geo.top}%`,
                  width: `${geo.width}%`, height: `${geo.height}%`,
                  objectFit: 'fill', transform: 'none', background: '#000',
                }
                : {
                  position: 'absolute', inset: 0, width: '100%', height: '100%',
                  objectFit: f?.fit === 'contain' ? 'contain' : 'cover',
                  transform: 'none', background: '#000',
                };
              return (
                // Kunci per URUTAN, bukan per id bingkai: id berganti di tiap
                // potongan, dan kunci yang berganti berarti elemen baru.
                <div key={`cermin-${i}`} style={f ? {
                  position: 'absolute',
                  left: `${f.dst.x}%`, top: `${f.dst.y}%`,
                  width: `${f.dst.w}%`, height: `${f.dst.h}%`,
                  overflow: 'hidden', background: '#000',
                  // Tersembunyi = transparan, BUKAN display:none: Firefox tidak
                  // mendekode video yang tidak dirender, dan cermin seperti itu
                  // tetap hitam ±1 dtk saat akhirnya ditampilkan (terukur).
                } : { position: 'absolute', inset: 0, opacity: 0, pointerEvents: 'none' }}>
                  <video ref={(el) => {
                           extraRefs.current[i] = el;
                           if (el) el.dataset.tampil = f ? '1' : '0';
                           if (f) frameVideoRefs.current[f.id] = { el, geo };
                         }}
                         src={src} muted playsInline preload="auto" aria-hidden="true"
                         style={inner} />
                </div>
              );
            })}
            </div>

            {/* Kotak tujuan yang bisa dipegang. Hanya hidup di tab Bingkai,
                di tab lain ia akan berebut jari dengan kotak subtitle yang
                menempati kanvas yang sama. */}
            {useLayout && frameEditing && onLayoutChange && !fullscreen
              && frames.map((f, i) => {
                const on = f.id === selectedFrameId;
                const ink = frameInk(i);
                const drag = (handle) => (e) => {
                  onSelectFrame?.(f.id);
                  beginRectDrag(e, {
                    boxW, boxH, rect: f.dst, handle,
                    onChange: (dst) => onLayoutChange({
                      ...layout,
                      frames: layout.frames.map((g) => (g.id === f.id ? { ...g, dst } : g)),
                    }),
                  });
                };
                return (
                  <div key={`h-${f.id}`}
                       className={`frame-rect${on ? ' is-on' : ''}`}
                       onPointerDown={drag(null)}
                       style={{
                         left: `${f.dst.x}%`, top: `${f.dst.y}%`,
                         width: `${f.dst.w}%`, height: `${f.dst.h}%`,
                         borderColor: ink, cursor: 'grab', zIndex: on ? 6 : 5,
                       }}>
                    <span className="frame-rect-tag" style={{ background: ink }}>
                      {i + 1}. {f.label}
                    </span>
                    {['nw', 'ne', 'sw', 'se'].map((h) => (
                      <span key={h} className={`frame-grip grip-${h}`}
                            style={{ borderColor: ink }} onPointerDown={drag(h)} />
                    ))}
                  </div>
                );
              })}

            {/* Pembatas wajah/permainan pada Main game.
                Digambar DI ATAS kedua kotak: ia menggerakkan keduanya
                sekaligus, jadi ia yang harus lebih dulu tertangkap jari di
                garis tempat keduanya bertemu. */}
            {/* PEMBATAS INI TIDAK LAGI MENUNGGU TAB BINGKAI DIBUKA.
                Dilaporkan pemiliknya 8 Oktober 2026: "pada bagian preview
                mengapa saya tidak bisa mengatur besar facecam dan gameplay
                sesuai dengan keinginan saya". Pengaturnya memang ada — garis
                tipis di batas kedua bidang — tapi ia hanya digambar saat tab
                Bingkai sedang terbuka, dan di tab mana pun yang lain
                pratinjaunya terlihat seperti tidak bisa disentuh sama sekali.
                Menyeret batas dua bidang tidak bertabrakan dengan pekerjaan
                tab lain, jadi tidak ada alasan menyembunyikannya. */}
            {useLayout && frameMode === 'gaming'
              && onGamingWajah && gamingWajah != null && !fullscreen && (
              <div onPointerDown={startBatasDrag}
                   title={t('pratinjau.seret_batas_game')}
                   style={{
                     position: 'absolute', left: 0, right: 0,
                     top: `${gamingWajah}%`, height: '22px',
                     transform: 'translateY(-11px)', zIndex: 7,
                     cursor: 'ns-resize', display: 'flex',
                     alignItems: 'center', justifyContent: 'center',
                   }}>
                <div style={{
                  position: 'absolute', left: 0, right: 0, top: '11px',
                  height: '2px', background: batasSeret != null
                    ? 'var(--accent-cyan)' : 'rgba(255,255,255,0.75)',
                  boxShadow: '0 0 0 1px rgba(0,0,0,0.55)',
                }} />
                <span style={{
                  position: 'relative', padding: '2px 9px', borderRadius: '99px',
                  fontSize: '0.62rem', fontWeight: 800, fontVariantNumeric: 'tabular-nums',
                  background: 'rgba(0,0,0,0.78)',
                  color: batasSeret != null ? 'var(--accent-cyan)' : '#e2e8f0',
                  whiteSpace: 'nowrap',
                }}>
                  {t('pratinjau.batas_game', {
                    w: Math.round(batasSeret ?? gamingWajah),
                    g: 100 - Math.round(batasSeret ?? gamingWajah),
                  })}
                </span>
              </div>
            )}
          </>
        ) : (
          <div style={{
            width: '100%', height: '100%', display: 'flex', alignItems: 'center',
            justifyContent: 'center', color: 'var(--text-muted)', fontSize: '0.8rem',
            textAlign: 'center', padding: '20px',
          }}>
            {t('pratinjau.tanpa_sumber')}
          </div>
        )}

        {/* Penanda mode bingkai */}
        {constrained && (
          <div style={{
            position: 'absolute', left: '8px', top: '8px', padding: '3px 8px',
            borderRadius: '99px', fontSize: '0.62rem', fontWeight: 800,
            background: 'rgba(0,0,0,0.72)', color: (useReframe || useLayout) ? '#00E5FF' : '#cbd5e1',
            display: 'flex', alignItems: 'center', gap: '5px', pointerEvents: 'none',
          }}>
            {reframeLoading && <Loader2 size={10} className="animate-spin" />}
            {reframeLoading ? (frameMode === 'motion' ? t('pratinjau.lacak_gerak') : t('pratinjau.lacak_wajah'))
              : useLayout ? t('pratinjau.n_bingkai', { n: frames.length })
                : useReframe ? t(frameMode === 'motion' ? 'pratinjau.ikut_gerak_n' : 'pratinjau.ikut_wajah_n',
                  { n: Math.round((reframe.face_coverage ?? 0) * 100) })
                  : frameMode === 'motion' && reframe && !reframe.available ? t('pratinjau.gerak_sedikit')
                  : useOriginal ? t('pratinjau.orisinal')
                    : useBox ? t('bingkai.mode_box')
                      : frameMode === 'gaming' ? t('mode.gaming')
                        : useCenter ? t('mode.center') : t('mode.blur')}
          </div>
        )}

        {dragging && (
          <div style={{
            position: 'absolute', right: '8px', top: '8px', padding: '3px 8px',
            borderRadius: '99px', fontSize: '0.62rem', fontWeight: 800,
            background: 'rgba(0,0,0,0.8)', color: '#00E5FF', pointerEvents: 'none',
            fontVariantNumeric: 'tabular-nums',
          }}>
            {dragging === 'move'
              ? `X ${Math.round(style?.pos_x ?? 50)}% · Y ${style?.margin_v ?? 300}`
              : dragging === 'scale'
                ? `${Math.round(style?.box_w ?? 84)}${t('pratinjau.teks_n', { n: style?.size ?? 96 })}`
                : dragging === 'size'
                  ? t('pratinjau.ukuran_teks', { n: style?.size ?? 96 })
                  : t('pratinjau.lebar_kotak', { n: Math.round(style?.box_w ?? 84) })}
          </div>
        )}

        {showCard && boxH > 0 && (
          <>
            {/* Latar gelap hanya untuk mode yang MENAHAN layar. Di mode "klip
                langsung jalan" gambarnya memang harus terus terlihat. */}
            {cardHolds && (
              <div style={{
                position: 'absolute', inset: 0, zIndex: 2,
                background: 'rgba(0,0,0,0.45)', pointerEvents: 'none',
              }} />
            )}
            <div style={{
              position: 'absolute', zIndex: 3,
              left: `${cardBox.left}%`, width: `${cardBox.w}%`,
              top: `${cardBox.top}%`, transform: 'translateY(-50%)',
              textAlign: 'center',
              pointerEvents: onCardChange ? 'auto' : 'none',
              cursor: onCardChange ? 'move' : 'default',
              outline: cardDrag ? '1px dashed rgba(255,255,255,.55)' : 'none',
              outlineOffset: '5px',
            }}
                 onPointerDown={onCardChange ? startCardDrag('move') : undefined}>
              {!iniTema(card?.variant) && (
              <span key={card?.variant || 'garis'} data-kartu-judul
                    style={cardTextStyle}>{cardText}</span>
              )}
              {onCardChange && !iniTema(card?.variant) && (
                <span
                  onPointerDown={startCardDrag('size')}
                  title={t('judul.seret_ukuran')}
                  style={{
                    position: 'absolute', right: '-7px', bottom: '-7px',
                    width: '15px', height: '15px', borderRadius: '50%',
                    background: 'var(--hl)', border: '2px solid #000',
                    cursor: 'nwse-resize',
                  }} />
              )}
            </div>
          </>
        )}

        {showCard && boxH > 0 && iniTema(card?.variant) && (
          <LapisJudul
            nilai={{
              tema: card.variant, teks: cardText, pos_x: card.pos_x ?? 50,
              pos_y: card.pos_y ?? 50, box_w: card.box_w ?? 84, ukuran: card.size ?? 104,
              aksen: card.aksen,
            }}
            aspek={aspectRatio} boxW={boxW} boxH={boxH} zIndex={3}
            gerak={gerakTema(card.variant)}
            onUbah={onCardChange
              ? ({ ukuran, ...lain }) => onCardChange(
                ukuran != null ? { ...lain, size: ukuran } : lain)
              : null} />
        )}

        {showJudulVideo && boxH > 0 && (
          <LapisJudul
            nilai={{
              tema: jv.tema || 'kartu-putih', teks: jvTeks, pos_x: jv.pos_x ?? 50,
              pos_y: jv.pos_y ?? 14, box_w: jv.box_w ?? 84, ukuran: jv.ukuran ?? 72,
              aksen: jv.aksen,
            }}
            aspek={aspectRatio} boxW={boxW} boxH={boxH} zIndex={3}
            gerak={gerakTema(jv.tema || 'kartu-putih')}
            onUbah={onJudulVideoChange} />
        )}

        {showCard && (
          <div className="tc" style={{
            position: 'absolute', left: '8px', top: '8px', zIndex: 4,
            padding: '3px 7px', borderRadius: '6px', pointerEvents: 'none',
            background: 'rgba(0,0,0,0.72)', color: '#FFE500',
            fontSize: '0.62rem', fontWeight: 700,
          }}>
            {cardBusy
              ? t('pratinjau.suara_judul')
              : t('pratinjau.kartu_judul', { n: (cardLeft ?? cardSeconds).toFixed(1) })}
          </div>
        )}

        {/* Pembacaan judul. Elemen tersembunyi, bukan `new Audio()`: dengan
            elemen di pohon DOM, React membereskannya sendiri saat pratinjau
            dilepas, dan suara judul tidak bisa tertinggal berbunyi setelah
            penggunanya berpindah klip. */}
        <audio ref={cardAudioRef} preload="auto" style={{ display: 'none' }} />

        {/* Tanda air, digambar seperti libass menggambarnya: pojok kanan
            bawah, kecil, setengah tembus pandang. */}
        {constrained && (style?.watermark || '').trim() && (
          <div
            onPointerDown={onStyleChange ? startDrag('wm-move') : undefined}
            title={onStyleChange ? t('pratinjau.seret_tanda_air') : undefined}
            style={{
              position: 'absolute', zIndex: 3,
              // Titik yang disimpan adalah TITIK TENGAH teksnya, sama seperti
              // \pos pada berkas ASS — jadi satu pasang angka cukup untuk
              // menaruhnya di mana pun, termasuk di tengah gambar.
              left: `${style?.wm_x ?? 92}%`, top: `${style?.wm_y ?? 95}%`,
              transform: 'translate(-50%, -50%)',
              whiteSpace: 'nowrap',
              color: hexAlpha(style?.wm_color ?? '#FFFFFF', style?.wm_opacity ?? 0.62),
              fontWeight: 650,
              fontFamily: fontStack((style?.wm_font || '').trim() || style?.font),
              fontSize: `${Math.max(6, (style?.wm_size ?? 34) * (boxH / CANVAS_H)
                * ASS_FONT_RATIO)}px`,
              WebkitTextStroke: `${Math.max(0, (style?.wm_outline ?? 2)
                * (boxH / CANVAS_H) * 1.6)}px rgba(0,0,0,0.5)`,
              paintOrder: 'stroke fill',
              pointerEvents: onStyleChange ? 'auto' : 'none',
              cursor: onStyleChange ? (dragging === 'wm-move' ? 'grabbing' : 'grab') : 'default',
              userSelect: 'none', touchAction: 'none',
            }}>{style.watermark.trim()}</div>
        )}

        {showHook && (
          <div style={{
            position: 'absolute', top: '7%', left: '6%', right: '6%',
            textAlign: 'center', color: '#00E5FF', fontWeight: 900,
            fontFamily: fontStack(style?.font),
            fontSize: 'clamp(0.85rem, 4.2vw, 1.15rem)', lineHeight: 1.15,
            textTransform: 'uppercase', letterSpacing: '0.01em',
            background: 'rgba(0,0,0,0.7)', padding: '8px 10px', borderRadius: '8px',
            pointerEvents: 'none',
          }}>
            {clip.hook_text}
          </div>
        )}

        {constrained && (
          <button onClick={sakelarPanduan}
                  title={panduan ? t('pratinjau.sembunyi_aman')
                                 : t('pratinjau.tunjuk_aman')}
                  aria-label={t('pratinjau.area_aman')}
                  style={{
                    position: 'absolute', right: '44px', bottom: '8px', zIndex: 3,
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    width: '30px', height: '30px', borderRadius: '8px', cursor: 'pointer',
                    background: panduan ? 'rgba(0,229,255,0.24)' : 'rgba(0,0,0,0.66)',
                    border: '1px solid rgba(255,255,255,0.22)',
                    color: panduan ? '#00E5FF' : '#e2e8f0',
                  }}>
            <Frame size={15} />
          </button>
        )}

        {panduan && constrained && <AreaAman />}

        {src && (
          <button onClick={toggleFullscreen}
                  title={fullscreen ? t('pratinjau.keluar_penuh') : t('pratinjau.lihat_penuh')}
                  aria-label={t('pratinjau.layar_penuh')}
                  style={{
                    position: 'absolute', right: '8px', bottom: '8px', zIndex: 3,
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    width: '30px', height: '30px', borderRadius: '8px', cursor: 'pointer',
                    background: 'rgba(0,0,0,0.66)', border: '1px solid rgba(255,255,255,0.22)',
                    color: '#e2e8f0',
                  }}>
            {fullscreen ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </button>
        )}

        {/* Sisipan: di atas bingkai, di bawah subtitle, urutan yang sama
            dengan render. */}
        {constrained && (
          <MediaOverlay layers={clip?.media_layers} clipTime={clipTime}
                        playing={playing} boxW={boxW} boxH={boxH}
                        terpilih={sisipanTerpilih} onRect={onSisipanRect}
                        onPilih={onPilihSisipan} />
        )}

        {clip?.bilah_progres && totalDuration > 0 && (
          <div style={{ position: 'absolute', left: 0, zIndex: 3, pointerEvents: 'none',
                        [clip.bilah_progres === 'atas' ? 'top' : 'bottom']: 0,
                        height: Math.max(3, boxH * 0.006), background: '#F5C400',
                        width: `${Math.min(100, (clipTime / totalDuration) * 100)}%` }} />
        )}

        {komentarTampil && boxH > 0 && (
          <div style={{ position: 'absolute', inset: 0, zIndex: 4, pointerEvents: 'none',
                        display: 'flex', flexDirection: 'column', alignItems: 'center',
                        justifyContent: 'center', gap: 8 }}>
            {komentarTampil.teks && (
              <div style={{ maxWidth: '86%', background: 'rgba(0,0,0,.6)', color: '#fff',
                            fontFamily: '"Archivo Black", sans-serif', textAlign: 'center',
                            fontSize: Math.max(11, boxH * 0.036), lineHeight: 1.35,
                            padding: `${boxH * 0.008}px ${boxH * 0.014}px`, borderRadius: 4 }}>
                {komentarTampil.teks}
              </div>
            )}
            <div style={{ fontSize: 11, color: '#fff', background: 'rgba(14,20,32,.75)',
                          padding: '3px 8px', borderRadius: 99 }}>
              {t('pratinjau.komentar', { posisi: t(`komentar.${komentarTampil.posisi}`) })}
              {komentarTampil.bekukan ? t('pratinjau.ditahan') : ''}
              {komentarTampil.suara ? t('pratinjau.bersuara') : ''}
            </div>
          </div>
        )}

        {/* Saklar subtitle dihormati di pratinjau juga. Pratinjau yang masih
            menampilkan teks setelah subtitle dimatikan adalah pratinjau yang
            berbohong tentang hasilnya, cacat yang lebih buruk daripada
            saklarnya tidak ada. */}
        {barisKedua && boxH > 0 && (
          <CaptionOverlay line={{ ...barisKedua, words: [] }} activeWordIndex={-1}
                          style={gayaKedua} clipTime={clipTime} boxH={boxH}
                          draggable={Boolean(onKeduaStyleChange)}
                          dragging={dragging?.startsWith?.('kedua-') ? dragging.slice(6) : null}
                          onMoveStart={startDragKedua('move')}
                          onSizeStart={startDragKedua('size')}
                          onScaleStart={startDragKedua('scale')}
                          onWidthLeftStart={startDragKedua('width-left')}
                          onWidthRightStart={startDragKedua('width-right')} />
        )}
        {shownLine && boxH > 0 && style?.aktif !== false && (
          <CaptionOverlay line={shownLine} activeWordIndex={activeWordIndex}
                          style={style} clipTime={clipTime} boxH={boxH}
                          animBaris={animPerBaris?.get(shownLine) ?? null}
                          ghost={!activeLine}
                          draggable={Boolean(onStyleChange)}
                          dragging={dragging?.startsWith?.('kedua-') ? null : dragging}
                          onLepasBaris={onLepasBaris}
                          onMoveStart={startDrag(barisPunyaLetak ? 'baris-move' : 'move')}
                          onSizeStart={startDrag('size')}
                          onScaleStart={startDrag('scale')}
                          onWidthLeftStart={startDrag('width-left')}
                          onWidthRightStart={startDrag('width-right')} />
        )}
      </div>
      </div>

      <div className="preview-side">
      <div className="preview-controls">
        {/* Ikon saja, tanpa kata.
            Barisnya duduk di bawah kanvas selebar 160 piksel; dengan kata
            "Putar" saja ia sudah 208 piksel, lebih lebar daripada gambarnya,
            sehingga pelatnya terpaksa melebar dan kembali terlihat sebagai
            kotak yang tidak terisi. Putar dan ulang termasuk segelintir ikon
            yang benar-benar universal. */}
        <button className="btn-secondary preview-btn preview-btn--icon"
                onClick={toggle} disabled={!src}
                aria-label={playing ? t('pratinjau.jeda') : t('pratinjau.putar')}
                title={playing ? t('pratinjau.jeda') : t('pratinjau.putar_judul')}>
          {playing ? <Pause size={13} /> : <Play size={13} />}
        </button>
        <button className="btn-secondary preview-btn preview-btn--icon"
                onClick={restart} disabled={!src}
                title={t('pratinjau.ulang_judul')} aria-label={t('pratinjau.ulang')}>
          <RotateCcw size={13} />
        </button>
        {/* Dua jam berjalan di layar ini sekaligus, dan tanpa nama keduanya
            tidak bisa dibedakan: yang ini menghitung dari awal KLIP, yang di
            bilah transport menghitung dari awal VIDEO. Angka "2,5 dtk" dan
            "00:02:01.8" untuk momen yang sama memang membingungkan sampai
            masing-masing menyebut dirinya menghitung apa. */}
        <span style={{ color: 'var(--text-secondary)', fontVariantNumeric: 'tabular-nums',
                       display: 'inline-flex', alignItems: 'baseline', gap: '5px' }}>
          {constrained
            ? `${clockTime(clipTime)} / ${clockTime(totalDuration)}`
              + (segments.length > 1 ? ` · ${segIndex + 1}/${segments.length}` : '')
            : t('pratinjau.jelajah')}
        </span>
      </div>

      {/* Petunjuk seret, sebagai SATU BARIS.
          Sebelumnya tiga baris penuh di bawah kanvas, 95 piksel terukur, yang
          di ruang berlabuh diambil langsung dari tinggi kanvasnya sendiri.
          Kanvas 9:16 adalah bagian tersempit di layar lanskap; membayar
          seperempat tingginya untuk kalimat yang sudah dibaca sekali dan tidak
          pernah dibaca lagi adalah pertukaran yang salah. Kalimat penuhnya
          pindah ke tooltip, tempat ia tetap ada saat benar-benar dicari. */}
      {/* Petunjuk seret DIHAPUS.
          Dulu di sini ada ikon panah-empat-arah 11 piksel dengan `cursor:
          help`, yang tooltipnya menerangkan subtitle bisa diseret di atas
          gambar. Pemilik aplikasinya sendiri tidak bisa menebak itu apa dan
          mengira ia tombol yang rusak, sebuah petunjuk yang harus ditebak
          lebih dulu bukan petunjuk, ia bagian dari teka-tekinya. Yang
          diterangkannya juga terungkap sendiri: subtitle di pratinjau memang
          langsung bisa ditarik, dan orang menemukannya dengan menariknya. */}
      </div>
    </div>
  );
}

/**
 * Subtitle di pratinjau, mencerminkan gaya yang akan dibakar ke video.
 *
 * Diekspor supaya bisa diuji sendiri: di dalam ClipPreview ia baru muncul
 * setelah ResizeObserver mengisi tinggi kotak, jadi ia tidak pernah ikut
 * ter-render pada uji asap — padahal justru bagian ini yang paling sering
 * berubah.
 *
 * Ukuran, jarak dari tepi, dan tebal garis luar semuanya dihitung dari satuan
 * kanvas 1920 yang sama dengan file ASS, jadi yang terlihat di sini benar-benar
 * proporsi hasil akhirnya — bukan perkiraan berbasis lebar layar.
 */
// Aksara Jepang/Mandarin: kata-katanya tidak dipisah spasi.
// Jarak antar kata sebagai pecahan ukuran huruf. Cermin dari `JARAK_KATA` di
// backend/app/services/subtitles.py: kalau yang satu berubah, yang lain ikut.
// Ini nilai BAWAAN; gaya boleh menimpanya lewat `jarak_kata`.
export const JARAK_KATA = 0.46;
export const JARAK_KATA_MIN = 0.12;
export const JARAK_KATA_MAKS = 0.90;

/** Jarak antar kata yang berlaku untuk sebuah gaya, sudah dijepit ke batasnya. */
export function jarakKata(style) {
  const n = Number(style?.jarak_kata);
  if (!Number.isFinite(n)) return JARAK_KATA;
  return Math.max(JARAK_KATA_MIN, Math.min(JARAK_KATA_MAKS, n));
}

const CJK = /[\u3000-\u303f\u3040-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]/;
// Aksara yang tidak punya huruf besar-kecil: Jepang, Korea, Mandarin, Arab.
// Cermin dari `TANPA_KAPITAL` di backend/app/services/subtitles.py. Menyalakan
// HURUF KAPITAL di sana tidak mengubah satu pun huruf, jadi pratinjau yang
// tetap menampilkannya berbohong tentang lebar barisnya.
const TANPA_KAPITAL = /[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\u0600-\u06ff]/;
function berjarak(kiri, kanan) {
  const a = (kiri || '').trim();
  const b = (kanan || '').trim();
  if (!a || !b) return false;
  // Cermin dari services/teks.py: spasi hilang hanya bila KEDUA sisinya CJK.
  return !(CJK.test(a[a.length - 1]) && CJK.test(b[0]));
}

export function CaptionOverlay({
  line, activeWordIndex, style, clipTime, boxH, ghost,
  // Animasi masuk baris ini bila berbeda dari gaya klip (mode campur).
  animBaris = null,
  draggable, dragging, onMoveStart, onSizeStart, onScaleStart,
  onWidthLeftStart, onWidthRightStart,
  // Melepaskan baris ini dari gaya klip, atau mengembalikannya. Null berarti
  // pilihan itu tidak berlaku di sini (pratinjau di luar Studio).
  onLepasBaris = null,
}) {
  const t = useT();
  const [hover, setHover] = useState(false);
  // Baris tanpa waktu per kata — subtitle kedua (terjemahan) — tetap dipecah
  // per kata di sini, bukan digambar sebagai satu potong teks. Sebabnya jarak
  // antar kata: yang satu potong memakai spasi bawaan font (Poppins 0,19 em),
  // sedangkan hasil render melebarkannya sampai JARAK_KATA. Dipecah, keduanya
  // memakai jarak yang sama persis.
  // Kata kasar ditutup di sini juga, dengan daftar dan aturan yang SAMA dengan
  // penggambar subtitle di server (lihat lib/sensor.js). Pratinjau yang
  // menampilkan kata utuh sementara hasil rendernya menyensor adalah kebohongan
  // yang baru ketahuan sesudah merender sepuluh menit.
  const words = React.useMemo(() => (
    line.words?.length
      ? line.words.map((w) => (
        w?.w && sensorTeks(w.w) !== w.w ? { ...w, w: sensorTeks(w.w) } : w))
      : sensorTeks(String(line.text ?? '')).split(/\s+/).filter(Boolean).map((w) => ({ w }))
  ), [line.words, line.text]);
  const anim = style?.animation ?? 'karaoke_pop';
  const uppercase = style?.uppercase !== false
    && !TANPA_KAPITAL.test(words.map((w) => w.w).join(''));
  const scale = boxH / CANVAS_H;

  // Warna per penutur. Penutur pertama memakai warna teks utama, sehingga video
  // satu narasumber tampil persis seperti sebelum fitur ini ada.
  // Diindeks langsung: palette[0] milik orang pertama. Versi sebelumnya
  // melewati indeks 0 dan memaksa orang pertama memakai `primary`, sehingga
  // warnanya tidak bisa disetel sendiri.
  // Palet ditambal dari daftar bawaan, bukan dibiarkan jatuh ke warna dasar.
  // Gaya tersimpan bisa berasal dari versi lama yang cuma punya tiga warna,
  // dan tanpa tambalan orang keempat ke atas jadi putih di sini sementara
  // hasil render memberinya warna — atau sebaliknya. Satu aturan, dua tempat.
  const palette = padPalette(style?.speaker_colors);
  const sp = line.speaker || 0;
  // Mode "satu warna untuk seluruh klip" dihormati DI SINI juga, bukan hanya
  // saat render. Kalau tidak, mematikannya mengubah video tapi tidak mengubah
  // pratinjau — dan pratinjau yang tidak sama dengan hasilnya adalah cacat
  // yang lebih buruk daripada fitur yang tidak ada.
  const speakerColor = style?.per_speaker_colors === false
    ? (style?.primary ?? '#FFFFFF')
    : (palette[sp] ?? style?.primary ?? '#FFFFFF');

  const age = clipTime - line.start;
  const animMasuk = animBaris ?? anim;
  const entry = ghost || animMasuk === 'none' ? {} : lineEntryStyle(animMasuk, age);
  // Kata penting (backend services/kata_tekan.py): warna dan ukurannya
  // sendiri. Ukuran lewat font-size, bukan transform, karena `\fscx` libass
  // ikut melebarkan barisnya — transform tidak, dan pembungkusan baris di
  // pratinjau akan berbeda dari video.
  const tekanAktif = style?.tekan !== false;
  const tekanWarna = style?.tekan_warna ?? '#3DFF7A';
  const tekanSkala = Math.max(100, Math.min(130, Number(style?.tekan_skala) || 115));

  // Kalibrasi ke libass, dan ini bukan angka hiasan.
  //
  // `size` adalah Fontsize di berkas ASS, dan libass TIDAK memperlakukannya
  // seperti font-size CSS: ia memuatkan ascender+descender font ke dalam angka
  // itu, sedangkan CSS memakainya sebagai tinggi em. Diukur dengan merender
  // "GIMANA" ke bingkai 1080x1920 polos pada empat ukuran, tinggi kapitalnya
  // 25, 37, 50, dan 75 piksel untuk Fontsize 48, 72, 96, dan 144 — lurus,
  // dengan kemiringan 0,521. Pratinjau memakai 0,756 dari angka yang sama.
  //
  // Akibatnya terlihat persis seperti yang dikeluhkan: subtitle di editor 1,45x
  // lebih besar daripada di hasil render, jadi barisnya pun terbungkus di
  // tempat yang berbeda — "GIMANA YA, BANG?" dua baris di layar, satu baris di
  // video. Pratinjau yang berbohong tentang ukuran adalah pratinjau yang
  // membuat setiap penyetelan ukuran dan posisi harus diulang setelah render.
  //
  // Yang disamakan adalah pratinjau ke libass, bukan sebaliknya: hasil render
  // adalah produknya, dan mengubah sisi itu akan mengubah semua video yang
  // sudah pernah dibuat.
  const fontPx = Math.max(9, (style?.size ?? 96) * scale * ASS_FONT_RATIO);
  const marginPx = (style?.margin_v ?? 300) * scale;
  // Garis luar libass diukur dari tepi glyph ke luar; -webkit-text-stroke
  // digambar di tengah garis, jadi setengahnya jatuh ke dalam huruf. Faktor 1.6
  // mengembalikan tebal yang terlihat setara.
  const strokePx = Math.max(0.8, (style?.outline_px ?? 7) * scale * 1.6);
  const anchorTop = style?.position === 'top';
  const anchorMiddle = style?.position === 'middle';

  // LETAK BEBAS PER BARIS.
  //
  // Baris yang punya `x`/`y` sendiri (persen kanvas) ditaruh di situ, dan
  // mengabaikan alignment serta margin gaya klipnya. Cermin dari `pos_tag` di
  // backend/app/services/subtitles.py, yang mengeluarkan `\an5\pos(x,y)`:
  // jangkarnya PUSAT teks, jadi (50, 50) selalu berarti tengah layar apa pun
  // panjang kalimatnya.
  const bebas = Number.isFinite(line?.x) && Number.isFinite(line?.y);
  const place = bebas
    ? { top: `${line.y}%` }
    : anchorMiddle
      ? { top: '50%' } : anchorTop ? { top: `${marginPx}px` } : { bottom: `${marginPx}px` };

  // Penempatan mendatar memakai satuan yang sama dengan MarginL/MarginR pada
  // file ASS: titik tengah kotak dan lebarnya, keduanya dalam persen lebar
  // kanvas. Jadi apa yang terlihat di sini benar-benar nilai yang dikirim.
  const boxWidth = style?.box_w ?? 84;
  const posX = bebas ? line.x : (style?.pos_x ?? 50);
  // Posisi tengah dan animasi masuk sama-sama memakai `transform`, jadi
  // keduanya digabung — bukan saling menimpa, yang membuat baris melompat ke
  // bawah tiap kali animasi menyala.
  // Kemiringan baris: Angle ASS positif = berlawanan jarum jam, CSS kebalikannya.
  const sudut = Number(style?.kemiringan) || 0;
  const transform = [(anchorMiddle || bebas) ? 'translateY(-50%)' : '',
                     entry.transform || '',
                     sudut ? `rotate(${-sudut}deg)` : ''].filter(Boolean).join(' ');

  // Sorotan per kata adalah saklarnya SENDIRI, terpisah dari animasi masuk.
  // Gaya bersih berpelat memakai animasi masuk tanpa sorotan; tanpa pemisahan
  // ini kedua hal itu tidak bisa dipilih sendiri-sendiri.
  // Cermin dari `_normalkan` di backend: gaya lama menyatakan sorotan lewat
  // nama animasinya, gaya baru menyatakannya sendiri. Keduanya harus sampai
  // pada jawaban yang sama, kalau tidak pratinjau berbohong tentang hasilnya.
  const modeSorot = style?.sorot ?? (
    style?.highlight_words === false || anim === 'none' || anim === 'block'
      ? 'mati'
      : anim === 'karaoke_pop' ? 'pop' : 'warna');
  const sorot = modeSorot !== 'mati';
  const warnaKotak = style?.kotak_warna ?? '#FFE500';
  const warnaKotakTeks = style?.kotak_teks ?? '#101010';

  // "Ketik": kata yang belum diucapkan belum ada di layar sama sekali.
  const tampil = anim === 'typewriter' && activeWordIndex >= 0
    ? words.slice(0, activeWordIndex + 1)
    : words;

  // Pelat tembus pandang, padanan BorderStyle 3 di libass. Empuknya diberikan
  // dalam satuan ASS, jadi diskalakan sama seperti ukuran huruf.
  const pelat = style?.bg
    ? {
        display: 'inline-block',
        background: hexAlpha(style.bg_color ?? '#000000', style.bg_opacity ?? 0.55),
        padding: `${(style.bg_pad ?? 14) * scale * 0.45}px ${(style.bg_pad ?? 14) * scale}px`,
        boxDecorationBreak: 'clone',
        WebkitBoxDecorationBreak: 'clone',
      }
    : { display: 'inline' };

  /* PILIHANNYA DI TEMPAT PERBUATANNYA.
     Tombol "beri letak sendiri" sudah ada sejak 5 Oktober 2026 — di daftar
     baris panel Subtitle, yang harus digulir jauh ke bawah untuk dilihat.
     Pemiliknya tidak menemukannya: ia mencoba langsung menyeret di kanvas,
     seluruh baris ikut pindah, dan kesimpulannya "belum ada pemisah".
     Kesimpulan itu wajar — sebuah pilihan yang tidak terlihat di tempat orang
     mengambil keputusan sama saja dengan tidak ada.
     Jadi chip ini duduk di kotak subtitlenya sendiri, menyebut apa yang akan
     dipindahkan oleh seretan berikutnya, dan menggantinya dengan satu klik. */
  const chip = draggable && onLepasBaris && (hover || dragging) ? (
    <button
      type="button"
      onPointerDown={(e) => { e.stopPropagation(); }}
      onClick={(e) => { e.stopPropagation(); onLepasBaris(!bebas); }}
      title={bebas
        ? t('pratinjau.baris_bebas')
        : t('pratinjau.baris_lepas')}
      style={{
        position: 'absolute', left: '50%', transform: 'translate(-50%, -130%)',
        top: 0, whiteSpace: 'nowrap', cursor: 'pointer',
        font: '700 10px/1 Inter, system-ui, sans-serif', letterSpacing: '.04em',
        padding: '5px 9px', borderRadius: '99px',
        border: '1px solid rgba(255,255,255,.35)',
        background: bebas ? 'rgba(0,229,255,.92)' : 'rgba(17,17,17,.82)',
        color: bebas ? '#06202a' : '#fff',
      }}>
      {bebas ? t('pratinjau.baris_ini') : t('pratinjau.semua_baris')}
    </button>
  ) : null;

  return (
    <div
      onPointerDown={draggable ? onMoveStart : undefined}
      onPointerEnter={() => setHover(true)}
      onPointerLeave={() => setHover(false)}
      style={{
        position: 'absolute',
        left: `${posX - boxWidth / 2}%`, width: `${boxWidth}%`,
        ...place,
        textAlign: 'center',
        pointerEvents: draggable ? 'auto' : 'none',
        cursor: draggable ? (dragging === 'move' ? 'grabbing' : 'grab') : 'default',
        fontFamily: fontStack(style?.font),
        fontWeight: 800, lineHeight: 1.16, letterSpacing: '0.005em',
        // libass memakai WrapStyle 0, yang MENYEIMBANGKAN panjang baris alih-alih
        // sekadar memotong saat penuh. Tanpa ini, baris yang sama pecah di kata
        // yang berbeda: "YANG GUA EE TEMUKAN / ITU" di layar, "YANG GUA EE /
        // TEMUKAN ITU" di video. Ukurannya sudah sama — yang tersisa tinggal
        // aturan pemotongannya.
        textWrap: 'balance',
        fontSize: `${fontPx}px`,
        // Garis luar sungguhan, bukan tumpukan text-shadow. Empat bayangan
        // bergeser satu piksel menghasilkan tepi bergerigi pada teks besar —
        // itulah "pixel-pixel" yang terlihat di pratinjau, dan tidak pernah ada
        // di hasil render karena libass memang menggambar garis luar sungguhan.
        // BorderStyle 3 di libass menghilangkan garis luar huruf. Kalau
        // pratinjau tetap menggambarnya, gaya berpelat akan terlihat berbeda
        // di editor dan di video.
        WebkitTextStroke: style?.bg ? 'none' : `${strokePx}px ${style?.garis_warna || '#000'}`,
        paintOrder: 'stroke fill',
        textShadow: style?.bg ? 'none' : bayanganTeks(style, scale, fontPx),
        fontStyle: style?.miring ? 'italic' : 'normal',
        ...(style?.spasi_huruf ? { letterSpacing: `${(style.spasi_huruf * scale).toFixed(2)}px` } : {}),
        textTransform: uppercase ? 'uppercase' : 'none',
        opacity: ghost ? 0.45 : 1,
        // Kotak batas ditampilkan saat disentuh. Tanpa melihat kotaknya, tidak
        // ada cara tahu bahwa lebarnya bisa diubah — dan lebar itulah yang
        // menentukan di kata keberapa barisnya dibungkus.
        outline: dragging || hover ? '1px dashed rgba(0,229,255,0.8)' : 'none',
        outlineOffset: '5px',
        ...entry,
        ...(transform ? { transform } : {}),
      }}
    >
      {chip}
      {/* Pelat digambar sebagai latar SPAN, bukan latar kotak luarnya: kotak
          luar selebar `box_w` sementara pelatnya harus sepanjang teksnya saja.
          Sama seperti BorderStyle 3 di libass, yang juga memeluk barisnya. */}
      <span style={pelat}>
        {tampil.map((w, i) => {
          const active = sorot && i === activeWordIndex;
          const penting = tekanAktif && Boolean(w?.tekan);
          return (
            <span key={i} style={{
              ...gayaKata(active, modeSorot, {
                highlight: style?.highlight ?? '#FFE500',
                dasar: speakerColor,
                kotak: warnaKotak,
                kotakTeks: warnaKotakTeks,
              }),
              ...(penting ? gayaTekan(active, modeSorot, tekanWarna, tekanSkala, {
                highlight: style?.highlight ?? '#FFE500', kotakTeks: warnaKotakTeks,
              }) : {}),
              // Jarak antar kata. Angkanya SAMA dengan `JARAK_KATA` di backend
              // (services/subtitles.py), yang melebarkan spasi tiap font
              // sampai lebar ini — jadi pratinjau dan hasil render sepakat
              // walau spasi bawaan tiap font berbeda dua kali lipat.
              //
              // Tanpa jarak sama sekali antarhuruf Jepang/Mandarin, sama
              // seperti render (backend services/teks.py).
              marginRight: i === tampil.length - 1 || !berjarak(w.w, tampil[i + 1]?.w)
                ? 0 : `${jarakKata(style)}em`,
              display: 'inline-block',
              transition: 'transform 90ms ease, color 60ms linear',
            }}>{w.w}</span>
          );
        })}
      </span>

      {draggable && (
        <>
          {/* Gagang tepi: mengubah LEBAR kotak, tepi seberangnya diam.
              Gagang sudut: mengubah UKURAN HURUF. Dua hal berbeda yang
              sebelumnya ditumpuk pada satu bulatan, sehingga menyempitkan
              subtitle sama sekali tidak bisa dilakukan. */}
          <Handle side="left" active={dragging === 'width-left'} visible={hover || !!dragging}
                  onPointerDown={onWidthLeftStart} />
          <Handle side="right" active={dragging === 'width-right'} visible={hover || !!dragging}
                  onPointerDown={onWidthRightStart} />
          {/* Pojok kanan-bawah: menskalakan kotak DAN hurufnya bersama-sama,
              dengan pojok kiri-atas ditahan diam. Gagang tepi mengubah satu
              dimensi; gagang sudut mengubah keseluruhan proporsinya. */}
          <span
            onPointerDown={onScaleStart ?? onSizeStart}
            title={t('pratinjau.tarik_skala')}
            style={{
              position: 'absolute', right: '-15px', bottom: '-15px',
              width: '19px', height: '19px', borderRadius: '50%',
              background: 'var(--accent-cyan, #00E5FF)', border: '2px solid #06121a',
              cursor: 'nwse-resize', boxShadow: '0 1px 5px rgba(0,0,0,0.6)',
              WebkitTextStroke: '0',
              opacity: dragging === 'scale' ? 1 : (hover || dragging ? 0.9 : 0.55),
              transition: 'opacity 120ms',
            }}
          />
        </>
      )}
    </div>
  );
}

/**
 * Batas yang tertutup antarmuka TikTok, Reels, dan Shorts.
 *
 * Angka-angkanya diambil dari petunjuk tata letak ketiga aplikasi, lalu
 * disatukan menjadi SATU batas terburuk — subtitle yang aman di sini aman di
 * ketiganya, dan itu yang dibutuhkan orang yang mengunggah klip yang sama ke
 * tiga tempat. Bagian kanan tertutup deretan tombol suka/komentar/bagikan,
 * bagian bawah oleh nama akun dan keterangannya, bagian atas oleh tombol
 * pencarian dan kamera.
 */
const AMAN = { atas: 8, bawah: 20, kanan: 13, kiri: 5 };

function AreaAman() {
  const t = useT();
  const garis = '1px dashed rgba(255,80,80,0.75)';
  const label = {
    position: 'absolute', fontSize: '0.58rem', fontWeight: 800, letterSpacing: '0.04em',
    color: 'rgba(255,140,140,0.95)', background: 'rgba(0,0,0,0.55)',
    padding: '1px 5px', borderRadius: '4px', textTransform: 'uppercase',
  };
  return (
    <div aria-hidden style={{ position: 'absolute', inset: 0, zIndex: 4, pointerEvents: 'none' }}>
      <div style={{
        position: 'absolute', top: `${AMAN.atas}%`, bottom: `${AMAN.bawah}%`,
        left: `${AMAN.kiri}%`, right: `${AMAN.kanan}%`,
        border: garis, borderRadius: '2px',
      }} />
      {/* Yang di luar kotak diredupkan, supaya terbaca sebagai "jangan di
          sini", bukan sebagai hiasan. */}
      <div style={{ position: 'absolute', inset: 0, background: 'rgba(0,0,0,0.30)',
                    clipPath: `polygon(0 0, 100% 0, 100% 100%, 0 100%, 0 0,
                      ${AMAN.kiri}% ${AMAN.atas}%, ${100 - AMAN.kanan}% ${AMAN.atas}%,
                      ${100 - AMAN.kanan}% ${100 - AMAN.bawah}%, ${AMAN.kiri}% ${100 - AMAN.bawah}%,
                      ${AMAN.kiri}% ${AMAN.atas}%)` }} />
      <span style={{ ...label, bottom: `${AMAN.bawah}%`, left: `${AMAN.kiri}%`,
                     transform: 'translateY(100%)' }}>
        {t('pratinjau.aman_bawah')}
      </span>
      <span style={{ ...label, top: '38%', right: 0, transform: 'rotate(90deg) translate(0, 0)',
                     transformOrigin: 'right center' }}>
        {t('pratinjau.aman_kanan')}
      </span>
    </div>
  );
}


/** Gagang tepi kiri/kanan untuk melebarkan dan menyempitkan kotak teks. */
function Handle({ side, active, visible, onPointerDown }) {
  const t = useT();
  return (
    <span
      onPointerDown={onPointerDown}
      title={t(side === 'left' ? 'pratinjau.lebar_kiri' : 'pratinjau.lebar_kanan')}
      style={{
        position: 'absolute', top: '50%', transform: 'translateY(-50%)',
        [side]: '-11px',
        width: '9px', height: '34px', borderRadius: '5px',
        background: active ? 'var(--accent-cyan, #00E5FF)' : 'rgba(0,229,255,0.85)',
        border: '2px solid #06121a', cursor: 'ew-resize',
        boxShadow: '0 1px 5px rgba(0,0,0,0.6)', WebkitTextStroke: '0',
        opacity: active ? 1 : (visible ? 0.9 : 0),
        transition: 'opacity 120ms',
      }}
    />
  );
}

/**
 * Tampilan satu kata menurut mode sorotnya.
 *
 * Cermin dari `_tag_sorot` di backend. Yang digambar di sini harus sama dengan
 * yang dibakar ffmpeg, karena inilah satu-satunya tempat pengguna memilih
 * gayanya — pratinjau yang berbeda dari hasil berarti setiap pilihan dibuat
 * dengan informasi yang keliru.
 */
export function gayaKata(aktif, mode, warna) {
  if (!aktif) return { color: warna.dasar };
  const pop = { transform: 'scale(1.09)' };
  if (mode === 'pop') return { color: warna.highlight, ...pop };
  if (mode === 'garis_bawah') {
    return { color: warna.highlight, textDecoration: 'underline',
             textDecorationThickness: '0.09em', textUnderlineOffset: '0.12em' };
  }
  if (mode === 'glow') {
    // `\blur` pada garis luar berwarna di ASS; di CSS padanannya beberapa
    // lapis text-shadow dengan warna yang sama.
    const g = warna.highlight;
    return { color: g,
             textShadow: `0 0 4px ${g}, 0 0 10px ${g}, 0 0 20px ${g}` };
  }
  if (mode === 'kotak' || mode === 'kotak_pop') {
    return {
      color: warna.kotakTeks,
      background: warna.kotak,
      // Kotak sedikit lebih lebar daripada hurufnya, sama seperti empuk pelat
      // di ASS.
      //
      // TANPA `margin` di sini, dan itu bukan kelalaian. Pemanggil memasang
      // `marginRight` untuk jarak antar kata, dan React menerapkan gaya sebaris
      // properti demi properti: begitu objek yang sama memuat `margin` (ringkas)
      // DAN `marginRight` (tunggal), urutan penerapannya berubah saat gaya
      // diperbarui, dan yang ringkas menghapus jarak yang baru saja dipasang.
      // Akibatnya cuma terlihat pada mode kotak, dan cuma saat sorotan
      // berpindah: kata-katanya menempel jadi satu. Dilaporkan dua kali.
      padding: '0.02em 0.12em',
      WebkitTextStroke: '0',
      ...(mode === 'kotak_pop' ? pop : {}),
    };
  }
  return { color: warna.highlight };
}


/**
 * Tambahan gaya untuk kata penting. Cermin dari `_tag_tekan` di backend.
 *
 * Diam: warna kata penting, ukurannya sendiri. Diucapkan: tetap ikut mode
 * sorotnya (kotak memakai warna huruf kotak, garis bawah memakai warna sorot),
 * pada ukuran kata penting — pantulan biasa kembali ke 100% dan akan
 * mengecilkan kata penting tepat saat ia diucapkan.
 */
export function gayaTekan(aktif, mode, warna, skala, lain) {
  const ukuran = { fontSize: `${skala}%` };
  if (!aktif) return { color: warna, ...ukuran };
  if (mode === 'kotak' || mode === 'kotak_pop') return { color: lain.kotakTeks, ...ukuran };
  if (mode === 'garis_bawah') return { color: lain.highlight, ...ukuran };
  return { color: warna, ...ukuran };
}

// Kembaran VARIASI_ANIMASI dan animasi_campur di backend services/subtitles.py.
// Urutan, rumus indeks, dan aturan "tidak kembar dengan baris sebelumnya"
// harus sama persis, kalau tidak pratinjau menunjukkan animasi yang berbeda
// dari video.
export const VARIASI_ANIMASI = ['pop_in', 'slide_up', 'geser_kiri', 'geser_kanan'];

export function animasiCampur(mulai, animSebelumnya, menonjol) {
  if (menonjol) return 'pantul';
  let i = Math.round(Number(mulai) * 10) % VARIASI_ANIMASI.length;
  if (VARIASI_ANIMASI[i] === animSebelumnya) i = (i + 1) % VARIASI_ANIMASI.length;
  return VARIASI_ANIMASI[i];
}

/** Peta baris -> animasi masuknya, untuk seluruh daftar baris sekaligus. */
export function peta_animasi_campur(lines, style) {
  const peta = new Map();
  const tekan = style?.tekan !== false;
  const urut = (lines ?? [])
    .filter((l) => l && l.start != null && l.end != null)
    .slice()
    .sort((a, b) => a.start - b.start);
  let sebelum = null;
  for (const l of urut) {
    sebelum = animasiCampur(l.start, sebelum, tekan && (l.words ?? []).some((w) => w?.tekan));
    peta.set(l, sebelum);
  }
  return peta;
}


/** Animasi masuk per baris. Durasinya sengaja pendek supaya tidak mengganggu. */
function lineEntryStyle(anim, age) {
  const d = 0.26;
  if (age < 0 || age > d) return {};
  const p = Math.min(1, Math.max(0, age / d));
  const ease = 1 - (1 - p) * (1 - p);
  if (anim === 'fade') return { opacity: ease };
  if (anim === 'slide_up') {
    return { opacity: ease, transform: `translateY(${(1 - ease) * 18}px)` };
  }
  if (anim === 'pop_in') {
    return { opacity: ease, transform: `scale(${0.86 + 0.14 * ease})` };
  }
  if (anim === 'pantul') {
    // Melewati ukuran aslinya lalu kembali — lewatan itu yang membuatnya
    // terbaca sebagai pantulan, bukan sebagai zoom biasa.
    const s = p < 0.55 ? 0.72 + (1.12 - 0.72) * (p / 0.55)
      : 1.12 - 0.12 * ((p - 0.55) / 0.45);
    return { opacity: Math.min(1, ease * 1.6), transform: `scale(${s})` };
  }
  if (anim === 'putar') {
    return { opacity: ease,
             transform: `rotate(${(1 - ease) * -13}deg) scale(${0.88 + 0.12 * ease})` };
  }
  if (anim === 'blur_masuk') {
    return { opacity: ease, filter: `blur(${(1 - ease) * 7}px)` };
  }
  if (anim === 'geser_kiri') {
    return { opacity: ease, transform: `translateX(${(1 - ease) * -46}px)` };
  }
  if (anim === 'geser_kanan') {
    return { opacity: ease, transform: `translateX(${(1 - ease) * 46}px)` };
  }
  if (anim === 'getar') {
    const sudut = [-5, 4, -2.5, 0][Math.min(3, Math.floor(p * 4))];
    return { transform: `rotate(${sudut}deg)` };
  }
  return {};
}
