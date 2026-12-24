"""
Bentuk data klip yang dipakai bersama backend dan frontend.

Keputusan penting: sebuah klip adalah DAFTAR SEGMEN, bukan sepasang
start/end tunggal. Ini memungkinkan pengguna menggabungkan menit 10 dengan
menit 50 menjadi satu klip — sistem akan memotong tiap bagian lalu
menyambungnya. Klip hasil AI hampir selalu punya satu segmen; segmen kedua dan
seterusnya muncul saat pengguna mengedit.
"""

from .teks import AKHIR_KALIMAT, bobot_kata, lebar_teks, sambung
import re
import uuid
from typing import Any, Optional

from .captions import Word
from .heuristics import Candidate, REASON_LABELS
from .transcript import Sentence


def new_clip_id() -> str:
    return uuid.uuid4().hex[:12]


# --- Penanda non-ucapan --------------------------------------------------------
# Caption otomatis YouTube dan Whisper sama-sama menyisipkan penanda suara yang
# BUKAN ucapan: "[Musik]", "[Tertawa]", "[Tepuk tangan]", "(applause)", "♪".
# Penanda itu berguna untuk pembaca tunarungu di pemutar YouTube, tapi pada klip
# vertikal ia muncul sebagai baris subtitle utuh yang tidak ada yang
# mengucapkannya — dan ikut memakan jatah baris di layar.
_BRACKETED = re.compile(r"[\[\(（【][^\]\)）】]*[\]\)）】]")
_OPENERS = "[(（【"
_CLOSERS = "])）】"
# Tanda musik dan penanda ganti pembicara gaya broadcast ('>>').
_STRIP_CHARS = " \t♪♫♬>-–—"


def strip_non_speech(words: list[Word]) -> list[Word]:
    """
    Membuang penanda non-ucapan dari deretan kata.

    Penanda bisa datang sebagai satu token ("[Tertawa]") atau terpecah menjadi
    beberapa token ("[Tepuk", "tangan]"), tergantung sumber transkripnya. Karena
    itu kurung dihitung sebagai keadaan yang berjalan, bukan dicocokkan per
    token: begitu sebuah kurung terbuka, semua kata dibuang sampai ia tertutup.
    """
    out: list[Word] = []
    depth = 0

    for w in words:
        token = (w.get("w") or "").strip()
        if not token:
            continue

        if depth > 0:
            depth += sum(token.count(c) for c in _OPENERS)
            depth -= sum(token.count(c) for c in _CLOSERS)
            depth = max(0, depth)
            continue

        core = _BRACKETED.sub("", token)
        opens = sum(core.count(c) for c in _OPENERS)
        closes = sum(core.count(c) for c in _CLOSERS)
        if opens > closes:
            depth = opens - closes
            continue

        core = core.strip(_STRIP_CHARS)
        if not core:
            continue
        out.append({**w, "w": core})

    return out


def sanitize_caption_lines(lines: list[dict]) -> list[dict]:
    """
    Membersihkan baris subtitle yang SUDAH tersimpan.

    Analisis yang dijalankan sebelum penyaringan ini ada tetap menyimpan
    "[Musik]" di dalam hasilnya. Membersihkannya saat dibaca berarti project
    lama ikut membaik tanpa perlu dianalisis ulang.
    """
    out: list[dict] = []
    for line in lines:
        words = line.get("words") or []
        if words:
            kept = strip_non_speech(words)
            if not kept:
                continue
            out.append({**line, "words": kept,
                        "text": sambung(w["w"] for w in kept),
                        "start": kept[0]["s"], "end": kept[-1]["e"]})
            continue
        text = _BRACKETED.sub("", line.get("text") or "").strip(_STRIP_CHARS)
        if text:
            out.append({**line, "text": text})
    return out


def slice_words(words: list[Word], start: float, end: float) -> list[Word]:
    """Kata yang jatuh di dalam sebuah rentang waktu."""
    return [w for w in words if w["e"] > start and w["s"] < end]


# --- Berapa lama sebuah baris harus bertahan di layar -------------------------
#
# Waktu tampil bawaan sebuah baris adalah waktu ucapannya, dan itu ternyata
# bukan hal yang sama dengan waktu membacanya. Diukur pada 35 baris dari satu
# klip podcast: 13 di antaranya melaju di atas 17 karakter per detik, dengan
# persentil ke-90 di 27,9 dan puncak 37,4 — kecepatan yang tidak bisa dibaca
# siapa pun. Baris terpendeknya hidup 0,32 detik.
#
# Dua sebabnya terpisah, dan keduanya perlu jawaban sendiri:
#
# 1. Caption otomatis YouTube menutup kata terakhir tepat di awal kata
#    berikutnya, jadi ekor bunyinya jatuh di luar baris. Kalau kata berikutnya
#    memang datang seketika, tidak ada yang hilang — baris berikutnya langsung
#    menggantikan. Tapi kalau ada jeda, layarnya kosong sementara orangnya
#    masih menyelesaikan kata itu. Itu yang terbaca sebagai "subtitle hilang
#    duluan".
# 2. Pemecah baris ikut memotong pada tanda titik, dan ASR menaruh titik di
#    tempat yang mengejutkan. "Belum." berdiri sendiri sebagai satu baris
#    selama sepertiga detik — berkedip lewat, bukan terbaca.
#
# Jawabannya: gabungkan baris kerdil dengan tetangganya, lalu panjangkan waktu
# tampil ke dalam jeda yang tersedia. Yang TIDAK diubah adalah waktu kata:
# sorotan karaoke tetap jatuh persis pada ucapannya. Yang memanjang hanya
# jendela tampil barisnya.

