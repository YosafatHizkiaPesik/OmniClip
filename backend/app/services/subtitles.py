"""
Pembuat file ASS untuk subtitle karaoke, teks hook, dan watermark.

Keputusan: ASS dengan event highlight per kata, bukan tag `\\k` dan bukan
drawtext per kata.

Tekniknya: untuk setiap baris caption, dikeluarkan N event Dialogue — satu per
kata — dan SETIAP event merender seluruh baris, hanya kata aktif yang dibungkus
override tag. Karena semua event memuat kata yang sama, tata letak baris tidak
pernah bergeser; hanya warna dan skala satu kata yang berubah. Itulah yang
membuatnya terbaca mulus, bukan meloncat.

Hook juga ditulis sebagai event ASS, bukan drawtext. Ini menghilangkan seluruh
masalah escaping drawtext dan memberi word-wrap gratis.
"""

from .teks import pecah, patah_teks, sambung, sambung_bagian, titik_patah
import logging
import math
from dataclasses import dataclass, replace
from typing import Literal, Optional

log = logging.getLogger("omniclip.subtitles")

Position = Literal["top", "middle", "bottom"]


@dataclass
class CaptionStyle:
    # Montserrat ExtraBold dibundel di app/assets/fonts (SIL OFL). Tanpa font
    # display sendiri, libass jatuh ke DejaVu Sans lewat fontconfig — font teks
    # badan, bukan font judul, dan itulah kenapa hasilnya terlihat murah.
    font: str = "Montserrat"
    size: int = 96
    primary: str = "#FFFFFF"
    highlight: str = "#FFE500"
    outline_px: int = 7
    shadow_px: int = 3
    position: Position = "bottom"
    margin_v: int = 300
    # Penempatan mendatar, dalam PERSEN lebar kanvas — bukan piksel. Kanvas
    # bisa selebar 1080 (9:16) atau 1920 (16:9), jadi margin piksel tetap akan
    # berarti penempatan yang berbeda-beda per rasio. Persen tidak.
    #
    # pos_x adalah titik TENGAH kotak teks, box_w lebarnya. Keduanya bersama
    # membiarkan subtitle ditaruh di pojok kiri, pojok kanan, atau di mana pun,
    # sekaligus menentukan di lebar berapa barisnya mulai dibungkus.
    pos_x: float = 50.0
    box_w: float = 84.0
    uppercase: bool = True
    # Subtitle bisa dimatikan sepenuhnya tanpa kehilangan gayanya.
    #
    # Ada klip yang memang lebih baik tanpa teks: musik, aksi, reaksi tanpa
    # dialog. Sebelumnya satu-satunya cara adalah mengosongkan tiap baris satu
    # per satu, yang menghapus pekerjaan penyuntingan dan tidak bisa dibatalkan.
    # Saklar ini hanya menahan teksnya dari gambar; barisnya, waktunya, dan
    # seluruh gayanya tetap tersimpan dan kembali utuh saat dinyalakan lagi.
    #
    # Tanda air dan teks hook TIDAK ikut mati — keduanya bukan subtitle, dan
    # klip tanpa subtitle justru sering tetap membutuhkan hook-nya.
    aktif: bool = True

    # fade/pop_in/pantul/putar/blur_masuk/getar : cara baris masuk
    # slide_up/geser_kiri/geser_kanan           : baris meluncur dari satu arah
    # typewriter  : kata muncul satu per satu, barisnya tumbuh
    # satu_kata   : hanya kata yang sedang diucapkan yang ada di layar
    # block/none  : tanpa animasi masuk
    #
    # Animasi MASUK satu baris. Nilai "karaoke_pop"/"karaoke_wipe" adalah
    # peninggalan dari masa ketika animasi masuk dan sorotan kata masih satu
    # kolom; keduanya diterjemahkan ke `sorot` oleh `_normalkan`.
    animation: Literal["karaoke_pop", "karaoke_wipe", "fade", "slide_up",
                       "pop_in", "typewriter", "block", "none",
                       "putar", "geser_kiri", "geser_kanan", "blur_masuk",
                       "pantul", "getar", "satu_kata", "campur"] = "karaoke_pop"

    # --- Cara kata yang sedang diucapkan disorot ------------------------------
    #
    # Dipisahkan dari animasi masuk karena keduanya memang dua hal: satu
    # mengatur bagaimana BARIS datang, satu lagi bagaimana KATA ditandai. Gaya
    # yang dipakai kreator populer hampir selalu campuran keduanya — baris
    # memudar masuk, lalu tiap kata mendapat kotak berwarna saat diucapkan.
    #
    # "kotak" adalah yang paling banyak ditiru orang, dan yang paling sulit:
    # ASS tidak punya "kotak di belakang sepotong teks". Yang ada BorderStyle 3,
    # yang mengganti garis luar huruf dengan pelat — sehingga memakainya berarti
    # kehilangan garis luar, dan teks putih tanpa garis luar hilang di atas
    # latar terang. Karena itu mode kotak menggambar DUA lapis: pelat di bawah
    # dengan hurufnya dibuat tembus pandang, lalu teks bergaris luar di atasnya.
    # Terverifikasi dengan merender di atas latar terang dan gelap.
    # None = belum dipilih; `_normalkan` menurunkannya dari gaya lama. Tanpa
    # pembedaan ini, klip lama bergaya "tanpa animasi" akan tiba-tiba menyorot
    # kata — perubahan yang tidak diminta siapa pun.
    sorot: Optional[Literal["warna", "pop", "kotak", "kotak_pop", "glow",
                            "garis_bawah", "mati"]] = None
    # Warna kotak dan warna huruf di dalamnya (mode kotak saja).
    kotak_warna: str = "#FFE500"
    kotak_teks: str = "#101010"
    # Warna bayangan. Bayangan berwarna yang digeser jauh adalah seluruh isi
    # gaya retro/riso; dengan hitam ia hanya menambah keterbacaan.
    bayang_warna: str = "#000000"
    # Gaya tambahan untuk preset gaya CapCut (17 Oktober 2026): warna garis
    # luar (selama ini selalu hitam), garis luar yang berpendar (\\blur),
    # huruf miring, jarak antar huruf (piksel kanvas), dan kemiringan baris
    # (derajat, positif = berlawanan jarum jam).
    garis_warna: str = "#000000"
    pendar: int = 0
    miring: bool = False
    spasi_huruf: float = 0.0
    kemiringan: float = 0.0

    # Sorotan per kata, TERPISAH dari animasi masuk.
    #
    # Keduanya memang dua hal berbeda — satu mengatur cara BARIS masuk, satu
    # lagi cara KATA disorot — dan gaya bersih ala Apple butuh yang pertama
    # tanpa yang kedua: baris utuh memudar masuk, warnanya satu, tidak ada kata
    # yang menyala. Tanpa saklar ini gaya itu mustahil dibuat, karena sorotan
    # menyala pada setiap animasi kecuali "tanpa animasi" — dan "tanpa animasi"
    # juga mematikan pudarnya.
    highlight_words: bool = True

    # --- Kata penting ---------------------------------------------------------
    #
    # Satu kata per baris dengan warna dan ukurannya sendiri, ciri klip yang
    # disunting tangan (lihat services/kata_tekan.py). Kata mana yang penting
    # disimpan di kata itu sendiri (`tekan: True`); medan di sini hanya
    # mengatur rupanya dan sakelarnya. Menyala secara bawaan tanpa mengubah
    # klip lama: baris yang tidak punya kata bertanda tampil persis seperti
    # sebelumnya.
    tekan: bool = True
    tekan_warna: str = "#3DFF7A"
    # Ukuran kata penting, persen dari ukuran subtitle. Di atas 130 kata itu
    # mulai mendorong baris ke pembungkusan yang berbeda dari pratinjau.
    tekan_skala: int = 115

    # --- Pelat di belakang teks ----------------------------------------------
    #
    # Alih-alih garis luar tebal, teks duduk di atas pelat gelap tembus pandang.
    # Ini yang membedakan gaya bersih (Apple, subtitle film) dari gaya klip
    # vertikal: garis luar tujuh piksel terbaca di atas latar apa pun tapi
    # selalu terlihat "keras", sedangkan pelat terbaca sama baiknya dan terlihat
    # tenang.
    #
    # Di ASS ini BorderStyle 3, yang memakai OutlineColour sebagai warna pelat
    # dan Outline sebagai empuknya. Garis luar teks otomatis hilang di mode ini,
    # dan itu memang yang diinginkan.
    bg: bool = False
    bg_color: str = "#000000"
    bg_opacity: float = 0.55
    bg_pad: int = 14
    # Warna per penutur, DIINDEKS LANGSUNG: speaker_colors[0] milik orang
    # pertama, [1] orang kedua, dan seterusnya. Versi sebelumnya melewati indeks
    # 0 dan memaksa orang pertama memakai `primary`, sehingga warnanya tidak
    # bisa disetel sendiri dan penomoran di UI selalu meleset satu.
    #
    # Nilai bawaan menaruh putih di posisi pertama, jadi video satu narasumber
    # tetap tampil persis seperti sebelum fitur ini ada.
    # Delapan, sama persis dengan daftar di antarmuka.
    #
    # Dulu hanya empat di sini dan delapan di sana, dan selisihnya terlihat
    # persis pada video berpenutur lima: orang kelima berwarna emas di editor
    # dan putih di video. Gaya tersimpan milik pengguna bahkan bisa lebih
    # pendek lagi — `_lengkapi_warna` di bawah menambalnya dari daftar ini,
    # supaya palet yang kependekan tidak pernah berubah jadi putih diam-diam.
    speaker_colors: tuple[str, ...] = ("#FFFFFF", "#7CFFB2", "#FFB3C7", "#B39DFF",
                                       "#FFD166", "#5BC8FF", "#FF9F1C", "#B8FF3A")
    # Mematikan pewarnaan per penutur tanpa menghapus paletnya.
    #
    # Menebak siapa bicara kapan adalah bagian paling rapuh dari seluruh alur
    # ini, dan ketika ia meleset hasilnya bukan sekadar kurang tepat: warna
    # subtitle berganti ganti di tengah kalimat orang yang sama, yang jauh
    # lebih mengganggu daripada satu warna untuk semuanya. Mematikannya di
    # sini membuat setiap baris memakai `primary`, jadi temanya sama sepanjang
    # klip, sementara palet dan label penuturnya tetap tersimpan untuk
    # dinyalakan lagi kalau deteksinya diperbaiki.
    #
    # Bawaannya MATI sejak 24 September 2026. Alasannya terukur, bukan selera:
    # pada podcast tiga orang, bukti wajah memang menemukan tiga orang, tapi
    # model suara yang dilatih dari bukti itu hanya benar 62% pada potongan
    # yang tidak dilatihkan (37 dari 60), dan menambah bukti dari 8 ke 15 klip
    # justru menurunkannya ke 60%. Empat dari sepuluh kalimat berwarna salah
    # lebih buruk daripada satu warna yang tidak pernah salah.
    per_speaker_colors: bool = False
    # Jarak antar kata, dalam satuan "em" tinggi font. Lihat JARAK_KATA.
    #
    # Bisa disetel karena selera dan font berbeda beda: angka yang pas untuk
    # Montserrat terasa renggang pada huruf yang lebih lebar. `None` berarti
    # memakai JARAK_KATA, dan itu yang dipakai seluruh gaya lama.
    jarak_kata: Optional[float] = None
    max_words_per_line: int = 5
    max_chars_per_line: int = 22

    # --- Tanda air -----------------------------------------------------------
    #
    # Punya gayanya sendiri, terpisah dari subtitle. Dulu ia meminjam font
    # subtitle dan dipaku di pojok kanan bawah dengan ukuran, warna, dan
    # ketembusan yang tidak bisa disentuh — cukup untuk menandai kepemilikan,
    # tapi tidak cukup untuk sebuah kanal yang punya warna dan huruf sendiri.
    #
    # `wm_font` kosong berarti ikut font subtitle. Posisinya dalam PERSEN
    # kanvas dan menunjuk TITIK TENGAH teksnya, sama seperti pos_x subtitle,
    # supaya angka yang sama berarti hal yang sama di kedua tempat.
    wm_font: str = ""
    wm_size: int = 34
    wm_color: str = "#FFFFFF"
    wm_opacity: float = 0.62
    wm_x: float = 92.0
    wm_y: float = 95.0
    wm_outline: int = 2


