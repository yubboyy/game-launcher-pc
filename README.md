# PS5-Style Game Launcher

Launcher game untuk Windows dengan tampilan ala home screen PS5. Menggabungkan game **Steam** (otomatis terdeteksi) dan game dari **folder lokal**, lengkap dengan artwork resmi yang dicari otomatis.

## Fitur
- Tampilan PS5: deretan ikon game, artwork layar penuh, logo/judul, tombol Mainkan, kartu info
- Artwork otomatis (cover, hero, logo) untuk game baru maupun lama, plus genre & developer
- Dua bahasa: Bahasa Indonesia / English
- Kontrol keyboard, mouse, dan controller PS/Xbox
- Koleksi: Favorit, Dimainkan, Tamat
- Pencarian & Pustaka Game
- Waktu bermain (Steam + pelacak untuk game folder)
- Screenshot dari controller (Share/Create)
- Panggil launcher dari dalam game (tombol PS atau Share + Options)
- Mode konsol: launcher muncul lagi setelah game ditutup, menu Daya (tidur/restart/matikan)
- Profil memakai foto & nama Steam

## Pasang / pulihkan
1. Instal **Python 3.11+** dari python.org (centang *Add Python to PATH*).
2. Clone repo ini, lalu jalankan **`install.bat`**.
3. Edit `config.json` → isi `game_folders` dengan folder game kamu.
4. Buka **Game Launcher** dari Desktop. Pin ke taskbar: cari "Game Launcher" di Start → klik kanan → *Pin to taskbar*.

## Kontrol
| Aksi | Keyboard | Controller |
|---|---|---|
| Pilih | ← → ↑ ↓ | D-pad / stik kiri |
| Mainkan / pilih | Enter | ✕ / A |
| Kembali | Esc | ○ / B |
| Ganti tab | Tab, Q / E | L1 / R1 |
| Cari | Ctrl+F | △ / Y |
| Menu game | — | □ / X |
| Pengaturan | — | Options / Start |
| Screenshot | — | Share / Create (tekan sebentar) |
| Panggil launcher | — | Tombol PS, atau Share + Options |
| Scan ulang / layar penuh | F5 / F11 | — |

## Catatan
- `config.json` berisi data pribadi (termasuk API key) dan **tidak** ikut di-commit. Pakai `config.example.json` sebagai contoh.
- API key SteamGridDB (opsional, gratis): login di steamgriddb.com dengan akun Steam → Preferences → API.
- Jika server Steam diblokir ISP, artwork diambil lewat mirror/proxy publik (`use_proxies`).