# Kecepatan baca yang nyaman, karakter per detik. Ukuran subtitle klip vertikal
# hanya memuat beberapa kata sekaligus dan penonton membacanya sambil menonton
# gambarnya, bukan sambil berhenti — 15 adalah angka yang dipakai penerbit
# takarir untuk pemirsa umum, dan lebih lambat dari 17 yang jadi batas atasnya.
READ_CPS = 15.0
# Baris di bawah ini berkedip lewat, seberapa pun pendek teksnya.
MIN_LINE_SECONDS = 0.85
# Sejauh mana sebuah baris boleh hidup melewati kata terakhirnya. Lebih dari
# ini dan subtitle tertinggal di layar setelah topiknya berganti.
MAX_TAIL_SECONDS = 0.6
# Celah bersih antar dua baris berurutan, supaya pergantiannya terlihat.
LINE_GAP_SECONDS = 0.06


def _merge_runts(lines: list[dict], *, max_words: int, max_chars: int,
                 max_gap: float) -> list[dict]:
    """
    Menyatukan baris yang terlalu pendek untuk sempat dibaca.

    Digabungkan dengan TETANGGA TERDEKAT, bukan selalu yang sebelumnya: baris
    kerdil paling sering lahir dari titik yang ditaruh ASR di tengah kalimat,
    dan potongan yang tersisa bisa milik kalimat di kiri maupun di kanan. Yang
    menentukan adalah mana yang jedanya lebih rapat — itu pertanyaan yang bisa
    dijawab dari datanya sendiri.

    Penutur tidak pernah dilewati. Menggabungkan ucapan dua orang jadi satu
    baris membuatnya berwarna satu dan terbaca seolah satu orang mengucapkannya.
    """
    if len(lines) < 2:
        return lines

    # Batas yang dilonggarkan untuk hasil gabungan. Memaksa baris gabungan
    # tunduk pada batas yang sama dengan baris biasa berarti hampir tidak ada
    # yang pernah bisa digabung, dan baris kerdilnya tetap berkedip.
    lebar_kata = max_words + 2
    lebar_huruf = int(max_chars * 1.5)

    out = [dict(l) for l in lines]
    i = 0
    while i < len(out):
        l = out[i]
        if l["end"] - l["start"] >= MIN_LINE_SECONDS or len(out) < 2:
            i += 1
            continue

        def muat(a: dict, b: dict) -> bool:
            if (a.get("speaker") or 0) != (b.get("speaker") or 0):
                return False
            if b["start"] - a["end"] > max_gap:
                return False
            n_kata = (bobot_kata(w["w"] for w in a.get("words") or [])
                      + bobot_kata(w["w"] for w in b.get("words") or []))
            n_huruf = lebar_teks([a["text"], b["text"]])
            return n_kata <= lebar_kata and n_huruf <= lebar_huruf

        kiri = out[i - 1] if i > 0 else None
        kanan = out[i + 1] if i + 1 < len(out) else None
        bisa_kiri = kiri is not None and muat(kiri, l)
        bisa_kanan = kanan is not None and muat(l, kanan)

        if bisa_kiri and bisa_kanan:
            # Yang jedanya lebih rapat: di situlah kalimatnya sebenarnya
            # bersambung.
            bisa_kanan = (kanan["start"] - l["end"]) < (l["start"] - kiri["end"])
            bisa_kiri = not bisa_kanan

        if bisa_kiri:
            a, b, j = kiri, l, i - 1
        elif bisa_kanan:
            a, b, j = l, kanan, i
        else:
            i += 1
            continue

        out[j] = {
            "start": a["start"],
            "end": b["end"],
            "text": f"{a['text']} {b['text']}".strip(),
            "speaker": a.get("speaker") or 0,
            "words": (a.get("words") or []) + (b.get("words") or []),
        }
        del out[j + 1]
        # Diperiksa ulang dari hasil gabungannya: dua potongan kerdil
        # berurutan kadang masih kerdil setelah disatukan sekali.
        i = max(0, j)
    return out


