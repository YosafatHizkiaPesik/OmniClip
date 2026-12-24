"""
Sampul klip: bingkai paling kuat dari klip jadi, diberi teks besar.

Editor yang menyunting tangan tidak memakai bingkai pertama sebagai sampul.
Mereka menggulir klipnya, berhenti di wajah yang sedang tertawa atau kaget,
lalu menulis tiga sampai enam kata besar di atasnya. Bingkai pertama hampir
selalu yang paling lemah: orangnya baru membuka mulut, dan di klip OmniClip
bingkai itu juga tertutup teks hook.

Modul ini meniru langkah itu, sebagai USULAN:
  1. Membaca klip JADI (bukan sumbernya), jadi pembingkaian 9:16, punch-in,
     dan filternya sudah persis seperti yang ditonton orang.
  2. Menilai satu bingkai tiap LANGKAH detik dari tujuh tanda yang bisa diukur
     tanpa model besar: ketajaman, cahaya, wajah, kekerasan suara, tawa atau
     sorak di dekatnya, ada tidaknya subtitle yang terbakar, dan perpindahan
     adegan (yang hampir selalu kabur).
  3. Mengusulkan tiga bingkai yang saling berjauhan, masing-masing dengan
     alasannya, lalu menggambar teks sampul di sisi yang TIDAK berisi wajah.

Pengguna memilih satu, atau mengganti teksnya dan menggambar ulang tanpa
menilai ulang bingkainya. Yang dipilih disimpan di samping klipnya sebagai
`<nama>.sampul.jpg`, supaya ikut ke mana pun berkasnya disalin dan siap diunggah
tangan ke YouTube, TikTok, atau Instagram.

Tidak ada yang diputuskan diam-diam: tanpa pilihan pengguna, tidak ada sampul.
"""

from __future__ import annotations

import logging
import math
import re
import subprocess
from pathlib import Path
from typing import Optional

from .proses import jalankan, lepas, popen

log = logging.getLogger("omniclip.sampul")

# Jarak antar bingkai yang dinilai. Seperempat detik cukup rapat untuk menangkap
# ekspresi yang singkat (tawa memuncak ±0,5 dtk), dan klip 60 detik berarti 240
# bingkai kecil yang dibaca dalam satu proses ffmpeg.
LANGKAH = 0.25
# Klip panjang tidak dinilai lebih dari sekian bingkai; langkahnya yang melebar.
MAKS_SAMPEL = 480
# Lebar bingkai penilaian. Ketajaman dan wajah sudah terbaca jelas di sini, dan
# bingkai 9:16 selebar 270 px hanya 389 KB.
LEBAR_NILAI = 270
# Bingkai di tepi klip tidak diusulkan: di awal orangnya baru mulai, di akhir
# gambarnya sering sudah memudar atau terpotong.
TEPI_AWAL = 0.6
TEPI_AKHIR = 0.5
# Teks hook tergambar di atas klip selama 3,5 dtk plus pudar 0,35 dtk
# (subtitles.HookSpec). Bingkai di situ sudah membawa teks lain.
LAMA_HOOK = 3.85

JUMLAH_USULAN = 3

# Bobot tiap tanda. Wajah paling berat: sampul tanpa wajah hampir selalu kalah
# di beranda Shorts. Reaksi (tawa, sorak, kaget) di urutan berikutnya karena
# itulah momen yang dicari orang; suara keras saja bisa berarti musik.
BOBOT = {
    "tajam": 0.20,
    "cahaya": 0.10,
    "wajah": 0.25,
    "suara": 0.15,
    "reaksi": 0.18,
    "bersih": 0.12,
}
# Perpindahan adegan: bingkai di sekitarnya hampir selalu kabur atau setengah
# gambar lama, jadi nilainya dipotong keras, tidak dibuang (klip satu bidikan
# panjang tidak punya pilihan lain).
DENDA_TRANSISI = 0.3
DENDA_HOOK = 0.6

# Teks sampul: pendek. Sampul dibaca dalam sepersekian detik di beranda.
MAKS_KATA = 7
MAKS_HURUF = 60

FONT_SAMPUL = "Anton"
WARNA_TEKS = "#FFFFFF"
WARNA_TEKAN = "#FFD400"


# --- Penilaian ----------------------------------------------------------------

def _klip01(x: float) -> float:
    return 0.0 if x != x else max(0.0, min(1.0, float(x)))


def _median(nilai: list[float]) -> float:
    if not nilai:
        return 0.0
    s = sorted(nilai)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2.0


def _persentil(nilai: list[float], q: float) -> float:
    if not nilai:
        return 0.0
    s = sorted(nilai)
    i = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[i]


