"""
Menaruh efek suara dari pustaka pengguna di momen-momen klip, otomatis.

Diminta pemiliknya 22 Desember 2026: klip yang "ada sound effect yang menarik
seperti di klip klip orang yang biasa edit manual". Editor manusia menaruh
whoosh saat gambar membesar atau berpindah, "ding" pada kata yang
ditekankan, rekaman tawa sesudah punchline, dan dentum pada teriakan. Semua
momen itu sudah dikenali OmniClip di tempat lain — yang belum ada hanyalah
langkah menaruh suaranya.

**Suaranya milik pengguna, bukan bawaan.** Pustaka efek bawaan dihapus 30
September 2026 sesudah dua kali ditolak pemiliknya (lihat catatan EFEK di
services/aset.py): yang dipakai pembuat klip Indonesia adalah potongan papan
suara yang mereka pilih sendiri. Karena itu modul ini tidak membawa satu pun
suara. Ia memilih dari efek yang sudah ada di pustaka pengguna, menurut PERAN
tiap efek (`aset.PERAN`), dan menyebut peran mana yang belum punya suara
supaya Studio bisa memintanya.

**Hasilnya usulan.** Keluarannya sisipan suara biasa bertanda
`asal: "otomatis"` beserta alasannya, sama seperti usulan sutradara: tampil
di daftar Sisipan dan linimasa, dan bisa dihapus satu per satu.

Aturan penempatannya sederhana dan sengaja hemat. Efek yang terlalu rapat
membuat klip terdengar murahan, bukan "disunting":

- paling banyak satu efek tiap JARAK_MIN detik, dan satu tiap PER_DETIK detik
  klip secara keseluruhan;
- bila dua momen berebut tempat, yang menang adalah yang paling kuat
  (kaget > tawa > transisi > penekanan > pembuka);
- dua momen berurutan tidak memakai berkas yang sama bila ada pilihan lain.
"""

from __future__ import annotations

from typing import Optional

# Jarak minimum antar dua efek, detik.
JARAK_MIN = 2.5
# Kepadatan: paling banyak satu efek tiap sekian detik klip (dibulatkan ke atas).
PER_DETIK = 5.0

# Prioritas jenis momen, lebih besar menang.
PRIORITAS = {"kaget": 5, "tawa": 4, "transisi": 3, "penekanan": 2, "pembuka": 1}

# Peran efek yang dipakai tiap jenis momen. Pembuka memakai whoosh yang sama
# dengan transisi: masuknya klip memang sebuah perpindahan.
PERAN_UNTUK = {"kaget": "kaget", "tawa": "tawa", "transisi": "transisi",
               "penekanan": "penekanan", "pembuka": "transisi"}

# Lama maksimum dan kekerasan tiap peran. Rekaman tawa papan suara sering
# delapan detik atau lebih; yang dipakai hanya kepalanya, dengan ekor memudar.
DURASI_MAKS = {"transisi": 1.2, "penekanan": 0.8, "tawa": 2.6, "kaget": 2.0}
VOLUME = {"transisi": 0.55, "penekanan": 0.6, "tawa": 0.5, "kaget": 0.75}
PUDAR_KELUAR = {"transisi": 0.1, "penekanan": 0.05, "tawa": 0.6, "kaget": 0.3}

# Whoosh terdengar paling keras di ekornya, jadi ia dimulai sebelum titik
# perpindahannya supaya puncaknya jatuh tepat di situ.
MENDAHULUI_TRANSISI = 0.25


def _alasan(jenis: str, t: float, catatan: str = "") -> str:
    waktu = f"{t:.1f}".replace(".", ",")
    teks = {
        "kaget": f"Efek kaget pada lonjakan suara di detik {waktu}",
        "tawa": f"Efek tawa sesudah tawa di detik {waktu}",
        "transisi": f"Whoosh saat gambar berpindah di detik {waktu}",
        "penekanan": f"Efek penekanan pada kata penting di detik {waktu}",
        "pembuka": "Whoosh di awal klip",
    }[jenis]
    return f"{teks}: {catatan}" if catatan else teks