def _apply_dwell(lines: list[dict], limit: float = float("inf")) -> list[dict]:
    """
    Memanjangkan waktu tampil tiap baris ke dalam jeda yang tersedia.

    Hanya `end` baris yang bergerak, dan hanya MAJU. Waktu tiap kata tidak
    disentuh sama sekali, jadi sorotan karaoke tetap jatuh pada ucapannya —
    yang berubah cuma berapa lama baris itu masih terbaca setelah kata
    terakhirnya lewat.

    Dijalankan di sini, di tempat barisnya dibentuk, supaya satu angka yang
    sama dipakai berkas ASS, pratinjau, dan linimasa. Menghitungnya ulang di
    tiap pemakai adalah cara pratinjau mulai berbohong tentang hasil render.
    """
    out = [dict(l) for l in lines]
    for i, l in enumerate(out):
        nyaman = max(MIN_LINE_SECONDS, len(l["text"]) / READ_CPS)
        mau = min(l["start"] + nyaman, l["end"] + MAX_TAIL_SECONDS)
        # Baris terakhir dipagari ujung segmennya. Tanpa itu ia menjulur
        # keluar klip — dan pada klip bersambung dari dua menit berbeda,
        # menjulur berarti menimpa baris pertama segmen berikutnya.
        batas = (out[i + 1]["start"] - LINE_GAP_SECONDS
                 if i + 1 < len(out) else limit)
        l["end"] = round(max(l["end"], min(mau, batas)), 3)
    return out


def repair_caption_timing(lines: list[dict], *, max_words: int = 5,
                          max_chars: int = 30, max_gap: float = 0.45,
                          limit: float = float("inf")) -> list[dict]:
    """
    Membetulkan waktu tampil baris yang SUDAH ada.

    Sama persis dengan dua tahap terakhir `words_to_caption_lines`, tapi untuk
    baris yang datang dari analisis lama. Tanpa pintu masuk ini, perbaikan
    hanya berlaku pada analisis baru dan proyek yang sudah terlanjur ada tetap
    memakai baris berkedip selamanya.

    Aman dijalankan berulang: kedua tahapnya hanya memanjangkan ke dalam jeda
    yang memang kosong dan tidak pernah melewati baris berikutnya.
    """
    if not lines:
        return lines
    out = _merge_runts(lines, max_words=max_words, max_chars=max_chars,
                       max_gap=max_gap)
    return _apply_dwell(out, limit)


# --- Kata gumam ----------------------------------------------------------------
# Bunyi ragu yang diucapkan orang sambil berpikir, dan yang Whisper salin apa
# adanya: "ee", "eh", "mmm", "h". Di transkrip penuh itu benar — yang diucapkan
# memang itu. Di subtitle klip vertikal ia hanya memakan baris dan membuat
# tulisannya terlihat seperti salah ketik.
#
# Dilaporkan pemiliknya 5 Oktober 2026: "saya sering menemukan kata ee h dan
# lain lain yang mana saya rasa tidak perlu dimasukkan ke dalam subtitle".
#
# YANG SENGAJA TIDAK DIBUANG, dan ini bagian yang paling menentukan: "ah", "oh",
# "nah", "ya", "lah", "dong", "sih", "kok", "deh". Semuanya terdengar seperti
# gumam bagi telinga yang tidak terbiasa, tapi di bahasa Indonesia semuanya
# membawa makna — "ya kan", "nah ini", "oh gitu". Membuangnya mengubah kalimat,
# dan subtitle yang berubah artinya jauh lebih buruk daripada subtitle yang
# memuat satu "ee".
GUMAM = {
    "e", "ee", "eee", "eeee", "eh", "ehh", "ehhh", "eeh", "eehh",
    "em", "emm", "emmm", "eu", "euh",
    "m", "mm", "mmm", "mmmm", "hm", "hmm", "hmmm", "hmmmm",
    "h", "hh", "uh", "uhh", "uhm", "umm", "um",
    "a", "aa", "aaa", "aaaa", "anu",
}

# Tanda baca yang menempel pada kata gumam ikut dibuang bersamanya.
_PINGGIR = " \t.,!?;:…\"'`“”‘’-–—"


def _gumam_dibuang() -> bool:
    """
    Sakelar di Pengaturan, bawaannya NYALA.

    Dibaca lewat fungsi, bukan konstanta, supaya mengubahnya berlaku untuk klip
    berikutnya tanpa menyalakan ulang aplikasi. Setelan yang tidak terbaca —
    basis data belum siap, misalnya — dianggap nyala: itu perilaku yang diminta,
    dan sebuah kegagalan membaca setelan tidak boleh diam-diam mengubahnya.
    """
    try:
        from ..repos import settings as settings_repo
        return (settings_repo.get("subtitle.buang_gumam") or "1").strip() != "0"
    except Exception:                                    # noqa: BLE001
        return True