def baris_aktif(subtitles: Optional[list[dict]], t: float) -> bool:
    """Ada baris subtitle yang sedang tergambar di detik ini."""
    for l in subtitles or []:
        try:
            if float(l.get("start", 0)) - 0.05 <= t <= float(l.get("end", 0)) + 0.05:
                if str(l.get("text") or "").strip():
                    return True
        except (TypeError, ValueError):
            continue
    return False


def reaksi_di(peristiwa: Optional[list[dict]], t: float) -> Optional[str]:
    """Jenis reaksi (tawa, sorak, teriak, kejut) yang meliputi detik ini."""
    for p in peristiwa or []:
        try:
            if float(p["mulai"]) - 0.3 <= t <= float(p["akhir"]) + 0.5:
                return str(p.get("jenis") or "")
        except (KeyError, TypeError, ValueError):
            continue
    return None


def energi_di(energi: Optional[list[float]], t: float, langkah: float = 0.05) -> Optional[float]:
    """Kekerasan terbesar di sekitar detik ini (0,3 dtk sebelum, 0,2 sesudah)."""
    if not energi:
        return None
    a = max(0, int((t - 0.3) / langkah))
    b = min(len(energi), int((t + 0.2) / langkah) + 1)
    if a >= b:
        return None
    return max(energi[a:b])


def nilai_sampel(sampel: list[dict], *, durasi: float,
                 subtitles: Optional[list[dict]] = None,
                 energi: Optional[list[float]] = None,
                 peristiwa: Optional[list[dict]] = None,
                 ada_hook: bool = False) -> list[dict]:
    """
    Skor tiap bingkai dari ciri-cirinya.

    `sampel`: [{t, tajam, terang, kontras, beda, wajah?, wajah_y?}] dari
    `baca_bingkai`. Ketajaman dan kekerasan suara dinilai TERHADAP klip itu
    sendiri, bukan ambang mutlak: kamera ponsel dan kamera studio punya angka
    yang berbeda jauh, dan yang dicari adalah bingkai terbaik di klip ini.
    """
    if not sampel:
        return []
    med_tajam = _median([s["tajam"] for s in sampel]) or 1.0
    med_beda = _median([s["beda"] for s in sampel])
    ambang_transisi = max(12.0, med_beda * 3.0)
    bersuara = [e for e in (energi or []) if e > -60]
    med_e = _median(bersuara)
    # Persentil 98, bukan 95: ledakan tawa satu detik di klip 60 detik hanya
    # 1,7% waktunya, dan persentil 95 tidak pernah menyentuhnya.
    atas_e = _persentil(bersuara, 0.98)

    hasil = []
    for i, s in enumerate(sampel):
        t = float(s["t"])
        if t < TEPI_AWAL or t > durasi - TEPI_AKHIR:
            continue
        komp = {
            "tajam": _klip01(s["tajam"] / (med_tajam * 1.5)),
            "cahaya": _klip01(1.0 - abs(float(s["terang"]) - 125.0) / 110.0)
            * 0.5 + _klip01(float(s["kontras"]) / 55.0) * 0.5,
            "wajah": 0.0,
            "suara": 0.0,
            "reaksi": 0.0,
            "bersih": 0.0 if baris_aktif(subtitles, t) else 1.0,
        }
        lebar = s.get("wajah")
        if lebar:
            komp["wajah"] = 0.5 + 0.5 * _klip01(float(lebar) / 0.35)
        e = energi_di(energi, t)
        if e is not None and atas_e > med_e:
            komp["suara"] = _klip01((e - med_e) / (atas_e - med_e))
        jenis = reaksi_di(peristiwa, t)
        if jenis:
            komp["reaksi"] = 0.5 if jenis == "teriak" else 1.0

        skor = sum(BOBOT[k] * v for k, v in komp.items())
        beda_sekitar = max(
            float(s["beda"]),
            float(sampel[i + 1]["beda"]) if i + 1 < len(sampel) else 0.0,
        )
        transisi = beda_sekitar > ambang_transisi
        if transisi:
            skor *= DENDA_TRANSISI
        if ada_hook and t < LAMA_HOOK:
            skor *= DENDA_HOOK

        alasan = []
        if komp["wajah"] >= 0.75:
            alasan.append("wajah")
        if jenis in ("tawa", "sorak"):
            alasan.append("tawa")
        elif jenis in ("kejut", "teriak"):
            alasan.append("kaget")
        if komp["suara"] >= 0.7:
            alasan.append("suara")
        if komp["tajam"] >= 0.8 and not transisi:
            alasan.append("tajam")
        if komp["bersih"]:
            alasan.append("bersih")
        hasil.append({"t": round(t, 2), "skor": round(skor, 4), "alasan": alasan,
                      "wajah_y": s.get("wajah_y"), "komponen": komp})
    return hasil