def momen_dari(*, punch: Optional[list] = None, peristiwa: Optional[list] = None,
               kunci_bingkai: Optional[list] = None, subtitles: Optional[list] = None,
               durasi: float = 0.0, pembuka: bool = True) -> list[dict]:
    """
    Mengumpulkan momen kandidat dari bukti yang sudah dihitung modul lain.

    Semua waktu dalam waktu KLIP. `punch` dari services/punch.py ({t}),
    `peristiwa` dari services/peristiwa_suara.py ({t, jenis: tawa/sorak/
    teriak}) atau momen.py ({t, jenis: kejut/...}), `kunci_bingkai` dari
    lajur Bingkai ({t, mode}), `subtitles` baris klip dengan kata bertanda
    `tekan`.
    """
    momen: list[dict] = []
    if pembuka and durasi > 3.0:
        momen.append({"t": 0.0, "jenis": "pembuka"})
    for p in punch or []:
        try:
            momen.append({"t": float(p["t"]), "jenis": "transisi", "catatan": "gambar membesar"})
        except (KeyError, TypeError, ValueError):
            continue
    sebelum = None
    for k in sorted(kunci_bingkai or [], key=lambda x: float(x.get("t") or 0.0)):
        try:
            t = float(k.get("t") or 0.0)
        except (TypeError, ValueError):
            continue
        mode = k.get("mode")
        # Kunci pertama di detik nol bukan perpindahan, hanya bingkai awal.
        if t > 0.3 and mode != sebelum:
            momen.append({"t": t, "jenis": "transisi", "catatan": "bingkai berganti"})
        sebelum = mode
    for e in peristiwa or []:
        try:
            t = float(e["t"])
        except (KeyError, TypeError, ValueError):
            continue
        j = str(e.get("jenis") or "")
        if j in ("tawa", "sorak"):
            momen.append({"t": t, "jenis": "tawa"})
        elif j in ("teriak", "kejut", "kaget"):
            momen.append({"t": t, "jenis": "kaget"})
    for line in subtitles or []:
        for w in line.get("words") or []:
            if w.get("tekan"):
                try:
                    momen.append({"t": float(w["s"]), "jenis": "penekanan",
                                  "catatan": f"\"{str(w.get('w') or '').strip()}\""})
                except (KeyError, TypeError, ValueError):
                    pass
    return [m for m in momen if 0.0 <= m["t"] < durasi - 0.3]


def pustaka_per_peran(aset: list[dict]) -> dict[str, list[dict]]:
    """Efek suara pengguna dikelompokkan per peran (yang tanpa peran dibuang)."""
    from .aset import PERAN
    keluar: dict[str, list[dict]] = {p: [] for p in PERAN}
    for a in aset or []:
        if a.get("jenis") != "audio" or float(a.get("durasi") or 0.0) <= 0.05:
            continue
        # Musik latar bukan efek, berapa pun perannya.
        if a.get("kategori") == "musik":
            continue
        p = a.get("peran")
        if p in keluar:
            keluar[p].append(a)
    return keluar


def usulkan(momen: list[dict], pustaka: dict[str, list[dict]], durasi: float) -> dict:
    """
    Sisipan suara yang diusulkan, beserta peran yang tidak punya efek.

    {"layers": [...], "peran_kosong": [...], "dilewati": n}. `dilewati`
    menghitung momen yang kalah berebut tempat atau melewati batas kepadatan,
    supaya Studio bisa jujur: "12 momen ditemukan, 5 diberi efek".
    """
    perlu = sorted({PERAN_UNTUK[m["jenis"]] for m in momen if m.get("jenis") in PERAN_UNTUK})
    peran_kosong = [p for p in perlu if not pustaka.get(p)]

    bisa = [m for m in momen if pustaka.get(PERAN_UNTUK.get(m.get("jenis"), ""))]
    kuota = max(1, int(-(-max(0.0, durasi) // PER_DETIK))) if durasi > 0 else 0
    # Rakus menurut prioritas, lalu waktu: yang lebih kuat lebih dulu mengambil
    # tempat, dan momen yang terlalu dekat dengan yang sudah terpilih gugur.
    terpilih: list[dict] = []
    for m in sorted(bisa, key=lambda x: (-PRIORITAS[x["jenis"]], x["t"])):
        if len(terpilih) >= kuota:
            break
        if any(abs(m["t"] - x["t"]) < JARAK_MIN for x in terpilih):
            continue
        terpilih.append(m)
    terpilih.sort(key=lambda x: x["t"])

    layers: list[dict] = []
    terakhir: dict[str, str] = {}
    giliran: dict[str, int] = {}
    for m in terpilih:
        peran = PERAN_UNTUK[m["jenis"]]
        pilihan = pustaka[peran]
        i = giliran.get(peran, 0) % len(pilihan)
        if len(pilihan) > 1 and pilihan[i].get("id") == terakhir.get(peran):
            i = (i + 1) % len(pilihan)
        efek = pilihan[i]
        giliran[peran] = i + 1
        terakhir[peran] = efek.get("id")

        dur = min(float(efek.get("durasi") or 0.0), DURASI_MAKS[peran])
        t = m["t"]
        if peran == "transisi" and m["jenis"] != "pembuka":
            t = max(0.0, t - min(MENDAHULUI_TRANSISI, dur * 0.4))
        dur = min(dur, max(0.0, durasi - t))
        if dur < 0.1:
            continue
        layers.append({
            "aset": efek["id"],
            "nama": efek.get("nama") or "",
            "jenis": "audio",
            "t": round(t, 3),
            "dur": round(dur, 3),
            "volume": VOLUME[peran],
            "fade_keluar": round(min(PUDAR_KELUAR[peran], dur / 2), 3),
            "asal": "otomatis",
            "alasan": _alasan(m["jenis"], m["t"], m.get("catatan", ""))[:200],
        })
    return {"layers": layers, "peran_kosong": peran_kosong,
            "dilewati": len(momen) - len(layers)}