def buang_gumam(words: list[Word]) -> list[Word]:
    """
    Membuang kata gumam dari deretan kata subtitle.

    CELAHNYA DITUTUP, bukan ditinggalkan. Ini bagian yang tidak kelihatan
    sampai diuji: `words_to_caption_lines` memecah baris pada JEDA BICARA, dan
    kata yang dibuang meninggalkan lubang waktu yang persis terlihat seperti
    jeda. Terukur pada "Oh ee tunggu h sepuluh detik lagi": tanpa penutupan
    celah, hasilnya tiga baris — "Oh", "tunggu", "sepuluh detik lagi" — padahal
    di suaranya tidak ada satu pun jeda di situ. Lubangnya justru diisi
    gumamannya sendiri.

    Jadi kata sebelum gumam dipanjangkan sampai gumam itu habis. Ia tetap di
    layar selama orangnya berpikir, yang memang yang terjadi.
    """
    keluar: list[Word] = []
    tertunda: Optional[float] = None       # akhir gumam yang belum ditutup
    for w in words:
        token = (w.get("w") or "").strip().strip(_PINGGIR).lower()
        if token and token in GUMAM:
            akhir = w.get("e")
            if keluar and isinstance(akhir, (int, float)):
                # Kata sebelumnya menutupi gumamnya.
                keluar[-1] = {**keluar[-1], "e": max(keluar[-1].get("e") or 0, akhir)}
            elif isinstance(w.get("s"), (int, float)):
                # Gumam di awal: yang menutup kata SESUDAHNYA.
                tertunda = w["s"] if tertunda is None else min(tertunda, w["s"])
            continue
        if tertunda is not None and isinstance(w.get("s"), (int, float)):
            w = {**w, "s": min(w["s"], tertunda)}
            tertunda = None
        keluar.append(w)
    return keluar


def words_to_caption_lines(words: list[Word], *, max_words: int = 5,
                           max_chars: int = 30, max_gap: float = 0.45,
                           limit: float = float("inf"),
                           buang_gumam_aktif: Optional[bool] = None) -> list[dict]:
    """
    Mengelompokkan kata menjadi baris subtitle pendek ala klip vertikal.

    Baris dipecah pada: batas jumlah kata, batas karakter, jeda bicara, atau
    tanda baca akhir kalimat. Sesudahnya baris kerdil disatukan dan waktu
    tampilnya dipanjangkan ke dalam jeda — lihat catatan di atas.
    """
    words = strip_non_speech(words)
    if buang_gumam_aktif is None:
        buang_gumam_aktif = _gumam_dibuang()
    if buang_gumam_aktif:
        words = buang_gumam(words)
    lines: list[dict] = []
    buf: list[Word] = []

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        # Satu baris bisa memuat kata dari dua penutur bila giliran berganti di
        # tengah baris; yang dipakai adalah yang terbanyak, karena satu baris
        # hanya punya satu warna.
        labels = [w["sp"] for w in buf if "sp" in w]
        speaker = max(set(labels), key=labels.count) if labels else 0
        lines.append({
            "start": buf[0]["s"],
            "end": buf[-1]["e"],
            "text": sambung(w["w"] for w in buf),
            "speaker": speaker,
            "words": [{"w": w["w"], "s": w["s"], "e": w["e"]} for w in buf],
        })
        buf = []

    for i, w in enumerate(words):
        buf.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        # Dihitung sadar-aksara: huruf Jepang/Mandarin sepertiga kata dan
        # selebar dua huruf Latin (services/teks.py).
        chars = lebar_teks(x["w"] for x in buf)
        if (bobot_kata(x["w"] for x in buf) >= max_words
                or chars >= max_chars
                or w["w"].endswith(AKHIR_KALIMAT)
                or (nxt and nxt["s"] - w["e"] > max_gap)
                or nxt is None):
            flush()
    flush()
    lines = _merge_runts(lines, max_words=max_words, max_chars=max_chars,
                         max_gap=max_gap)
    return _apply_dwell(lines, limit)


def rebase_segments(segments: list[dict]) -> list[dict]:
    """
    Menghitung offset setiap segmen pada linimasa klip hasil gabungan.

    Segmen kedua yang aslinya dari menit 50 akan muncul tepat setelah segmen
    pertama pada klip jadinya, jadi subtitle harus digeser sesuai.
    """
    out: list[dict] = []
    offset = 0.0
    for seg in segments:
        dur = max(0.0, float(seg["end"]) - float(seg["start"]))
        out.append({"start": float(seg["start"]), "end": float(seg["end"]),
                    "offset": round(offset, 3), "duration": round(dur, 3)})
        offset += dur
    return out