def pilih(dinilai: list[dict], durasi: float, n: int = JUMLAH_USULAN) -> list[dict]:
    """
    `n` bingkai terbaik yang saling berjauhan, urut skor.

    Tiga usulan yang berjarak setengah detik adalah satu usulan yang diulang
    tiga kali. Jaraknya 12% durasi, paling sedikit dua detik.
    """
    jarak = max(2.0, durasi * 0.12)
    out: list[dict] = []
    for c in sorted(dinilai, key=lambda c: (-c["skor"], c["t"])):
        if all(abs(c["t"] - o["t"]) >= jarak for o in out):
            out.append(c)
        if len(out) >= n:
            break
    return out


# --- Membaca klip -------------------------------------------------------------

def _ukuran(path: Path) -> tuple[int, int, float]:
    from .media import probe
    info = probe(path)
    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    dur = float(info.get("duration") or 0.0)
    return w, h, dur


def _detektor(sw: int, sh: int):
    """YuNet bila modelnya ada. Tanpa model, sampul tetap dinilai tanpa wajah."""
    try:
        import cv2

        from .reframe import DETECT_NMS, MODEL_PATH
        if not MODEL_PATH.is_file():
            return None
        return cv2.FaceDetectorYN.create(str(MODEL_PATH), "", (sw, sh), 0.7, DETECT_NMS, 5000)
    except Exception as e:                       # noqa: BLE001
        log.info("Detektor wajah sampul tidak tersedia: %s", str(e)[:160])
        return None


def baca_bingkai(path: Path, durasi: float, w: int, h: int) -> list[dict]:
    """Ciri tiap bingkai, satu proses ffmpeg untuk seluruh klip."""
    import cv2
    import numpy as np

    langkah = max(LANGKAH, durasi / MAKS_SAMPEL)
    sw = LEBAR_NILAI
    sh = max(2, int(round(sw * h / max(1, w) / 2)) * 2)
    det = _detektor(sw, sh)
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error",
           "-i", str(path), "-an",
           "-vf", f"fps=1/{langkah:.4f}:round=near,scale={sw}:{sh}",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    ukuran = sw * sh * 3
    proc = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    sampel: list[dict] = []
    kecil_lalu = None
    try:
        i = 0
        while True:
            buf = proc.stdout.read(ukuran)
            if not buf or len(buf) < ukuran:
                break
            frame = np.frombuffer(buf, dtype=np.uint8).reshape((sh, sw, 3))
            abu = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            kecil = cv2.resize(abu, (68, max(2, int(68 * sh / sw)))).astype(np.int16)
            beda = 0.0 if kecil_lalu is None else float(np.mean(np.abs(kecil - kecil_lalu)))
            kecil_lalu = kecil
            s = {"t": i * langkah, "tajam": float(cv2.Laplacian(abu, cv2.CV_64F).var()),
                 "terang": float(abu.mean()), "kontras": float(abu.std()), "beda": beda}
            if det is not None:
                try:
                    _, faces = det.detect(frame)
                except Exception:                 # noqa: BLE001
                    faces = None
                if faces is not None and len(faces):
                    besar = max(faces, key=lambda f: f[2] * f[3])
                    s["wajah"] = round(float(besar[2]) / sw, 3)
                    s["wajah_y"] = round(float(besar[1] + besar[3] / 2) / sh, 3)
            sampel.append(s)
            i += 1
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if proc.stdout:
            proc.stdout.close()
        lepas(proc)
    return sampel


def _dengar(path: Path, durasi: float) -> tuple[Optional[list[float]], Optional[list[dict]]]:
    """Kekerasan suara per 50 ms dan peristiwa tawa/sorak, bila bisa dibaca."""
    seg = [{"start": 0.0, "end": durasi}]
    energi = peristiwa = None
    try:
        from .sutradara import _energi_klip
        energi = _energi_klip(path, seg)
    except Exception as e:                       # noqa: BLE001
        log.info("Energi suara sampul tidak terbaca: %s", str(e)[:160])
    try:
        from . import peristiwa_suara
        skor = peristiwa_suara.skor_klip(path, seg)
        if skor:
            peristiwa = peristiwa_suara.peristiwa(skor)
    except Exception as e:                       # noqa: BLE001
        log.info("Tawa untuk sampul tidak terdengar: %s", str(e)[:160])
    return energi, peristiwa