@dataclass
class HookSpec:
    text: str
    start: float = 0.0
    duration: float = 3.5
    size: int = 64
    color: str = "#00E5FF"


ALIGNMENT = {"bottom": 2, "middle": 5, "top": 8}


# --- Sakelar induk warna per penutur ------------------------------------------
#
# Satu kebenaran untuk seluruh aplikasi, bukan satu kotak centang per klip.
#
# Pemisahan penutur sudah diukur dan belum layak dipakai: pada podcast tiga
# orang, penambatan wajah menemukan tiga orang dengan benar, tapi model suara
# yang dilatih dari bukti itu hanya benar 62% pada potongan yang tidak
# dilatihkan. Selama angka itu di bawah ambang, warna per penutur mati di
# seluruh aplikasi dan kotak centang di Studio hanya menampilkan keadaannya,
# tidak melawannya. Menyalakannya kembali cukup satu sakelar di Pengaturan,
# jadi tidak ada kode yang perlu diubah saat pemisahannya sudah bisa dipercaya.
NAMA_WARNA_PENUTUR = "subtitle.warna_penutur"


def warna_penutur_aktif() -> bool:
    """Apakah warna per penutur boleh dipakai sama sekali. Bawaannya mati."""
    try:
        from ..repos import settings as settings_repo
        return (settings_repo.get(NAMA_WARNA_PENUTUR) or "").strip() == "1"
    except Exception:
        return False


def setel_warna_penutur(aktif: bool) -> None:
    from ..repos import settings as settings_repo
    settings_repo.set_value(NAMA_WARNA_PENUTUR, "1" if aktif else "0")


def hex_to_ass(color: str) -> str:
    """
    '#RRGGBB' -> '&HBBGGRR&'. ASS memakai urutan byte terbalik.

    Nilai yang tidak terbaca dikembalikan sebagai putih, TAPI dicatat ke log.
    Diamnya versi sebelumnya mahal: satu preset di antarmuka menyimpan
    `var(--danger)` sebagai warna sorotan — sah di peramban, tidak berarti
    apa-apa bagi ffmpeg — dan seluruh subtitle keluar putih di hasil render
    sementara pratinjau menampilkannya merah. Tidak ada satu pun pesan yang
    menunjukkan ada yang salah, jadi yang terlihat hanyalah "warnanya beda".
    """
    c = (color or "").strip().lstrip("#")
    if len(c) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in c):
        log.warning("Warna tidak terbaca: %r, dipakai putih", color)
        return "&H00FFFFFF&"
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H00{b}{g}{r}".upper() + "&"


def hex_to_ass_alpha(color: str, opacity: float) -> str:
    """
    '#RRGGBB' + ketembusan -> '&HAABBGGRR&'.

    Di ASS, AA adalah KETIDAKTAMPAKAN, bukan ketampakan: 00 berarti pekat dan
    FF berarti hilang sama sekali. Membalik keduanya adalah kekeliruan yang
    hasilnya justru terlihat masuk akal — tanda air yang diminta samar keluar
    pekat — jadi pembalikannya dikerjakan di satu tempat saja, di sini.
    """
    dasar = hex_to_ass(color)          # &H00BBGGRR&
    aa = int(round((1.0 - max(0.0, min(1.0, opacity))) * 255))
    return f"&H{aa:02X}{dasar[4:]}"