def build_clip_payload(
    candidate: Candidate,
    *,
    words: list[Word],
    sentences: list[Sentence],
    index: int,
    video_title: str = "",
    channel: str = "",
) -> dict[str, Any]:
    """Mengubah kandidat heuristik menjadi klip yang siap dikirim ke UI."""
    segments = [{"start": round(candidate.start, 3), "end": round(candidate.end, 3)}]

    # `subtitles` memakai linimasa KLIP (mulai dari 0) karena itulah yang dipakai
    # pemutar preview dan file ASS saat render. `words` tetap memakai linimasa
    # video asli supaya editor bisa menghitung ulang subtitle ketika pengguna
    # menggeser batas klip atau menambah segmen dari menit lain.
    clip_subtitles, _ = rebuild_subtitles_for_segments(segments, words)
    clip_words = slice_words(words, candidate.start, candidate.end)

    return {
        "clip_id": new_clip_id(),
        "index": index,
        "segments": segments,
        # Dipertahankan agar kode lama yang membaca satu rentang tetap jalan.
        "start_seconds": segments[0]["start"],
        "end_seconds": segments[-1]["end"],
        "duration": round(candidate.duration, 2),
        # Skor ditampilkan 0-100 tapi berasal dari perhitungan nyata 0-1.
        "score": round(candidate.score * 100, 1),
        "score_breakdown": candidate.breakdown,
        "reasons": [REASON_LABELS.get(k, k) for k in candidate.reason_keys],
        "reason_keys": candidate.reason_keys,
        "hook_text": candidate.hook_text,
        # Field berikut hanya terisi bila Gemini ikut menajamkan hasil. UI
        # membedakan alasan terukur (reasons) dari tulisan model (ai_reason).
        # Judul dan tagar SELALU terisi. Sebelumnya keduanya hanya ada bila
        # Gemini ikut menajamkan, jadi klip dari mesin lokal keluar tanpa judul
        # sama sekali — dan judul berkasnya jatuh kembali ke judul video sumber
        # yang sama untuk kelima belas klipnya.
        "title": (getattr(candidate, "suggested_title", "")
                  or suggest_title(candidate.text, video_title)),
        # Gemini kadang menuliskannya tanpa pagar, kadang dengan. Disamakan di
        # satu tempat supaya UI tidak perlu menebak bentuk mana yang datang.
        "hashtags": normalize_hashtags(
            getattr(candidate, "hashtags", [])
            or suggest_hashtags(candidate.text, video_title, channel)),
        "ai_reason": getattr(candidate, "gemini_reason", "") or "",
        # Konteks dari model (JOB-2 F1-1): apa yang perlu diketahui penonton
        # supaya klip ini masuk akal. Kosong untuk klip dari mesin lokal.
        "konteks": getattr(candidate, "konteks", "") or "",
        "transcript_text": candidate.text,
        "subtitles": clip_subtitles,
        "words": [{"w": w["w"], "s": w["s"], "e": w["e"]} for w in clip_words],
        "source": "gemini" if getattr(candidate, "gemini_reason", "") else "heuristic",
    }


def rebuild_subtitles_for_segments(
    segments: list[dict], words: list[Word]
) -> tuple[list[dict], list[Word]]:
    """
    Menyusun ulang subtitle setelah pengguna mengubah batas atau menambah segmen.

    Waktu dikembalikan dalam linimasa KLIP (dimulai dari 0), bukan linimasa
    video asli, karena itulah yang dilihat pemutar dan yang dipakai saat render.
    """
    based = rebase_segments(segments)
    all_lines: list[dict] = []
    all_words: list[Word] = []
    # Kamus koreksi pengguna (services/kamus_koreksi.py): nama yang selalu
    # salah dengar dibetulkan di sini, sekali, untuk pratinjau dan render.
    from .kamus_koreksi import muat as _muat_kamus, terapkan as _koreksi
    kamus = _muat_kamus()

    for seg in based:
        seg_words = slice_words(words, seg["start"], seg["end"])
        shift = seg["offset"] - seg["start"]
        shifted: list[Word] = [
            {"w": w["w"],
             "s": round(max(0.0, w["s"] + shift), 3),
             "e": round(max(0.0, w["e"] + shift), 3),
             # Label penutur ikut berpindah bersama katanya, supaya warna per
             # orang tetap benar setelah batas klip digeser atau potongan dari
             # menit lain disambungkan.
             **({"sp": w["sp"]} if "sp" in w else {})}
            for w in seg_words
        ]
        shifted = _koreksi(shifted, kamus)
        all_words.extend(shifted)
        all_lines.extend(words_to_caption_lines(
            shifted, limit=seg["offset"] + seg["duration"]))

    # Kata penting diusulkan per KLIP, bukan per segmen: batas "paling banyak
    # separuh baris" berlaku untuk klip yang ditonton orang, bukan untuk
    # potongan-potongannya. Lihat services/kata_tekan.py.
    if _kata_tekan_aktif():
        from .kata_tekan import tandai
        all_lines = tandai(all_lines)
    return all_lines, all_words


NAMA_KATA_TEKAN = "subtitle.kata_tekan"


def _kata_tekan_aktif() -> bool:
    """Sakelar di Pengaturan, bawaannya NYALA. Setelan tak terbaca = nyala."""
    try:
        from ..repos import settings as settings_repo
        return (settings_repo.get(NAMA_KATA_TEKAN) or "1").strip() != "0"
    except Exception:
        return True


# --- Judul dan tagar tanpa mengarang ------------------------------------------