def cari_momen(path: Path, meta: Optional[dict] = None, n: int = JUMLAH_USULAN) -> list[dict]:
    """Bingkai terkuat klip jadi: [{t, skor, alasan, wajah_y}]."""
    meta = meta or {}
    w, h, dur = _ukuran(path)
    durasi = float(meta.get("duration") or dur or 0.0)
    if durasi <= TEPI_AWAL + TEPI_AKHIR or w <= 0 or h <= 0:
        return []
    sampel = baca_bingkai(path, durasi, w, h)
    energi, peristiwa = _dengar(path, durasi)
    dinilai = nilai_sampel(sampel, durasi=durasi, subtitles=meta.get("subtitles"),
                           energi=energi, peristiwa=peristiwa,
                           ada_hook=bool(str(meta.get("hook_text") or "").strip()))
    return [{k: c[k] for k in ("t", "skor", "alasan", "wajah_y")}
            for c in pilih(dinilai, durasi, n)]


# --- Teks dan gambar sampul ---------------------------------------------------

_TAGAR = re.compile(r"(?:^|\s)#\S+")


def teks_sampul(meta: Optional[dict], teks: Optional[str] = None) -> str:
    """
    Teks yang digambar: suntingan pengguna, lalu hook, lalu judul klip.

    Dipendekkan sampai MAKS_KATA kata tanpa elipsis. Teks yang terpotong masih
    bisa dibaca sebagai kalimat pendek; "..." di sampul terbaca sebagai teks
    yang tidak muat.
    """
    if teks is not None:
        mentah = str(teks)
    else:
        meta = meta or {}
        mentah = str(meta.get("hook_text") or "").strip() or str(meta.get("title") or "")
    mentah = _TAGAR.sub(" ", mentah)
    kata = mentah.split()
    if len(kata) > MAKS_KATA:
        kata = kata[:MAKS_KATA]
    hasil = " ".join(kata).strip()
    while len(hasil) > MAKS_HURUF and " " in hasil:
        hasil = hasil.rsplit(" ", 1)[0]
    return hasil[:MAKS_HURUF]


_SATUAN = {"ribu", "rb", "juta", "jt", "miliar", "triliun", "persen", "%", "kg", "km",
           "tahun", "hari", "jam", "menit", "detik", "kali"}
_ANGKA = re.compile(r"^[\d.,]+[%kKmMbB]?$")


def kata_sorot(teks: str) -> list[int]:
    """
    Indeks kata yang diwarnai lain, memakai penilai kata penting subtitle.

    Angka dan satuannya diwarnai bersama: "10 JUTA" dibaca sebagai satu hal,
    dan hanya salah satunya yang kuning terlihat seperti salah ketik.
    """
    from .kata_tekan import skor
    kata = teks.split()
    if len(kata) < 3:
        return []
    terbaik, nilai = None, 0.0
    for i in range(len(kata)):
        s, _ = skor(kata, i)
        if s > nilai:
            terbaik, nilai = i, s
    if terbaik is None or nilai < 2.0:
        return []
    pilih = {terbaik}
    bersih = [k.strip(".,!?\"'").lower() for k in kata]
    if bersih[terbaik] in _SATUAN and terbaik > 0 and _ANGKA.match(bersih[terbaik - 1]):
        pilih.add(terbaik - 1)
    elif _ANGKA.match(bersih[terbaik]) and terbaik + 1 < len(kata) and bersih[terbaik + 1] in _SATUAN:
        pilih.add(terbaik + 1)
    return sorted(pilih)


def letak_teks(wajah_y: Optional[float]) -> str:
    """'atas' atau 'bawah': sisi yang tidak menutupi wajah."""
    if wajah_y is None:
        return "atas"
    return "bawah" if wajah_y < 0.5 else "atas"


