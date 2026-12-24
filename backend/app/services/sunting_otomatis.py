"""
Sunting otomatis sekali klik: teaser, punch-in, kata penting, dan efek suara.

Keempat usulan sudah ada sendiri-sendiri (teaser.py, punch.py, kata_tekan.py,
efek_otomatis.py), tapi memakainya satu per satu berarti empat tombol di
empat tab, dan urutannya menentukan: efek suara mengikuti titik punch-in, dan
punch-in mengikuti panjang klip yang berubah begitu teaser dipasang. Modul ini
menyusunnya dalam urutan yang benar, sekali jalan, di server.

Hasilnya tetap USULAN dalam bentuk yang sama dengan masing-masing fitur:
segmen (teaser = segmen pertama), titik punch-in bertanda otomatis, sisipan
suara bertanda otomatis, dan kata bertanda `tekan` di subtitle. Studio yang
menerapkannya, dan semuanya bisa dihapus satu per satu seperti biasa.
"""

from __future__ import annotations

from typing import Optional

from . import efek_otomatis


def geser_waktu(item: list[dict], detik: float, kunci: str = "t") -> list[dict]:
    """Menggeser hal-hal berwaktu klip sejauh `detik` (teaser di depan)."""
    if not detik:
        return list(item or [])
    keluar = []
    for x in item or []:
        try:
            keluar.append({**x, kunci: round(float(x.get(kunci) or 0.0) + detik, 3)})
        except (TypeError, ValueError):
            keluar.append(x)
    return keluar


def rangkai(*, segments: list[dict], teaser: Optional[dict], subtitles: list[dict],
            punch: list[dict], peristiwa: list[dict], pustaka: dict[str, list[dict]],
            durasi: float) -> dict:
    """
    Menyatukan usulan yang sudah dihitung menjadi satu jawaban untuk Studio.

    Semua waktu sudah dalam waktu klip BARU (sesudah teaser, bila ada).
    `pustaka` dari efek_otomatis.pustaka_per_peran.
    """
    momen = efek_otomatis.momen_dari(punch=punch, peristiwa=peristiwa,
                                     subtitles=subtitles, durasi=durasi)
    efek = efek_otomatis.usulkan(momen, pustaka, durasi)
    kata_penting = sum(1 for l in subtitles for w in (l.get("words") or []) if w.get("tekan"))
    return {
        "segments": segments,
        "teaser": teaser,
        "geser": round(teaser["end"] - teaser["start"], 3) if teaser else 0.0,
        "subtitles": subtitles,
        "duration": round(durasi, 3),
        "punch_in": punch,
        "media_layers": efek["layers"],
        "peran_kosong": efek["peran_kosong"],
        "hook_text": (teaser or {}).get("hook_text") or "",
        "ringkasan": {
            "teaser": bool(teaser),
            "punch_in": len(punch),
            "efek": len(efek["layers"]),
            "kata_penting": kata_penting,
        },
    }