# Kata yang tidak pernah jadi tagar. Bukan daftar lengkap bahasa Indonesia —
# hanya kata paling sering yang, kalau ikut, membuat tiap klip bertagar #yang.
_STOP = {
    "yang", "untuk", "dengan", "adalah", "tidak", "sudah", "akan", "bisa",
    "kalau", "karena", "tapi", "juga", "saya", "kamu", "kita", "mereka", "gue",
    "lu", "lo", "aku", "dia", "ini", "itu", "ada", "dari", "pada", "dalam",
    "atau", "jadi", "kayak", "gitu", "banget", "aja", "sih", "nya", "dong",
    "nggak", "enggak", "gak", "iya", "oke", "terus", "sama", "buat", "punya",
    "orang", "waktu", "tahun", "kalo", "emang", "memang", "harus", "lebih",
    "masih", "bikin", "pernah", "kenapa", "gimana", "apa", "siapa", "kapan",
    "mau", "udah", "bilang", "banyak", "sekali", "sangat", "salah", "benar",
    # Ditambahkan setelah melihat tagar yang benar-benar keluar: semuanya kata
    # sambung atau kata umum yang lolos hanya karena sering diucapkan, dan
    # sebagai tagar tidak menggambarkan apa pun. "#selain", "#awal", "#luar"
    # tidak membawa satu penonton pun.
    "selain", "awal", "akhir", "luar", "dalam", "habis", "langsung", "sekarang",
    "apalagi", "sebelum", "sesudah", "setelah", "sampai", "ketika", "begitu",
    "bagus", "gede", "kecil", "cuma", "hanya", "pertama", "kedua", "lagi",
    "sendiri", "semua", "setiap", "antara", "tentang", "menurut", "seperti",
    "misalnya", "contohnya", "intinya", "pokoknya", "soalnya", "makanya",
    "kemarin", "besok", "nanti", "tadi", "banget", "sekitar", "kurang",
    "cerita", "ngomong", "ngomongin", "bicara", "kelihatan", "ngelihat",
}

TITLE_MAX = 70


def _sentences(text: str) -> list[str]:
    """Memecah teks klip jadi kalimat, tanpa membuang apa pun."""
    import re
    parts = re.split(r"(?<=[.?!])\s+", " ".join((text or "").split()))
    return [p.strip() for p in parts if len(p.strip()) >= 12]


def suggest_title(text: str, fallback: str = "") -> str:
    """
    Judul dari kalimat TERBAIK di klip itu, bukan sekadar kalimat pertamanya.

    Tetap kutipan nyata — sistem ini tidak boleh menuliskan kalimat yang tidak
    pernah diucapkan. Yang berubah hanya kalimat mana yang dipilih: kalimat
    pembuka sering berupa sambungan dari kalimat sebelumnya ("Jadi aku yang
    paling gede…"), sementara beberapa detik kemudian ada kalimat yang
    benar-benar menyatakan isi klipnya.

    Dipilih dengan ukuran yang sama yang dipakai mesin klip untuk menilai
    pembuka: pertanyaan, kata pembuka yang menjanjikan sesuatu, angka, dan
    panjang yang pas untuk judul.
    """
    import re

    sents = _sentences(text)
    if not sents:
        body = " ".join((text or "").split())
        return (body or fallback)[:TITLE_MAX].strip()

    def score(sentence: str, index: int) -> float:
        low = sentence.lower()
        v = 0.0
        if "?" in sentence:
            v += 0.9
        for word in ("kenapa", "ternyata", "sebenarnya", "rahasia", "jangan",
                     "faktanya", "ini yang", "banyak orang", "nggak nyangka",
                     "gue kaget", "yang bikin", "salah besar", "paling"):
            if word in low:
                v += 0.7
                break
        if re.search(r"\b\d+\b", sentence):
            v += 0.35
        n = len(sentence)
        # Panjang yang pas: cukup untuk berdiri sendiri, cukup pendek untuk
        # tidak terpotong di daftar YouTube.
        #
        # Kalimat sangat pendek dihukum keras, bukan sekadar diberi nilai kecil.
        # Tanpa itu, "Aduh, kenapa?" menang atas kalimat yang sebenarnya
        # menyatakan isi klip — dua bonus kecil (tanda tanya dan kata "kenapa")
        # cukup mengalahkan selisih nilai panjangnya. Judul yang tidak memberi
        # tahu apa pun tentang isinya bukan judul.
        if n < 20:
            v -= 1.3
        elif n < 30:
            v += 0.45
        elif n <= TITLE_MAX:
            v += 1.0
        else:
            v += 0.25
        # Kalimat awal sedikit diunggulkan: klip yang baik biasanya memang
        # dibuka oleh kalimat yang membuatnya baik.
        v += max(0.0, 0.5 - index * 0.12)
        # Sambungan dari kalimat sebelumnya jarang berdiri sendiri sebagai judul.
        if re.match(r"^(jadi|terus|nah|dan|tapi|karena|yang|atau|kalau)\b", low):
            v -= 0.45
        return v

    best = max(range(len(sents)), key=lambda i: score(sents[i], i))
    body = sents[best].rstrip(".")
    if len(body) > TITLE_MAX:
        cut = body[:TITLE_MAX].rsplit(" ", 1)[0]
        body = (cut or body[:TITLE_MAX]).rstrip(" ,;:-") + "…"
    return body.strip()


def normalize_hashtags(tags) -> list[str]:
    """Selalu berpagar, selalu tanpa spasi, tanpa duplikat."""
    import re
    out: list[str] = []
    for t in tags or []:
        if not isinstance(t, str):
            continue
        clean = re.sub(r"[^0-9A-Za-zÀ-ÿ_]", "", t)
        if len(clean) < 2:
            continue
        tag = f"#{clean}"
        if tag.lower() not in {x.lower() for x in out}:
            out.append(tag)
    return out[:12]