def susun_ass(teks: str, w: int, h: int, letak: str) -> str:
    """ASS satu baris peristiwa: teks besar bergaris tebal di sepertiga atas/bawah."""
    from .subtitles import escape_ass, hex_to_ass

    ukuran = max(28, int(round(h * 0.072)))
    garis = max(3, int(round(ukuran * 0.09)))
    bayang = max(2, int(round(ukuran * 0.05)))
    # Bawah: di atas bilah tombol dan judul yang ditumpangkan aplikasi Shorts,
    # yang menutupi kira-kira 18% bawah layar.
    align, margin_v = (8, int(h * 0.11)) if letak == "atas" else (2, int(h * 0.2))
    margin_lr = int(w * 0.07)
    i_sorot = set(kata_sorot(teks))
    putih, kuning = hex_to_ass(WARNA_TEKS), hex_to_ass(WARNA_TEKAN)
    bagian = []
    for i, k in enumerate(teks.upper().split()):
        k = escape_ass(k)
        bagian.append(f"{{\\c{kuning}}}{k}{{\\c{putih}}}" if i in i_sorot else k)
    isi = " ".join(bagian)
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sampul,{FONT_SAMPUL},{ukuran},{putih},&H000000FF,&H00000000,&H90000000,0,0,0,0,100,100,1,0,1,{garis},{bayang},{align},{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:10.00,Sampul,,0,0,0,,{isi}
"""


def gambar(path: Path, t: float, teks: str, keluar: Path, *,
           wajah_y: Optional[float] = None) -> Path:
    """
    Satu berkas JPG: bingkai detik `t` dengan teks sampul.

    Kontras dan warna dinaikkan sedikit: sampul ditonton sebagai gambar kecil
    di beranda, dan bingkai video yang dipandang diam terlihat lebih pudar
    daripada saat bergerak. JPG mutu 3 untuk bingkai 1080x1920 kira-kira
    300-600 KB, jauh di bawah batas sampul YouTube 2 MB.
    """
    from ..config import FONTS_DIR
    from .paths import ffpath

    w, h, _ = _ukuran(path)
    saring = ["eq=contrast=1.07:saturation=1.15", "unsharp=5:5:0.6"]
    ass = None
    if teks.strip() and w > 0 and h > 0:
        ass = keluar.with_suffix(".ass")
        ass.write_text(susun_ass(teks, w, h, letak_teks(wajah_y)), encoding="utf-8")
        f = f"ass=filename='{ffpath(ass)}'"
        if FONTS_DIR.is_dir():
            f += f":fontsdir='{ffpath(FONTS_DIR)}'"
        saring.append(f)
    sementara = keluar.with_name(keluar.stem + ".tmp.jpg")
    try:
        jalankan(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
                  "-ss", f"{max(0.0, t):.3f}", "-i", str(path), "-frames:v", "1",
                  "-vf", ",".join(saring), "-q:v", "3", str(sementara)], timeout=120)
        if not sementara.is_file() or sementara.stat().st_size == 0:
            raise RuntimeError("ffmpeg tidak menghasilkan gambar")
        sementara.replace(keluar)
    finally:
        if ass is not None:
            ass.unlink(missing_ok=True)
        sementara.unlink(missing_ok=True)
    return keluar


# --- Berkas di samping klip ---------------------------------------------------

def nama_usulan(klip: Path, n: int) -> Path:
    return klip.with_name(f"{klip.stem}.sampul-{n}.jpg")


def nama_terpilih(klip: Path) -> Path:
    return klip.with_name(f"{klip.stem}.sampul.jpg")


def buang_usulan(klip: Path) -> None:
    for p in klip.parent.glob(f"{klip.stem}.sampul-*.jpg"):
        try:
            p.unlink()
        except OSError:
            pass


def usulkan(klip: Path, meta: Optional[dict], *, teks: Optional[str] = None,
            waktu: Optional[list[dict]] = None) -> dict:
    """
    Menulis usulan sampul di samping klip.

    `waktu` berisi usulan sebelumnya ([{t, wajah_y?, alasan?}]): bila ada,
    bingkainya dipakai lagi dan hanya teksnya yang digambar ulang. Mengganti
    satu kata di sampul tidak perlu menilai ulang 240 bingkai.
    """
    tulisan = teks_sampul(meta, teks)
    if waktu:
        momen = []
        for m in waktu[:JUMLAH_USULAN]:
            try:
                tt = float(m["t"])
            except (KeyError, TypeError, ValueError):
                continue
            if not math.isfinite(tt) or tt < 0:
                continue
            wy = m.get("wajah_y")
            momen.append({"t": round(tt, 2),
                          "wajah_y": float(wy) if isinstance(wy, (int, float)) else None,
                          "alasan": [a for a in (m.get("alasan") or []) if isinstance(a, str)][:6],
                          "skor": m.get("skor")})
    else:
        momen = cari_momen(klip, meta)
    buang_usulan(klip)
    hasil = []
    for i, m in enumerate(momen, start=1):
        keluar = nama_usulan(klip, i)
        try:
            gambar(klip, m["t"], tulisan, keluar, wajah_y=m.get("wajah_y"))
        except Exception as e:                   # noqa: BLE001
            log.warning("Sampul %s detik %.2f gagal: %s", klip.name, m["t"], str(e)[:200])
            continue
        hasil.append({**m, "n": i, "berkas": keluar.name,
                      "letak": letak_teks(m.get("wajah_y"))})
    return {"teks": tulisan, "usulan": hasil}