def _ts(seconds: float) -> str:
    """Format waktu ASS: H:MM:SS.cc (perseratus detik)."""
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _ts_srt(detik: float) -> str:
    """Format waktu SRT: HH:MM:SS,mmm (koma, bukan titik — itu bagian bakunya)."""
    detik = max(0.0, detik)
    h = int(detik // 3600)
    m = int((detik % 3600) // 60)
    s = int(detik % 60)
    ms = int(round((detik - int(detik)) * 1000))
    if ms == 1000:                   # pembulatan yang naik ke detik berikutnya
        s, ms = s + 1, 0
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def ke_srt(lines: list[dict], *, maks_baris: int = 2, per_baris: int = 40) -> str:
    """
    Baris subtitle → berkas .srt.

    Gunanya bukan menggantikan subtitle yang dibakar ke gambar, melainkan
    menemani hasilnya: YouTube menerima .srt sebagai takarir terpisah, dan
    takarir terpisah bisa dimatikan penonton, dibaca mesin pencari, serta
    diterjemahkan sendiri oleh YouTube ke bahasa mana pun.

    Tanpa tag, tanpa warna, tanpa karaoke. Semua itu milik ASS; .srt yang
    memuatnya akan ditolak atau ditampilkan mentah oleh pemutar.
    """
    keluar: list[str] = []
    for i, l in enumerate(_tanpa_tumpang(lines), 1):
        teks = (l.get("text") or "").strip()
        if not teks:
            kata = [w.get("w", "") for w in (l.get("words") or [])]
            teks = sambung(kata).strip()
        if not teks:
            continue
        # Dipatah memakai aturan yang sama dengan subtitle di layar, supaya
        # keduanya membaca sama. `patah_teks` menyisipkan \N milik ASS, jadi
        # penandanya ditukar jadi ganti baris sungguhan.
        pecahan = patah_teks(teks, per_baris).split("\\N")
        if len(pecahan) == 1 and len(teks) > per_baris:
            pecahan = _wrap(teks, per_baris).split("\\N")
        teks = "\n".join(x.strip() for x in pecahan[:maks_baris] if x.strip())
        keluar.append(f"{i}\n{_ts_srt(float(l['start']))} --> "
                      f"{_ts_srt(float(l['end']))}\n{teks}\n")
    return "\n".join(keluar)


def tulis_srt(lines: list[dict], jalur) -> bool:
    """Menulis .srt di samping klipnya. False bila tidak ada yang bisa ditulis."""
    isi = ke_srt(lines or [])
    if not isi.strip():
        return False
    from pathlib import Path as _P
    _P(jalur).write_text(isi, encoding="utf-8")
    return True


def escape_ass(text: str) -> str:
    """Hanya tiga karakter yang bermakna khusus di dalam teks ASS."""
    return (text.replace("\\", "\\\\")
                .replace("{", "\\{")
                .replace("}", "\\}")
                .replace("\n", "\\N"))


def _wrap(text: str, max_chars: int = 17) -> str:
    """
    Membungkus teks hook jadi maksimal tiga baris.

    Batas 17 karakter disesuaikan dengan lebar kanvas 1080 dikurangi margin:
    pada ukuran font hook, baris yang lebih panjang akan dibungkus ulang oleh
    libass dan hasilnya menumpuk sampai enam baris.
    """
    from .teks import cjk
    # Teks Jepang/Mandarin tidak berspasi: dipecah per huruf, dan hurufnya
    # selebar dua huruf Latin.
    words = []
    for w in text.split():
        if any(cjk(c) for c in w):
            langkah = max(1, max_chars // 2)
            words += [w[i:i + langkah] for i in range(0, len(w), langkah)]
        else:
            words.append(w)
    lines, cur = [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > max_chars:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return "\\N".join(lines[:3])


# Animasi yang hanya membungkus baris (bukan menyorot kata). Dipisah dari
# animasi karaoke karena keduanya bisa dipakai bersamaan: baris boleh masuk
# dengan pudar SEKALIGUS menyorot kata satu per satu.
LINE_ENTRY = {"fade", "slide_up", "pop_in", "putar", "geser_kiri",
              "geser_kanan", "blur_masuk", "pantul", "getar"}
TANPA_ANIMASI = {"none", "block"}
KARAOKE = {"karaoke_pop", "karaoke_wipe"}
# Mode sorot yang butuh lapis pelat di bawah teks.
SOROT_KOTAK = {"kotak", "kotak_pop"}
# Semua mode yang menggambar sesuatu DI BAWAH hurufnya. Keduanya memakai akal
# yang sama: baris yang sama persis digambar dua kali, yang bawah membawa
# hiasannya dengan huruf dibuat tembus pandang, yang atas membawa hurufnya.
# Karena teksnya identik, pemutusan barisnya pasti sama dan keduanya bertumpuk
# tepat — tidak ada cara lain di ASS untuk menaruh sesuatu di belakang
# sepotong teks tanpa mengorbankan garis luar hurufnya.
SOROT_LAPIS = SOROT_KOTAK | {"glow"}


def _normalkan(st: CaptionStyle) -> CaptionStyle:
    """
    Menerjemahkan gaya lama ke bentuk sekarang.

    Klip yang sudah tersimpan memakai `animation="karaoke_pop"` untuk
    menyatakan "kata memantul saat diucapkan" — sesuatu yang sekarang milik
    `sorot`. Diterjemahkan di sini, sekali, supaya seluruh kode di bawahnya
    hanya mengenal satu bentuk.
    """
    animasi = st.animation
    sorot = st.sorot
    if sorot is None:
        if not st.highlight_words or animasi in TANPA_ANIMASI:
            sorot = "mati"
        elif animasi == "karaoke_pop":
            sorot = "pop"
        else:
            sorot = "warna"
    if animasi in KARAOKE:
        # Nama lama itu menyatakan sorotan, bukan cara baris masuk.
        animasi = "none"
    return replace(st, animation=animasi, sorot=sorot)


# Tambahan lebar spasi antar kata, sebagai pecahan ukuran font.
#
# Spasi Montserrat ExtraBold lebarnya sekitar 0,26 em, dan pada huruf kapital
# tebal itu terlalu rapat: "KASUS TERAKHIRKU" terbaca sebagai satu kata
# panjang — dilaporkan pemiliknya dari klip yang sudah jadi, bukan dari dugaan.
# Yang dilebarkan HANYA spasinya, bukan jarak antar huruf: `\fsp` dipasang di
# sekeliling satu spasi lalu dikembalikan ke nol, jadi huruf di dalam kata
# tetap rapat seperti seharusnya.
# Diukur dua kali pada bingkai sungguhan, bukan ditebak.
#
# 0,40 membuat kotak sorotan MENEMPEL pada kata berikutnya: pelat kotak melebar
# 0,16 em ke kanan-kirinya, jadi yang tersisa di sebelah kata bersorot cuma
# 0,24 em, dan pada huruf kapital tebal itu terbaca sebagai satu kata panjang.
# 0,62 terlalu jauh, dilaporkan pemiliknya: barisnya jadi renggang dan mata
# harus melompat antar kata. 0,46 menyisakan 0,30 em di sebelah kotak, dan pada
# empat nilai yang disandingkan (0,40 / 0,46 / 0,52 / 0,62) itu yang terbaca
# paling wajar.
JARAK_KATA = 0.46
# Batas yang boleh disetel pengguna. Bawah 0,12 sama dengan tidak ada jarak
# sama sekali pada font mana pun, dan di atas 0,90 kalimatnya pecah menjadi
# kata-kata yang tidak lagi terbaca sebagai satu baris.
JARAK_KATA_MIN = 0.12
JARAK_KATA_MAKS = 0.90


def jarak_kata(st: CaptionStyle) -> float:
    """Jarak antar kata yang berlaku untuk gaya ini, sudah dijepit ke batasnya."""
    nilai = st.jarak_kata
    if nilai is None:
        return JARAK_KATA
    return max(JARAK_KATA_MIN, min(JARAK_KATA_MAKS, float(nilai)))


def _sela(st: CaptionStyle) -> str:
    """
    Pemisah antar kata untuk ASS: satu spasi yang dilebarkan sampai jaraknya.

    Yang disamakan adalah HASILNYA, bukan tambahannya. Menambah jarak yang sama
    ke semua font akan membuat Archivo Black terlalu renggang sementara Bebas
    Neue masih rapat: lebar spasi bawaan keduanya berbeda dua kali lipat.
    """
    from .fonts import lebar_spasi
    tambahan = max(0.0, jarak_kata(st) - lebar_spasi(st.font))
    # Jarak antar HURUF dari gaya (preset Lebar, spasi_huruf) harus kembali
    # sesudah spasi, bukan nol; spasinya sendiri sudah memuat jarak huruf itu.
    huruf = float(_spasi(st))
    n = int(round(st.size * tambahan + huruf))
    kembali = _spasi(st)
    return rf"{{\fsp{n}}} {{\fsp{kembali}}}" if n > huruf else " "


def _lebarkan(teks: str, sela: str) -> str:
    """Melebarkan spasi pada teks utuh (baris tanpa sorotan per kata)."""
    return teks.replace(" ", sela) if sela != " " else teks


def _tag_sorot(st: CaptionStyle, hl: str) -> str:
    """
    Tag ASS untuk kata yang sedang diucapkan.

    `hl` warna sorot yang sudah dalam bentuk ASS. Mode kotak memakai warna
    hurufnya sendiri, karena huruf putih di atas kotak kuning tidak terbaca.
    """
    pop = "\\fscx112\\fscy112\\t(0,90,\\fscx100\\fscy100)"
    if st.sorot == "warna":
        return f"{{\\c{hl}}}"
    if st.sorot == "pop":
        return f"{{\\c{hl}{pop}}}"
    if st.sorot == "garis_bawah":
        return f"{{\\c{hl}\\u1}}"
    if st.sorot == "glow":
        # Hurufnya sendiri tetap tajam; nyalanya digambar sebagai lapis
        # terpisah di bawahnya (lihat SOROT_LAPIS). Versi pertama mengaburkan
        # hurufnya langsung, dan kata yang disorot jadi gumpalan yang tidak
        # terbaca sama sekali — terukur dengan merendernya.
        return f"{{\\c{hl}}}"
    if st.sorot in SOROT_KOTAK:
        # Garis luar dimatikan di dalam kotak. Huruf gelap bergaris hitam di
        # atas kotak kuning terbaca sebagai gumpalan, bukan sebagai kata.
        warna = hex_to_ass(st.kotak_teks)
        return f"{{\\c{warna}\\bord0\\shad0{pop if st.sorot == 'kotak_pop' else ''}}}"
    return ""


def _skala_tekan(st: CaptionStyle) -> int:
    return max(100, min(130, int(st.tekan_skala or 100)))


def _tekan(st: CaptionStyle, word: dict) -> bool:
    return bool(st.tekan and isinstance(word, dict) and word.get("tekan"))


def _tag_tekan(st: CaptionStyle, *, aktif: bool, hl: str) -> str:
    """
    Tag pembuka untuk kata penting, diam atau sedang diucapkan.

    Kata penting memakai warnanya sendiri DAN tetap ikut sorotan: saat
    diucapkan ia mendapat pantulan mode sorotnya, tapi pada ukuran dasarnya
    sendiri — pantulan biasa kembali ke 100%, yang akan mengecilkan kata
    penting tepat di saat ia diucapkan.
    """
    s = _skala_tekan(st)
    warna = hex_to_ass(st.tekan_warna or st.highlight)
    if not aktif:
        return rf"{{\c{warna}\fscx{s}\fscy{s}}}"
    naik = int(round(s * 1.1))
    pop = rf"\fscx{naik}\fscy{naik}\t(0,90,\fscx{s}\fscy{s})"
    if st.sorot in SOROT_KOTAK:
        ukuran = pop if st.sorot == "kotak_pop" else rf"\fscx{s}\fscy{s}"
        return rf"{{\c{hex_to_ass(st.kotak_teks)}\bord0\shad0{ukuran}}}"
    if st.sorot == "garis_bawah":
        return rf"{{\c{hl}\u1\fscx{s}\fscy{s}}}"
    if st.sorot in ("pop", "warna", "glow"):
        return rf"{{\c{warna}{pop}}}"
    return rf"{{\c{warna}\fscx{s}\fscy{s}}}"


def _skala_saja(st: CaptionStyle) -> str:
    """Skala kata penting tanpa warna, untuk lapis pelat yang harus bertumpuk tepat."""
    s = _skala_tekan(st)
    return rf"{{\fscx{s}\fscy{s}}}"


# --- Variasi animasi per baris -------------------------------------------------
#
# Mode "campur": tiap baris masuk dengan cara yang berbeda dari baris
# sebelumnya, seperti klip yang disusun tangan baris demi baris. Pilihannya
# dari waktu MULAI baris, bukan nomor urutnya: pratinjau dan berkas ASS
# menyusun daftar barisnya sendiri-sendiri (yang satu sesudah memangkas baris
# tumpang tindih), dan nomor urut di keduanya tidak dijamin sama — waktu mulai
# dijamin sama. Baris yang punya kata penting selalu memantul: di situlah
# klip ingin perhatian penonton.
#
# Kembarannya di frontend: `animasiCampur` di features/studio/ClipPreview.jsx.
VARIASI_ANIMASI = ("pop_in", "slide_up", "geser_kiri", "geser_kanan")
ANIMASI_MENONJOL = "pantul"


def _indeks_variasi(mulai: float) -> int:
    # floor(x + 0,5), bukan round(): round() Python membulatkan setengah ke
    # genap (2,5 -> 2) sedangkan Math.round di pratinjau ke atas (2,5 -> 3).
    # Baris yang mulai di 0,25 detik akan berbeda animasinya di keduanya.
    return int(math.floor(float(mulai) * 10 + 0.5)) % len(VARIASI_ANIMASI)


def animasi_campur(mulai: float, anim_sebelumnya: Optional[str],
                   menonjol: bool) -> str:
    """
    Animasi masuk satu baris pada mode campur.

    `anim_sebelumnya` adalah animasi yang BENAR-BENAR dipakai baris sebelumnya
    (hasil fungsi ini untuknya), jadi dua baris berurutan tidak pernah kembar.
    """
    if menonjol:
        return ANIMASI_MENONJOL
    i = _indeks_variasi(mulai)
    if VARIASI_ANIMASI[i] == anim_sebelumnya:
        i = (i + 1) % len(VARIASI_ANIMASI)
    return VARIASI_ANIMASI[i]


def _entry_tag(animation: str, *, play_res: tuple[int, int], margin_v: int,
               align: int, budget: float, center_x: Optional[int] = None) -> str:
    """
    Tag ASS untuk animasi masuk satu baris.

    `budget` adalah lama tampil event pertama. Animasi dipotong agar selesai di
    dalam jendela itu: kalau lebih panjang, baris masih bergerak saat event
    berikutnya menggantikannya dan hasilnya terlihat patah.
    """
    if animation not in LINE_ENTRY:
        return ""
    ms = int(max(90, min(240, budget * 1000 * 0.8)))
    if animation == "fade":
        return rf"{{\fad({ms},0)}}"
    if animation == "pop_in":
        return (rf"{{\fscx62\fscy62\t(0,{ms},\fscx100\fscy100)"
                rf"\fad({ms // 2},0)}}")
    if animation == "pantul":
        # Membesar melewati ukuran aslinya lalu kembali. Lewatan itu yang
        # membuat gerakannya terbaca sebagai pantulan, bukan sebagai zoom.
        naik = int(ms * 0.55)
        return (rf"{{\fscx68\fscy68\t(0,{naik},1.7,\fscx110\fscy110)"
                rf"\t({naik},{ms},\fscx100\fscy100)\fad({ms // 2},0)}}")
    if animation == "putar":
        return (rf"{{\frz13\fscx86\fscy86\t(0,{ms},\frz0\fscx100\fscy100)"
                rf"\fad({ms // 2},0)}}")
    if animation == "blur_masuk":
        return rf"{{\blur16\t(0,{ms},\blur0)\fad({ms},0)}}"
    if animation == "getar":
        # Tiga hentakan cepat. Dipakai untuk kata seru dan klip game; pada
        # podcast ia mengganggu, dan preset yang memakainya mengatakan begitu.
        a, b = ms // 3, (ms * 2) // 3
        return (rf"{{\frz-5\t(0,{a},\frz4)\t({a},{b},\frz-2.5)"
                rf"\t({b},{ms},\frz0)}}")

    # Sisanya butuh koordinat absolut, jadi posisinya dihitung dari alignment.
    w, h = play_res
    cx = center_x if center_x is not None else w // 2
    if align in (7, 8, 9):        # atas
        cy = margin_v
    elif align in (4, 5, 6):      # tengah
        cy = h // 2
    else:                         # bawah
        cy = h - margin_v
    if animation == "geser_kiri":
        return rf"{{\move({cx - 110},{cy},{cx},{cy},0,{ms})\fad({ms // 2},0)}}"
    if animation == "geser_kanan":
        return rf"{{\move({cx + 110},{cy},{cx},{cy},0,{ms})\fad({ms // 2},0)}}"
    return rf"{{\move({cx},{cy + 34},{cx},{cy},0,{ms})\fad({ms // 2},0)}}"


def reconcile_words(line: dict) -> list[dict]:
    """
    Menyelaraskan `words` sebuah baris dengan `text`-nya.

    Sorotan karaoke dibangun dari `words`, sedangkan penyuntingan di editor
    mengubah `text`. Selama keduanya tidak pernah didamaikan, setiap koreksi
    salah dengar hilang tanpa jejak: teksnya berubah di layar editor, lalu
    ffmpeg membakar kata lama ke dalam video — dan tidak ada satu pun pesan
    kesalahan, karena bagi renderer tidak ada yang salah.

    Didamaikan DI SINI, di lapisan yang benar-benar menggambar, supaya klien
    mana pun yang mengirim tidak bisa lagi membuat keduanya berbeda.
    """
    words = [w for w in (line.get("words") or []) if (w.get("w") or "").strip()]
    text = (line.get("text") or "").strip()
    if not text:
        return words
    # Dipecah sadar-aksara: teks Jepang tidak berspasi, dan `split()` akan
    # membacanya sebagai SATU kata — lalu lima belas kata Whisper dibuang dan
    # sorotan serta pemutusan barisnya hilang (terukur pada impor anime).
    tokens = pecah(text)
    if words and sambung(w["w"] for w in words) == sambung(tokens):
        return words
    if not words or [w["w"].strip() for w in words] == tokens:
        return words if words else _spread(tokens, line)

    # Jumlah kata sama: hampir selalu satu kata salah dengar yang ditukar, jadi
    # waktu aslinya dipertahankan dan sorotan tetap jatuh tepat pada ucapannya.
    if len(words) == len(tokens):
        return [{**w, "w": t} for w, t in zip(words, tokens)]
    return _spread(tokens, line)


def _spread(tokens: list[str], line: dict) -> list[dict]:
    """Membagi rentang baris ke sejumlah kata, ditimbang panjang tiap kata."""
    if not tokens:
        return []
    start = float(line.get("start") or 0.0)
    end = max(float(line.get("end") or start), start + 0.25)
    weights = [len(t) + 1 for t in tokens]
    total = sum(weights)
    out: list[dict] = []
    cursor = start
    for token, weight in zip(tokens, weights):
        dur = (end - start) * weight / total
        out.append({"w": token, "s": round(cursor, 3), "e": round(cursor + dur, 3)})
        cursor += dur
    return out


WARNA_BAWAAN = ("#FFFFFF", "#7CFFB2", "#FFB3C7", "#B39DFF",
                "#FFD166", "#5BC8FF", "#FF9F1C", "#B8FF3A")


def _lengkapi_warna(warna) -> tuple[str, ...]:
    """
    Menambal palet yang kependekan, bukan membiarkannya jadi putih.

    Gaya tersimpan pengguna bisa berasal dari versi lama yang cuma punya tiga
    warna. Dengan lima penutur, dua orang terakhir lalu jatuh ke warna dasar —
    putih — sementara editor menampilkannya berwarna. Perbedaan itu tidak
    pernah terlihat sebagai kesalahan, cuma sebagai "warnanya beda".
    """
    keluar = list(warna or ())
    for i in range(len(keluar), len(WARNA_BAWAAN)):
        keluar.append(WARNA_BAWAAN[i])
    return tuple(keluar)


def gaya_dari_dict(d: dict) -> CaptionStyle:
    """CaptionStyle dari dict klien; kunci yang tidak dikenal diabaikan."""
    from dataclasses import fields
    dikenal = {f.name for f in fields(CaptionStyle)}
    bawaan = CaptionStyle(size=72, position="bottom", uppercase=False,
                          animation="fade", highlight_words=False)
    return replace(bawaan, **{k: v for k, v in (d or {}).items()
                              if k in dikenal and v is not None})


def _style_line(nama: str, st: CaptionStyle, lebar: int) -> str:
    """Baris `Style:` ASS dari sebuah CaptionStyle — dipakai subtitle kedua."""
    align = ALIGNMENT.get(st.position, 2)
    half = max(4.0, min(100.0, st.box_w)) / 2.0
    center = max(half, min(100.0 - half, st.pos_x))
    ml = max(0, int(round((center - half) / 100.0 * lebar)))
    mr = max(0, int(round((100.0 - center - half) / 100.0 * lebar)))
    if st.bg:
        bs, tebal, bayang = 3, st.bg_pad, 0
        garis = hex_to_ass_alpha(st.bg_color, st.bg_opacity)
    else:
        bs, tebal, bayang = 1, st.outline_px, st.shadow_px
        garis = hex_to_ass(st.garis_warna or "#000000")
    return (f"Style: {nama},{st.font},{st.size},{hex_to_ass(st.primary)},&H000000FF,"
            f"{garis},{hex_to_ass(st.bayang_warna or '#000000')},"
            f"-1,{_italik(st)},0,0,100,100,{_spasi(st)},{_sudut(st)},{bs},{tebal},{bayang},"
            f"{align},{ml},{mr},{st.margin_v},1")


def _italik(st: "CaptionStyle") -> int:
    return -1 if getattr(st, "miring", False) else 0


def _spasi(st: "CaptionStyle") -> str:
    return f"{max(-4.0, min(30.0, float(getattr(st, 'spasi_huruf', 0) or 0))):g}"


def _sudut(st: "CaptionStyle") -> str:
    return f"{max(-20.0, min(20.0, float(getattr(st, 'kemiringan', 0) or 0))):g}"


def _tanpa_tumpang(lines: list[dict]) -> list[dict]:
    """
    Baris yang tidak saling menimpa waktu: tiap baris berakhir paling lambat
    saat baris berikutnya mulai.

    Takarir "rolling" YouTube menaruh dua kalimat BERBEDA pada rentang yang
    tumpang tindih, dan libass menggambar keduanya sekaligus — dua baris
    bertumpuk di layar. Kata yang jatuh sesudah batas baru dibuang dari baris
    ini: kata-kata itu memang muncul lagi di awal baris berikutnya.
    """
    urut = sorted((l for l in lines or [] if l.get("start") is not None and l.get("end") is not None),
                  key=lambda l: float(l["start"]))
    keluar = []
    for i, l in enumerate(urut):
        l = dict(l)
        mulai, akhir = float(l["start"]), float(l["end"])
        if i + 1 < len(urut):
            berikut = float(urut[i + 1]["start"])
            if berikut < akhir:
                akhir = max(mulai + 0.1, berikut)
                kata = [w for w in (l.get("words") or []) if float(w.get("s", mulai)) < akhir - 0.02]
                if l.get("words"):
                    l["words"] = kata
                    if kata:
                        l["text"] = sambung(w.get("w", "") for w in kata) or l.get("text")
        l["end"] = akhir
        keluar.append(l)
    return keluar


# Aksara yang tidak punya huruf besar-kecil. Menyalakan HURUF KAPITAL pada
# teks Jepang, Korea, Mandarin, atau Arab tidak mengubah satu pun huruf, tapi
# ia MENGUBAH lebar barisnya di kepala penyusun: ukuran huruf dan lebar kotak
# dipilih pemiliknya sambil melihat pratinjau yang berbohong. Lebih jujur
# mematikannya sendiri, dan mengatakannya di log.
TANPA_KAPITAL = {"jp", "kr", "sc", "ar"}


def _font_aksara(st: CaptionStyle, lines: Optional[list[dict]]) -> CaptionStyle:
    """Gaya yang sama, dengan font yang sanggup menggambar hurufnya."""
    if st is None:
        return st
    teks = " ".join((l.get("text") or "") for l in (lines or []))[:4000]
    if not teks.strip():
        return st
    try:
        from .fonts import aksara, keluarga_untuk
        keluarga = keluarga_untuk(teks)
        jenis = aksara(teks)
    except Exception as e:                # font bukan alasan render gagal
        log.warning("Font aksara tidak bisa disiapkan: %s", str(e)[:200])
        return st

    ubah = {}
    if keluarga and keluarga != st.font:
        log.info("Subtitle memakai font %s (aksara non-Latin)", keluarga)
        ubah["font"] = keluarga
    if st.uppercase and jenis in TANPA_KAPITAL:
        log.info("Huruf kapital dimatikan: aksara %s tidak mengenalnya", jenis)
        ubah["uppercase"] = False
    return replace(st, **ubah) if ubah else st


NAMA_SENSOR = "subtitle.sensor"


def sensor_aktif() -> bool:
    """
    Apakah kata kasar disensor di subtitle. Bawaannya MENYALA.

    Menyala karena itu yang menguntungkan hampir semua orang: klip yang teksnya
    memuat umpatan utuh diturunkan jangkauannya oleh YouTube, TikTok, dan
    Instagram. Yang ingin teksnya apa adanya bisa mematikannya di panel
    Subtitle atau di Pengaturan.
    """
    from ..repos import settings as settings_repo
    try:
        return (settings_repo.get(NAMA_SENSOR) or "").strip() != "0"
    except Exception:                                # noqa: BLE001
        return True


def setel_sensor(aktif: bool) -> None:
    from ..repos import settings as settings_repo
    settings_repo.set_value(NAMA_SENSOR, "1" if aktif else "0")


def _token_diam(st: CaptionStyle, word: dict, base_tag: str, hl: str) -> str:
    """Satu kata yang tidak sedang disorot: polos, atau berwarna bila penting."""
    token = escape_ass(word["w"].upper() if st.uppercase else word["w"])
    if _tekan(st, word):
        return f"{_tag_tekan(st, aktif=False, hl=hl)}{token}{{\\r}}{base_tag}"
    return token


def build_ass(
    *,
    lines: list[dict],
    style: Optional[CaptionStyle] = None,
    hook: Optional[HookSpec] = None,
    watermark: str = "",
    play_res: tuple[int, int] = (1080, 1920),
    clip_duration: float = 0.0,
    # Subtitle kedua — biasanya terjemahan: baris-baris dengan waktunya sendiri,
    # dan gayanya sendiri. Lihat `_style_kedua`.
    kedua_lines: Optional[list[dict]] = None,
    kedua_style: Optional[CaptionStyle] = None,
    # True = warna tiap baris terjemahan mengikuti warna orang yang sedang
    # bicara, dengan palet subtitle utama.
    kedua_ikut_orang: bool = False,
    # Baris Dialogue siap pakai dari luar: judul bertema di dalam video.
    # Membawa semua gayanya sebagai tag sebaris, jadi tidak butuh baris Style.
    tambahan: Optional[list[str]] = None,
    # Kata kasar ditutup satu huruf di tengahnya ("anjing" -> "anj*ng").
    # Menyala secara bawaan: klip yang teksnya memuat umpatan utuh diturunkan
    # jangkauannya oleh YouTube, TikTok, dan Instagram.
    sensor: bool = True,
) -> str:
    """
    Menyusun file ASS lengkap.

    `lines` memakai bentuk keluaran clipmodel.words_to_caption_lines():
    [{start, end, text, words: [{w, s, e}]}] dengan waktu dalam linimasa KLIP
    (dimulai dari 0).
    """
    st = _normalkan(style or CaptionStyle())
    w, h = play_res

    primary = hex_to_ass(st.primary)
    highlight = hex_to_ass(st.highlight)
    wm_font = st.wm_font.strip() or st.font
    wm_warna = hex_to_ass_alpha(st.wm_color, st.wm_opacity)
    speaker_ass = [hex_to_ass(c) for c in _lengkapi_warna(st.speaker_colors)]
    hook_color = hex_to_ass(hook.color) if hook else "&H0000E5FF&"
    align = ALIGNMENT.get(st.position, 2)

    # MarginL/MarginR pada ASS menjepit kotak tempat teks dipusatkan, jadi
    # menggeser keduanya secara tidak simetris memindahkan teksnya ke kiri atau
    # ke kanan — sekaligus mempersempit lebar pembungkus barisnya.
    half = max(4.0, min(100.0, st.box_w)) / 2.0
    center = max(half, min(100.0 - half, st.pos_x))
    margin_l = max(0, int(round((center - half) / 100.0 * w)))
    margin_r = max(0, int(round((100.0 - center - half) / 100.0 * w)))

    # BorderStyle 3 menggambar OutlineColour sebagai PELAT di belakang teks,
    # dengan Outline sebagai empuknya, dan menghilangkan garis luar huruf.
    if st.bg:
        border_style, garis_tebal, bayang = 3, st.bg_pad, 0
        garis_warna = hex_to_ass_alpha(st.bg_color, st.bg_opacity)
    else:
        border_style, garis_tebal, bayang = 1, st.outline_px, st.shadow_px
        garis_warna = hex_to_ass(st.garis_warna or "#000000")

    # Font untuk aksara yang tiga belas font display bawaan tidak punya
    # hurufnya. Tanpa ini, subtitle Jepang keluar sebagai barisan kotak kosong
    # di komputer yang tidak kebetulan punya font Jepang sistem — dan
    # kegagalan itu tidak terlihat sampai render selesai. Dinilai per gaya:
    # pada anime, baris aslinya Jepang sementara terjemahannya Latin.
    st = _font_aksara(st, lines)

    # Gaya kembar untuk lapis pelat: ukuran, font, dan margin yang sama persis
    # supaya barisnya terputus di tempat yang sama dan kedua lapis bertumpuk
    # tepat. Yang berbeda hanya BorderStyle 3 dan pelat yang mulai tembus
    # pandang; tiap kata yang sedang diucapkan menyalakannya sendiri.
    bayang_ass = hex_to_ass(st.bayang_warna) if st.bayang_warna else "&H80000000"

    gaya_kotak = ""
    if st.sorot in SOROT_KOTAK:
        empuk = max(6, int(round(st.size * 0.16)))
        gaya_kotak = (
            f"Style: CaptionKotak,{st.font},{st.size},{primary},&H000000FF,"
            f"&HFF000000,&H00000000,-1,{_italik(st)},0,0,100,100,{_spasi(st)},{_sudut(st)},3,{empuk},0,"
            f"{align},{margin_l},{margin_r},{st.margin_v},1\n")

    gaya_kedua = ""
    ada_kedua = bool(kedua_lines) and kedua_style is not None and kedua_style.aktif
    if ada_kedua:
        kedua_style = _font_aksara(kedua_style, kedua_lines)
        sela_kedua = _sela(kedua_style)
        gaya_kedua = _style_line("Caption2", kedua_style, w) + "\n"

    # Gaya netral untuk judul bertema: semua rupanya dibawa tag sebarisnya, jadi
    # yang penting di sini hanya bahwa gaya ini TIDAK menambahkan garis tepi
    # atau bayangan pada pelat dan huruf yang digambarnya.
    gaya_judul = ("Style: Default,Montserrat,60,&H00FFFFFF,&H000000FF,&H00000000,"
                  "&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n") if tambahan else ""

    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{st.font},{st.size},{primary},&H000000FF,{garis_warna},{bayang_ass},-1,{_italik(st)},0,0,100,100,{_spasi(st)},{_sudut(st)},{border_style},{garis_tebal},{bayang},{align},{margin_l},{margin_r},{st.margin_v},1
{gaya_kotak}{gaya_kedua}Style: Hook,{st.font},{hook.size if hook else 64},{hook_color},&H000000FF,&H00000000,&HB4000000,-1,0,0,0,100,100,0,0,3,0,0,8,100,100,150,1
Style: Mark,{wm_font},{st.wm_size},{wm_warna},&H000000FF,&H80000000,&H00000000,0,0,0,0,100,100,0,0,1,{st.wm_outline},0,5,0,0,0,1
{gaya_judul}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    events: list[str] = []

    # --- Sensor kata kasar -----------------------------------------------------
    #
    # Dikerjakan SEKALI di sini, bukan di tiap tempat teks digambar. Subtitle
    # keluar dari tiga jalur berbeda (kata per kata untuk sorotan karaoke,
    # kalimat utuh, dan subtitle kedua), dan menyensornya tiga kali adalah tiga
    # kesempatan untuk berbeda. Diminta pemiliknya 29 September 2026: "jika ada
    # kata kasar maka disensor... seperti contoh anjing menjadi anj*ng".
    if sensor:
        from .sensor import sensor_kata_kata, sensor_teks
        lines = [{**l,
                  **({"text": sensor_teks(str(l["text"]))} if l.get("text") else {}),
                  **({"words": sensor_kata_kata(l["words"])} if l.get("words") else {})}
                 for l in (lines or [])]
        if kedua_lines:
            kedua_lines = [{**l, "text": sensor_teks(str(l.get("text") or ""))}
                           for l in kedua_lines]
        if hook and hook.text.strip():
            hook = replace(hook, text=sensor_teks(hook.text))

    # --- Hook: sekarang benar-benar ter-render ---------------------------------
    # Versi lama menerima hook_text, menyimpannya ke JSON, lalu tidak pernah
    # menggambarnya — teks hook hanya ilusi CSS di preview.
    if hook and hook.text.strip():
        # Escape DULU, baru bungkus baris. Urutan terbalik membuat penanda
        # ganti baris '\N' ikut ter-escape jadi '\\N', sehingga backslash
        # muncul sebagai karakter di layar.
        text = _wrap(escape_ass(hook.text.strip().upper()))
        end = hook.start + max(1.0, hook.duration)
        events.append(
            f"Dialogue: 0,{_ts(hook.start)},{_ts(end)},Hook,,0,0,0,,"
            f"{{\\fad(250,350)}}{text}"
        )

    # --- Caption ---------------------------------------------------------------
    # Saklar mati menahan TEKSNYA saja. Hook dan tanda air di atas sudah
    # terlanjur ditulis, dan memang harus: klip tanpa subtitle sering justru
    # yang paling butuh hook-nya.
    # Huruf Jepang/Mandarin per baris: kira-kira selebar ukuran fontnya.
    per_baris_cjk = int(w * max(20.0, min(100.0, st.box_w)) / 100.0 / max(24, st.size))
    sela = _sela(st)
    anim_sebelumnya: Optional[str] = None
    for line in (_tanpa_tumpang(lines) if st.aktif else []):
        words = reconcile_words(line)
        # Animasi masuk baris ini. Pada mode campur berganti tiap baris.
        anim_baris = st.animation
        if st.animation == "campur":
            anim_baris = animasi_campur(float(line["start"]), anim_sebelumnya,
                                        any(_tekan(st, x) for x in words))
            anim_sebelumnya = anim_baris
        patah = titik_patah([x["w"] for x in words], per_baris_cjk) if words else frozenset()
        raw_text = (line.get("text") or "").strip() or sambung(w["w"] for w in words)
        if not raw_text:
            continue

        # Warna dasar baris ini. Baris yang ditandai pembicara kedua memakai
        # warnanya sendiri; kata yang sedang diucapkan tetap memakai highlight.
        sp = int(line.get("speaker") or 0)
        base = (speaker_ass[sp]
                if st.per_speaker_colors and 0 <= sp < len(speaker_ass)
                else primary)
        base_tag = "" if base == primary else f"{{\\c{base}}}"

        # LETAK BEBAS PER BARIS.
        #
        # Diminta pemiliknya 5 Oktober 2026: "buat agar tiap baris subtitle itu
        # kita dapat pindahkan lokasinya di kanvas agar lebih menarik". Baris
        # yang punya `x`/`y` sendiri (persen kanvas) ditaruh di situ, dan
        # sisanya tetap mengikuti alignment serta margin gayanya.
        #
        # `\an5` ikut, dan itu yang membuat angkanya berarti sama di mana pun:
        # titik jangkarnya jadi PUSAT teks, jadi (50, 50) selalu berarti tengah
        # layar — bukan "kiri bawah teks ada di tengah layar", yang bergeser
        # mengikuti panjang kalimatnya.
        pos_tag = ""
        if line.get("x") is not None and line.get("y") is not None:
            try:
                px = int(round(max(0.0, min(100.0, float(line["x"]))) / 100.0 * w))
                py = int(round(max(0.0, min(100.0, float(line["y"]))) / 100.0 * h))
                pos_tag = rf"{{\an5\pos({px},{py})}}"
            except (TypeError, ValueError):
                pos_tag = ""
        base_tag = pos_tag + base_tag
        # Garis luar berpendar: garis luarnya dikaburkan, jadi warna garisnya
        # memancar seperti nyala (preset Neon, Pendar). Tidak untuk gaya
        # berpelat: di sana garis luar ADALAH pelatnya.
        if st.pendar and not st.bg:
            base_tag += rf"{{\blur{max(1, min(20, int(st.pendar)))}}}"

        # Sorotan per kata TIDAK lagi terikat pada animasi masuk.
        #
        # Dulu hanya mode `karaoke_*` yang menyorot kata, sedangkan pratinjau
        # menyorotnya pada mode apa pun. Akibatnya preset seperti "Papan"
        # (animasi `pop_in`) terlihat mengikuti ucapan kata demi kata di editor
        # lalu keluar sebagai blok diam di video — yang dibaca pengguna sebagai
        # "animasinya hilang". Keduanya memang dua hal yang berbeda: satu
        # mengatur cara BARIS masuk, satu lagi cara KATA disorot, dan tidak ada
        # alasan memilih salah satunya.
        #
        # Pantulan kata tetap khusus `karaoke_pop`, sama seperti di pratinjau.
        # Kata muncul satu per satu dan barisnya tumbuh. Berbeda dari karaoke:
        # di sini kata yang belum diucapkan belum ada di layar sama sekali,
        # bukan sekadar belum berwarna.
        if st.animation == "satu_kata" and words:
            # Satu kata memenuhi layar, berganti mengikuti ucapan. Gaya yang
            # dipakai untuk potongan cepat: mata tidak perlu memindai baris,
            # dan tiap kata mendapat seluruh perhatian. Tanpa kata lain di
            # layar, sorotan per kata tidak berarti apa-apa di sini.
            for idx, word in enumerate(words):
                mulai = word["s"]
                selesai = words[idx + 1]["s"] if idx + 1 < len(words) else line["end"]
                if selesai <= mulai:
                    selesai = mulai + 0.08
                teks = escape_ass(word["w"].upper() if st.uppercase else word["w"])
                masuk = _entry_tag("pop_in", play_res=play_res, margin_v=st.margin_v,
                                   align=align, center_x=int(round(center / 100.0 * w)),
                                   budget=max(0.16, selesai - mulai))
                warna_kata = (_tag_tekan(st, aktif=False, hl=highlight)
                              if _tekan(st, word) else f"{{\\c{highlight}}}")
                events.append(
                    f"Dialogue: 0,{_ts(mulai)},{_ts(selesai)},Caption,,0,0,0,,"
                    f"{masuk}{base_tag}{warna_kata}{teks}"
                )
            continue

        if st.animation == "typewriter" and words:
            for idx, word in enumerate(words):
                mulai = word["s"]
                selesai = words[idx + 1]["s"] if idx + 1 < len(words) else line["end"]
                if selesai <= mulai:
                    selesai = mulai + 0.08
                tampil = words[:idx + 1]
                teks = sambung_bagian(
                    [_token_diam(st, x, base_tag, highlight) for x in tampil],
                    [x["w"] for x in tampil], patah, sela=sela)
                events.append(
                    f"Dialogue: 0,{_ts(mulai)},{_ts(selesai)},Caption,,0,0,0,,"
                    f"{base_tag}{teks}"
                )
            continue

        if st.sorot != "mati" and words:
            masuk = _entry_tag(anim_baris, play_res=play_res,
                               margin_v=st.margin_v, align=align,
                               center_x=int(round(center / 100.0 * w)),
                               budget=max(0.2, float(words[0]["e"]) - float(words[0]["s"])))
            berlapis = st.sorot in SOROT_LAPIS
            if st.sorot in SOROT_KOTAK:
                # Pelat: hurufnya tembus pandang, pelatnya yang menyala.
                hias_nyala = rf"{{\3a&H00&\3c{hex_to_ass(st.kotak_warna)}}}"
                hias_sembunyi = r"{\3a&HFF&}"
                sembunyi_awal = r"{\1a&HFF&}"
                gaya_lapis = "CaptionKotak"
            else:
                # Nyala: garis luar berwarna yang dikaburkan, hurufnya ikut
                # berwarna supaya cahayanya penuh — lalu ditutup huruf tajam
                # dari lapis di atasnya.
                nyala = hex_to_ass(st.highlight)
                hias_nyala = (rf"{{\1a&H00&\3a&H00&\c{nyala}\3c{nyala}"
                              rf"\bord{max(8, st.outline_px + 4)}\blur9}}")
                hias_sembunyi = r"{\1a&HFF&\3a&HFF&\4a&HFF&}"
                sembunyi_awal = hias_sembunyi
                gaya_lapis = "Caption"
            mentah = [x["w"] for x in words]
            for idx, word in enumerate(words):
                start = word["s"]
                end = words[idx + 1]["s"] if idx + 1 < len(words) else line["end"]
                if end <= start:
                    end = start + 0.08

                parts, pelat = [], []
                for k, other in enumerate(words):
                    token = other["w"].upper() if st.uppercase else other["w"]
                    token = escape_ass(token)
                    penting = _tekan(st, other)
                    # Lapis pelat memakai skala yang sama dengan lapis teks,
                    # tanpa warnanya, supaya keduanya tetap bertumpuk tepat.
                    besar = _skala_saja(st) if penting else ""
                    kembali = r"{\fscx100\fscy100}" if penting else ""
                    if penting and st.sorot in SOROT_KOTAK:
                        # Empuk pelat ikut berskala bersama hurufnya (libass
                        # menskalakan \bord dengan \fscy), dan pelat kata
                        # penting jadi menjulur ke baris bawahnya. Empuknya
                        # dikecilkan dengan skala yang sama supaya tebal
                        # pelatnya tetap sama dengan kata lain.
                        empuk = max(6, int(round(st.size * 0.16)))
                        besar = besar[:-1] + rf"\bord{round(empuk * 100 / _skala_tekan(st))}}}"
                        kembali = rf"{{\fscx100\fscy100\bord{empuk}}}"
                    if k == idx:
                        tag = (_tag_tekan(st, aktif=True, hl=highlight) if penting
                               else _tag_sorot(st, highlight))
                        parts.append(f"{tag}{token}{{\\r}}{base_tag}")
                        # Di lapis bawah, hanya kata inilah yang terlihat.
                        pelat.append(f"{besar}{hias_nyala}{token}{hias_sembunyi}{kembali}")
                    elif penting:
                        parts.append(f"{_tag_tekan(st, aktif=False, hl=highlight)}"
                                     f"{token}{{\\r}}{base_tag}")
                        pelat.append(f"{besar}{token}{kembali}")
                    else:
                        parts.append(token)
                        pelat.append(token)
                # Lapis teks ada di atas pelat, jadi Layer-nya lebih besar.
                events.append(
                    f"Dialogue: {1 if berlapis else 0},{_ts(start)},{_ts(end)},"
                    "Caption,,0,0,0,,"
                    # Animasi masuk hanya pada kejadian PERTAMA baris itu.
                    # Menaruhnya di tiap kata berarti barisnya memantul ulang
                    # setiap kali sorotan berpindah.
                    f"{masuk if idx == 0 else ''}{base_tag}"
                    f"{sambung_bagian(parts, mentah, patah, sela=sela)}"
                )
                if berlapis:
                    events.append(
                        f"Dialogue: 0,{_ts(start)},{_ts(end)},{gaya_lapis},,0,0,0,,"
                        f"{masuk if idx == 0 else ''}{sembunyi_awal}"
                        f"{sambung_bagian(pelat, mentah, patah, sela=sela)}"
                    )
        else:
            text = raw_text.upper() if st.uppercase else raw_text
            entry = _entry_tag(anim_baris, play_res=play_res,
                               margin_v=st.margin_v, align=align,
                               center_x=int(round(center / 100.0 * w)),
                               budget=max(0.2, line["end"] - line["start"]))
            if words and any(_tekan(st, x) for x in words):
                # Kata penting butuh tag per kata, jadi barisnya disusun dari
                # kata-katanya, bukan dari teks utuh.
                isi = sambung_bagian([_token_diam(st, x, base_tag, highlight) for x in words],
                                     [x["w"] for x in words], patah, sela=sela)
            else:
                isi = _lebarkan(patah_teks(escape_ass(text), per_baris_cjk), sela)
            events.append(
                f"Dialogue: 0,{_ts(line['start'])},{_ts(line['end'])},Caption,,0,0,0,,"
                f"{entry}{base_tag}{isi}"
            )

    # --- Subtitle kedua ---------------------------------------------------------
    # Baris utuh, tanpa sorotan per kata: urutan kata berubah antar bahasa, jadi
    # tidak ada cara jujur menandai kapan sebuah kata terjemahan "diucapkan".
    if ada_kedua:
        st2 = kedua_style
        # Penuturnya dibaca dari subtitle UTAMA pada titik tengah baris ini,
        # bukan disimpan di baris terjemahan — deteksi ulang jumlah orang
        # mengubah label subtitle utama, dan label lama akan salah warna.
        ikut = kedua_ikut_orang and st.per_speaker_colors
        penutur = []
        if ikut:
            for l in lines or []:
                try:
                    penutur.append((float(l["start"]), float(l["end"]),
                                    int(l.get("speaker") or 0)))
                except (KeyError, TypeError, ValueError):
                    continue
        for line in kedua_lines:
            teks = (line.get("text") or "").strip()
            if not teks:
                continue
            try:
                a, b = float(line["start"]), float(line["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if b <= a:
                continue
            teks = teks.upper() if st2.uppercase else teks
            masuk = rf"{{\fad({min(160, int((b - a) * 300))},0)}}" \
                if st2.animation not in TANPA_ANIMASI else ""
            warna = ""
            if ikut:
                tengah = (a + b) / 2.0
                sp = next((p for s0, s1, p in penutur if s0 <= tengah < s1), 0)
                if 0 <= sp < len(speaker_ass):
                    warna = f"{{\\c{speaker_ass[sp]}}}"
            # Subtitle kedua ikut dilebarkan spasinya, dengan ukuran dan
            # fontnya SENDIRI. Ia sering jadi baris yang paling dibaca —
            # terjemahan Indonesia di bawah ucapan asing — jadi ia yang paling
            # tidak boleh terbaca sebagai satu kata panjang.
            events.append(f"Dialogue: 1,{_ts(a)},{_ts(b)},Caption2,,0,0,0,,"
                          f"{masuk}{warna}{_lebarkan(escape_ass(teks), sela_kedua)}")

    # --- Watermark -------------------------------------------------------------
    if watermark.strip() and clip_duration > 0:
        # Alignment 5 (tengah-tengah) + \pos: titik yang diberikan adalah
        # TITIK TENGAH teksnya, jadi satu pasang angka cukup untuk menaruhnya
        # di mana pun — termasuk di tengah gambar, yang tidak bisa dicapai oleh
        # sembilan jangkar sudut.
        wx = int(round(max(0.0, min(100.0, st.wm_x)) / 100.0 * w))
        wy = int(round(max(0.0, min(100.0, st.wm_y)) / 100.0 * h))
        events.append(
            f"Dialogue: 0,{_ts(0)},{_ts(clip_duration)},Mark,,0,0,0,,"
            rf"{{\pos({wx},{wy})}}{escape_ass(watermark.strip())}"
        )

    # --- Judul di dalam video -------------------------------------------------
    events.extend(tambahan or [])

    return head + "\n".join(events) + "\n"


# --- Font yang dibundel --------------------------------------------------------
# Satu daftar untuk dua pemakai: libass (lewat `fontsdir`) dan pratinjau di
# browser (lewat @font-face ke /api/fonts/...). Sebelumnya daftar font hanya ada
# di frontend sebagai teks, jadi pratinjau memakai font UI sementara hasil render
# memakai font display — mengganti font "tidak mengubah apa-apa" di layar, dan
# baru terlihat setelah render selesai.
#
# `family` HARUS sama persis dengan nama keluarga di dalam berkasnya, karena
# nilai itulah yang ditulis ke baris Style file ASS dan dicari libass.
BUNDLED_FONTS: list[dict] = [
    {"family": "Montserrat", "file": "Montserrat-ExtraBold.ttf", "weight": 800,
     "label": "Montserrat", "note": "tebal & bulat, gaya CapCut"},
    {"family": "Poppins", "file": "Poppins-ExtraBold.ttf", "weight": 800,
     "label": "Poppins", "note": "geometris, bersih"},
    {"family": "Anton", "file": "Anton-Regular.ttf", "weight": 400,
     "label": "Anton", "note": "sangat tebal dan rapat"},
    {"family": "Archivo Black", "file": "ArchivoBlack-Regular.ttf", "weight": 400,
     "label": "Archivo Black", "note": "blok tebal, sangat tegas"},
    {"family": "Bebas Neue", "file": "BebasNeue-Regular.ttf", "weight": 400,
     "label": "Bebas Neue", "note": "tinggi ramping, huruf besar"},
    {"family": "Oswald", "file": "Oswald-Bold.ttf", "weight": 700,
     "label": "Oswald", "note": "rapat, mudah dibaca"},
    {"family": "Fjalla One", "file": "FjallaOne-Regular.ttf", "weight": 400,
     "label": "Fjalla One", "note": "sempit, hemat ruang"},
    {"family": "Teko", "file": "Teko-Bold.ttf", "weight": 700,
     "label": "Teko", "note": "sangat sempit, banyak kata per baris"},
    {"family": "Lilita One", "file": "LilitaOne-Regular.ttf", "weight": 400,
     "label": "Lilita One", "note": "bulat ramah, gaya kartun"},
    {"family": "Luckiest Guy", "file": "LuckiestGuy-Regular.ttf", "weight": 400,
     "label": "Luckiest Guy", "note": "komik, main-main"},
    {"family": "Bungee", "file": "Bungee-Regular.ttf", "weight": 400,
     "label": "Bungee", "note": "papan reklame, sangat mencolok"},
    {"family": "Rubik", "file": "Rubik-ExtraBold.ttf", "weight": 800,
     "label": "Rubik", "note": "sudut membulat, modern"},
    {"family": "Playfair Display", "file": "PlayfairDisplay-Black.ttf", "weight": 900,
     "label": "Playfair Display", "note": "serif tebal, kesan mewah"},
]

FONT_FILES = {f["file"] for f in BUNDLED_FONTS}
FONT_FAMILIES = {f["family"] for f in BUNDLED_FONTS}