# Topik yang benar-benar dicari orang, dengan kata pemicunya.
#
# Ini BUKAN daftar tagar populer yang ditempel asal — tiap topik hanya ikut bila
# kata pemicunya sungguh diucapkan di klipnya. Tapi ia menjawab kelemahan nyata
# dari mengambil kata tersering: kata tersering di percakapan adalah "kasih",
# "belum", "nanya" — benar-benar diucapkan, dan sama sekali tidak berguna
# sebagai tagar, karena tidak ada yang mencari #belum. Yang dicari orang adalah
# NAMA BIDANGNYA, dan nama itu sering tidak pernah disebut di dalam klipnya.
_TOPIK = {
    "#finansial": ("uang", "duit", "gaji", "investasi", "saham", "nabung",
                   "tabungan", "utang", "cicilan", "modal", "untung", "rugi",
                   "finansial", "keuangan", "miliar", "juta"),
    "#bisnis": ("bisnis", "usaha", "dagang", "jualan", "omzet", "startup",
                "brand", "klien", "karyawan", "perusahaan", "pasar"),
    "#karier": ("kerja", "kantor", "resign", "karier", "atasan", "lamaran",
                "wawancara", "profesi", "jabatan"),
    "#pasangan": ("nikah", "menikah", "pacar", "pacaran", "istri", "suami",
                  "jodoh", "rumahtangga", "pernikahan", "tunangan"),
    "#keluarga": ("anak", "orangtua", "ibu", "ayah", "keluarga", "bayi",
                  "mertua", "adik", "kakak"),
    "#kesehatan": ("dokter", "sakit", "obat", "penyakit", "rumahsakit",
                   "kesehatan", "diet", "olahraga", "mental", "diabetes"),
    "#komedi": ("lucu", "ketawa", "komedi", "standup", "lawak", "jokes",
                "guyon", "receh"),
    "#kuliner": ("makan", "makanan", "masakan", "restoran", "kuliner", "resep",
                 "warung", "kopi", "sushi"),
    "#gaming": ("game", "gaming", "main", "streamer", "esport", "konsol"),
    "#pendidikan": ("kuliah", "sekolah", "kampus", "belajar", "dosen", "skripsi",
                    "beasiswa", "ujian"),
    "#motivasi": ("mimpi", "gagal", "berjuang", "perjuangan", "semangat",
                  "bangkit", "sukses", "mindset"),
    "#teknologi": ("teknologi", "aplikasi", "coding", "program", "komputer",
                   "internet", "digital"),
}

# Kata yang benar-benar diucapkan tapi tidak pernah jadi tagar berguna.
# Semuanya kata kerja atau pengisi percakapan; tidak ada yang mencarinya.
_BUKAN_TAGAR = {
    "kasih", "belum", "nanya", "bilang", "orang", "banget", "emang", "sebenernya",
    "sebenarnya", "kayaknya", "mungkin", "soalnya", "makanya", "terus", "udah",
    "sudah", "pernah", "tetap", "tetep", "masih", "waktu", "sampai", "sampe",
    "punya", "bikin", "buat", "lihat", "liat", "denger", "dengar", "pikir",
    "tanya", "jawab", "cerita", "ngomong", "ngomongin", "gimana", "kenapa",
    "seperti", "misalnya", "contoh", "biasanya", "sekarang", "kemarin", "besok",
    "hidup", "tahun", "bulan", "harus", "pengen", "pengin", "ingin", "coba",
    "cobain", "salah", "benar", "bener", "penting", "susah", "gampang", "banyak",
    "sedikit", "lagi", "dulu", "nanti", "semua", "sendiri", "kadang", "sering",
    "ternyata", "ngobrol", "obrolan", "teman", "temen", "warna", "cuman",
    "cuma", "malah", "justru", "padahal", "pokoknya", "intinya", "akhirnya",
    "awalnya", "biasa", "aneh", "seru", "enak", "bagus", "jelek", "hebat",
    "stand", "kalau", "berarti", "selain", "sekali", "kelihatan", "keliatan",
}


def suggest_hashtags(text: str, video_title: str = "", channel: str = "",
                     limit: int = 8, duration: float = 0.0) -> list[str]:
    """
    Tagar dari kata yang BENAR-BENAR diucapkan di klip itu.

    Diambil dari kata paling sering di klipnya sendiri, bukan dari daftar tagar
    populer. Tagar yang tidak nyambung dengan isinya tidak membantu video naik —
    ia hanya membuat klip terlihat seperti spam, dan itu justru yang dihukum.

    Nama kanal ikut karena ia satu-satunya tagar yang pasti relevan dan pasti
    dicari orang.
    """
    import re
    from collections import Counter

    def slug(word: str) -> str:
        return re.sub(r"[^a-z0-9]", "", word.lower())

    counts: Counter = Counter()
    for w in re.findall(r"[A-Za-zÀ-ÿ']{5,}", text or ""):
        s = slug(w)
        # Lima huruf, bukan empat. Kata pendek dalam bahasa Indonesia hampir
        # selalu kata fungsi, dan menyaringnya lewat daftar henti saja tidak
        # pernah selesai.
        if len(s) >= 5 and s not in _STOP:
            counts[s] += 1

    tags: list[str] = []

    # Penanda format. Ini FAKTA tentang berkasnya, bukan tagar populer yang
    # ditempelkan asal: hasil render memang tegak, dan memang sependek ini.
    # YouTube memakai #shorts untuk menempatkan video di rak Shorts, jadi
    # mencantumkannya pada klip yang memenuhi syarat benar-benar menambah
    # tempat ia bisa muncul — sementara tagar yang tidak nyambung dengan isinya
    # justru menurunkan video.
    if 0 < duration <= 180:
        tags.append("#shorts")

    ch = slug(channel)
    if 3 <= len(ch) <= 22:
        tags.append(f"#{ch}")

    # Bidang bahasannya. Ditaruh SEBELUM kata dari judul dan kata tersering,
    # karena inilah yang benar-benar dicari orang: seseorang mencari #finansial,
    # tidak ada yang mencari #kasih. Tiap topik hanya ikut bila kata pemicunya
    # sungguh diucapkan di klip ini, jadi ia tetap tagar yang jujur.
    lower = (text or "").lower()
    skor_topik: list[tuple[int, str]] = []
    for tag, pemicu in _TOPIK.items():
        n = sum(lower.count(k) for k in pemicu)
        if n >= 2:
            skor_topik.append((n, tag))
    for _n, tag in sorted(skor_topik, reverse=True)[:3]:
        if tag not in tags:
            tags.append(tag)

    # Kata dari judul VIDEO SUMBER dipakai hemat, dan hanya yang berbentuk nama.
    #
    # Dulu tiga kata pertama diambil apa adanya, jadi setiap klip dari satu
    # video membawa tagar yang sama persis — "#kabar #yono #pandu" pada klip
    # yang tidak menyebut Yono sama sekali. Sekarang sebuah nama hanya ikut bila
    # ia juga disebut DI DALAM klipnya.
    from_title = 0
    for w in re.findall(r"[A-Za-zÀ-ÿ']{4,}", video_title or ""):
        sw = slug(w)
        if (len(sw) >= 4 and sw not in _STOP and sw not in _BUKAN_TAGAR
                and f"#{sw}" not in tags and sw in lower):
            tags.append(f"#{sw}")
            from_title += 1
        if from_title >= 2:
            break

    # Kata dari klipnya sendiri, dibatasi DUA.
    #
    # Ambangnya dinaikkan ke empat sebutan dan jumlahnya dibatasi, karena di
    # bawah itu yang lolos hampir selalu kata kerja percakapan. Bobot tagar
    # sekarang ada di daftar topik di atas; kata dari klip hanya menambah
    # kekhususan, dan lima kata acak justru mengencerkan sinyalnya.
    dari_klip = 0
    for word, n in counts.most_common(30):
        if n < 4 or dari_klip >= 2:
            break
        if word in _BUKAN_TAGAR or f"#{word}" in tags:
            continue
        tags.append(f"#{word}")
        dari_klip += 1
        if len(tags) >= limit:
            break

    return tags[:limit]


def baris_siap_pakai(klip: dict, kata_video: Optional[list] = None) -> list[dict]:
    """
    Baris subtitle sebuah klip, SESUDAH semua pembetulan yang dipakai Studio.

    Satu tempat, dipakai dua pemanggil, dan itu alasan ia ada.

    Studio membetulkan baris saat proyek dibuka: membersihkan penanda non-
    ucapan, membangun ulang baris yang lahir dari cue takarir, dan memanjangkan
    waktu tampil yang terlalu pendek. Pemanasan bingkai sebelumnya membaca
    baris MENTAH dari penyimpanan, dan dari baris itu ia menurunkan giliran
    bicara yang ikut masuk ke kunci simpanan rencana bingkai.

    Akibatnya terukur pada video 20 klip milik pemiliknya, 8 Oktober 2026:
    selisih waktu sampai 147 milidetik antara baris mentah dan baris yang
    dipakai Studio. Kuncinya jadi berbeda, dan seluruh pemanasan klip itu
    terbuang: pemanasan melaporkan "bingkai 11 dari 20 siap" sementara tiap
    klip yang dibuka tetap menghitung dari nol. Itu persis keluhannya: "di
    loading klipnya diberitahu sudah ada 11 klip yang diprogress bingkainya,
    tapi klip selanjutnya saya buka malah loading lagi".
    """
    lines = sanitize_caption_lines(klip.get("subtitles") or [])
    utuh = any(" " in (w.get("w") or "")
               for l in lines for w in (l.get("words") or []))
    if kata_video and klip.get("segments") and utuh:
        try:
            baru, _ = rebuild_subtitles_for_segments(klip["segments"], kata_video)
            if baru:
                lines = sanitize_caption_lines(baru)
        except Exception:                            # noqa: BLE001
            pass
    return repair_caption_timing(lines)


def giliran_bicara(baris: list[dict]) -> tuple:
    """
    (mulai, selesai, penutur) dari baris subtitle, bentuk yang dipakai rencana
    bingkai. Dipisahkan supaya kedua pemanggilnya tidak bisa berbeda cara.
    """
    return tuple(
        (float(l["start"]), float(l["end"]), int(l["speaker"]))
        for l in (baris or [])
        if l.get("speaker") is not None and l.get("end") is not None
    )
