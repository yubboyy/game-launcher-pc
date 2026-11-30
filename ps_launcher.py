"""
PS5-Style Game Launcher  (v3)
Game dari Steam (otomatis) + folder game lokal, tampilan ala home screen PS5.
Artwork (cover, hero, logo) dicari & diunduh otomatis untuk game baru maupun lama.

Kontrol
  Kiri/Kanan, D-pad, stik kiri : pindah pilihan
  Atas/Bawah                   : pindah area (bar atas / deretan game / tombol)
  Enter / A / Cross            : pilih / mainkan
  Esc / B / Circle             : kembali / keluar
  Tab, L1 / R1                 : ganti tab
  Ctrl+F atau /                : cari game
  F5                           : scan ulang
"""
import array
import difflib
import json
import math
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

# pythonw.exe tidak punya konsol: arahkan output ke file agar tidak crash
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"
if sys.platform == "win32":
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor DPI aware
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
SCRIPT_DIR = Path(__file__).resolve().parent
LOG_PATH = SCRIPT_DIR / "launcher_log.txt"
if sys.stdout is None or sys.stderr is None:
    _f = open(LOG_PATH, "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _f
    sys.stderr = sys.stderr or _f

import pygame

try:
    from pygame._sdl2 import controller as sdl_controller
except Exception:  # pragma: no cover
    sdl_controller = None

# ============================================================================
# PENGGAMBARAN ANTI-ALIAS
# pygame.draw.rect(border_radius) & circle bergerigi. Di sini sudut/lingkaran diganti versi halus
# (disupersampel 4x lalu di-cache). Bagian lurus tetap digambar biasa, jadi hampir tanpa biaya.
# ============================================================================
_orig_rect = pygame.draw.rect
_orig_circle = pygame.draw.circle
_AA = {"on": True}
_AA_MASK, _AA_COL = {}, {}


def _white_alpha(surf):
    surf.fill((255, 255, 255, 0), special_flags=pygame.BLEND_RGBA_MAX)     # RGB -> putih, alpha tetap
    return surf


def _corner_quads(r, width):
    key = (r, width)
    q = _AA_MASK.get(key)
    if q is None:
        S = 4
        big = pygame.Surface((2 * r * S, 2 * r * S), pygame.SRCALPHA)
        _orig_rect(big, (255, 255, 255, 255), big.get_rect(), border_radius=r * S)
        if width:
            inner = (2 * r - 2 * width) * S
            _orig_rect(big, (0, 0, 0, 0), (width * S, width * S, inner, inner), border_radius=(r - width) * S)
        small = _white_alpha(pygame.transform.smoothscale(big, (2 * r, 2 * r)))
        q = [small.subsurface(rc).copy() for rc in ((0, 0, r, r), (r, 0, r, r), (0, r, r, r), (r, r, r, r))]
        _AA_MASK[key] = q
    return q


def _tint(mask, color, tag):
    key = (tag, color)
    s_ = _AA_COL.get(key)
    if s_ is None:
        if len(_AA_COL) > 3000:
            _AA_COL.clear()
        s_ = mask.copy()
        s_.fill(color, special_flags=pygame.BLEND_RGBA_MULT)
        _AA_COL[key] = s_
    return s_


def _aa_rect(surface, color, rect, width=0, border_radius=0, *args, **kw):
    if not _AA["on"] or args or kw or border_radius < 3:
        return _orig_rect(surface, color, rect, width, border_radius, *args, **kw)
    r = pygame.Rect(rect)
    rad = min(int(border_radius), r.w // 2, r.h // 2)
    col = pygame.Color(*color) if not isinstance(color, pygame.Color) else color
    has_a = bool(surface.get_flags() & pygame.SRCALPHA)
    if rad < 3 or (has_a and col.a == 0) or (width and width >= rad):
        return _orig_rect(surface, color, rect, width, border_radius)
    c4 = (col.r, col.g, col.b, col.a if has_a else 255)
    q = _corner_quads(rad, width)
    tl, tr, bl, br = (_tint(m, c4, (rad, width, i)) for i, m in enumerate(q))
    if not width:
        _orig_rect(surface, c4[:3] if not has_a else c4, (r.x + rad, r.y, r.w - 2 * rad, r.h))
        if r.h - 2 * rad > 0:
            _orig_rect(surface, c4[:3] if not has_a else c4, (r.x, r.y + rad, rad, r.h - 2 * rad))
            _orig_rect(surface, c4[:3] if not has_a else c4, (r.right - rad, r.y + rad, rad, r.h - 2 * rad))
    else:
        cc = c4[:3] if not has_a else c4
        _orig_rect(surface, cc, (r.x + rad, r.y, r.w - 2 * rad, width))
        _orig_rect(surface, cc, (r.x + rad, r.bottom - width, r.w - 2 * rad, width))
        if r.h - 2 * rad > 0:
            _orig_rect(surface, cc, (r.x, r.y + rad, width, r.h - 2 * rad))
            _orig_rect(surface, cc, (r.right - width, r.y + rad, width, r.h - 2 * rad))
    surface.blit(tl, (r.x, r.y))
    surface.blit(tr, (r.right - rad, r.y))
    surface.blit(bl, (r.x, r.bottom - rad))
    surface.blit(br, (r.right - rad, r.bottom - rad))
    return r


def _aa_circle(surface, color, center, radius, width=0, *args, **kw):
    R = int(round(radius))
    if not _AA["on"] or args or kw or R < 3:
        return _orig_circle(surface, color, center, radius, width, *args, **kw)
    col = pygame.Color(*color) if not isinstance(color, pygame.Color) else color
    has_a = bool(surface.get_flags() & pygame.SRCALPHA)
    if (has_a and col.a == 0) or (width and width >= R):
        return _orig_circle(surface, color, center, radius, width)
    key = ("c", R, width)
    m = _AA_MASK.get(key)
    if m is None:
        S = 4
        big = pygame.Surface((2 * R * S, 2 * R * S), pygame.SRCALPHA)
        _orig_circle(big, (255, 255, 255, 255), (R * S, R * S), R * S)
        if width:
            _orig_circle(big, (0, 0, 0, 0), (R * S, R * S), (R - width) * S)
        m = _white_alpha(pygame.transform.smoothscale(big, (2 * R, 2 * R)))
        _AA_MASK[key] = m
    c4 = (col.r, col.g, col.b, col.a if has_a else 255)
    surface.blit(_tint(m, c4, ("c", R, width)), (int(center[0]) - R, int(center[1]) - R))
    return pygame.Rect(int(center[0]) - R, int(center[1]) - R, 2 * R, 2 * R)


pygame.draw.rect = _aa_rect
pygame.draw.circle = _aa_circle

_NOISE = []


def dither(surf, amp_mask=3):
    """Noise sangat halus (0..3 dari 255) pada permukaan RGB agar gradasi tidak berpita (banding)."""
    if not _NOISE:
        raw = bytes(b & amp_mask for b in os.urandom(192 * 192 * 3))
        _NOISE.append(pygame.image.frombuffer(raw, (192, 192), "RGB").convert())
    tile = _NOISE[0]
    w, h = surf.get_size()
    for y in range(0, h, 192):
        for x in range(0, w, 192):
            surf.blit(tile, (x, y), special_flags=pygame.BLEND_RGB_ADD)
    return surf


def radial_glow(size, center, radius, rgb, peak):
    """Cahaya radial lembut (alpha menurun halus ke tepi), dibuat kecil lalu diperbesar = tanpa tepi tegas."""
    w, h = size
    k = 6
    sw, sh = max(8, w // k), max(8, h // k)
    layer = pygame.Surface((sw, sh), pygame.SRCALPHA)
    cx, cy, r = int(center[0] / k), int(center[1] / k), max(2, int(radius / k))
    steps = 48
    for i in range(steps, 0, -1):
        a = int(peak * (1 - i / steps) ** 1.6)
        if a > 0:
            _orig_circle(layer, (*rgb, a), (cx, cy), max(1, int(r * i / steps)))
    return pygame.transform.smoothscale(layer, (w, h))


# ============================================================================
# KONFIGURASI & PENYIMPANAN
# ============================================================================
DEFAULT_CONFIG = {
    "game_folders": [r"C:\Users\ASUS\Downloads\Game Steam"],
    "fullscreen": True,
    "ui_sounds": True,
    "auto_artwork": True,
    "auto_drives": True,          # baca game di SSD/HDD/flashdisk yang dicolok
    "hide_locked": False,         # sembunyikan game drive yang butuh Steam/Epic tetapi tidak ada di library
    "use_proxies": False,         # opsional: ambil data Steam lewat proxy publik (r.jina.ai) bila server Steam diblokir ISP
    "local_achievements": True,
    "scan_epic": True,            # baca game yang terpasang lewat Epic Games Launcher
    "scan_xbox": True,            # baca game Xbox / Game Pass / Microsoft Store (format GDK)   # baca trofi dari file achievement lokal (mode offline / Steam API emulator open-source)
    "show_hidden": False,
    "hidden": [],
    "language": "id",             # "id" = Bahasa Indonesia, "en" = English
    "favorites": [],
    "status": {},                 # {"id game": "playing" | "done"}
    "display_name": "",
    "avatar_path": "",
    "console_mode": False,        # launcher muncul lagi setelah game ditutup
    "screenshot_dir": "",         # kosong = Pictures\\Game Launcher
    "appid_overrides": {},        # {"Nama Folder": 123456} jika pencocokan otomatis salah
    "exe_overrides": {},          # {game_id: path .exe} jika auto-pilih exe salah
    "name_overrides": {},         # {game_id: "Nama Benar"} jika judul/artwork salah match
    "trusted_drive": [],          # id game drive yang sudah disetujui "tetap jalankan"
    "steamgriddb_api_key": "",    # opsional: artwork untuk game yang tidak ada di Steam
}
CONFIG_PATH = SCRIPT_DIR / "config.json"
CACHE_DIR = SCRIPT_DIR / "cache"
ART_DIR = CACHE_DIR / "art"
META_PATH = CACHE_DIR / "meta.json"
STATS_PATH = SCRIPT_DIR / "recent.json"
APPLIST_PATH = CACHE_DIR / "applist.json"
APPLIST_URL = "https://raw.githubusercontent.com/jsnli/steamappidlist/master/data/games_appid.json"

EXE_BLACKLIST = re.compile(
    r"(unins|uninstall|setup|install|redist|vc_?redist|vcredist|dxsetup|directx|"
    r"crash|report|launcherhelper|helper|updater|update|benchmark|config|"
    r"unitycrashhandler|ue4prereq|prereq|dotnet|physx|easyanticheat|eac|"
    r"battleye|be_service|cefprocess|webhelper|notification|touchup)",
    re.I,
)
STEAM_SKIP = re.compile(
    r"(redistributable|steamworks common|proton|steam linux runtime|"
    r"steamvr|dedicated server|sdk$|soundtrack)",
    re.I,
)
NAME_NOISE = re.compile(
    r"\b(repack|fitgirl|dodi|elamigos|gog|goty|game of the year|deluxe|ultimate|"
    r"complete|definitive|digital|edition|remastered|portable|build\s*\d+|v\d[\w.]*|"
    r"update\s*\d*|x64|x86|win64|pc)\b",
    re.I,
)
IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
_lock = threading.Lock()
NO_WINDOW_FLAG = 0x08000000 if sys.platform == "win32" else 0

# ============================================================================
# BAHASA / LANGUAGE  (Indonesia <-> English)
# ============================================================================
LANG = {"code": "id"}
EN = {
    # beranda
    "Semua": "All", "Folder": "Folder", "Pustaka Game": "Game Library",
    "Lanjutkan petualanganmu": "Continue your adventure", "Siap dimainkan": "Ready to play",
    "Mainkan": "Play", "Belum dimainkan": "Not played yet", "Aktivitas": "Activity",
    "Terakhir dimainkan": "Last played", "Waktu bermain": "Play time", "Lokasi": "Location",
    "Folder lokal": "Local folder",
    "Belum ada game. Atur folder game di Pengaturan → Edit config.json, lalu F5.":
        "No games yet. Set your game folders in Settings → Edit config.json, then press F5.",
    "← → pilih    ↑ ↓ pindah area    Enter mainkan    Ctrl+F cari    Esc menu":
        "← → select    ↑ ↓ move area    Enter play    Ctrl+F search    Esc menu",
    # waktu
    "Belum pernah": "Never", "Baru saja": "Just now", "{} menit lalu": "{} min ago",
    "{} jam lalu": "{} h ago", "{} hari lalu": "{} days ago", "mnt": "min", "j": "h",
    "Pemain": "Player",
    # notifikasi
    "Gagal menjalankan: {}": "Failed to launch: {}", "Memulai {}…": "Starting {}…",
    "{} game ditemukan": "{} games found", "Mencari artwork…": "Looking for artwork…",
    "Launcher akan terbuka saat Windows menyala": "Launcher will open when Windows starts",
    "Autostart dimatikan": "Autostart turned off", "{} disembunyikan": "{} hidden",
    "{} ditampilkan lagi": "{} is visible again",
    "Folder game tidak ditemukan. Cek config.json": "Game folder not found. Check config.json",
    "Hanya tersedia di Windows": "Windows only", "Gagal membuat shortcut startup": "Could not create startup shortcut",
    "Bahasa: Indonesia": "Language: English",
    # pengaturan
    "Pengaturan": "Settings", "Bahasa": "Language", "Mode layar": "Display mode",
    "Layar penuh": "Fullscreen", "Jendela": "Windowed", "Suara navigasi": "Navigation sounds",
    "Aktif": "On", "Mati": "Off", "Ya": "Yes", "Tidak": "No",
    "Cari artwork otomatis": "Find artwork automatically",
    "Tampilkan game tersembunyi": "Show hidden games", "Buka saat Windows menyala": "Open when Windows starts",
    "Scan ulang game": "Rescan games", "Unduh ulang semua artwork": "Re-download all artwork",
    "Buka folder game": "Open game folder", "Edit config.json": "Edit config.json",
    "Keluar dari launcher": "Exit launcher",
    # profil
    "Jumlah game": "Games", "Total waktu bermain": "Total play time",
    "Paling sering dimainkan": "Most played", "Buka Steam": "Open Steam",
    # opsi game
    "Buka lokasi file": "Open file location", "Cari ulang artwork game ini": "Find artwork for this game again",
    "Sembunyikan dari beranda": "Hide from home", "Tampilkan lagi di beranda": "Show on home again",
    "Lihat di Steam": "View on Steam", "Info": "Info",
    # pustaka / cari
    "Cari": "Search", "{} game": "{} games", "Ketik nama game…": "Type a game name…",
    "Tidak ada game yang cocok": "No matching games", "Pilih": "Select", "Kembali": "Back",
    "Artwork {}/{}": "Artwork {}/{}",
    # v4
    "Sedang berjalan": "Running", "Kembali ke game": "Back to game",
    "{} sedang berjalan": "{} is running", "Launcher dipanggil": "Launcher opened",
    "Panggil dari dalam game": "Summon from in-game", "Tombol PS / Share+Options": "PS button / Share+Options",
    "SteamGridDB API key": "SteamGridDB API key", "Terpasang": "Set", "Belum diisi": "Not set",
    "Dapatkan API key (browser)": "Get an API key (browser)",
    "Gratis: steamgriddb.com → Preferences → API → Generate API Key":
        "Free: steamgriddb.com → Preferences → API → Generate API Key",
    "Ctrl+V tempel    Enter simpan    Delete hapus    Esc batal":
        "Ctrl+V paste    Enter save    Delete clear    Esc cancel",
    "Memeriksa API key…": "Checking API key…", "API key valid. Mencari logo & artwork…": "API key valid. Looking for logos & artwork…",
    "API key tidak valid": "Invalid API key", "API key dihapus": "API key removed",
    "Tempel API key di sini…": "Paste your API key here…",
    # v5 - koleksi
    "Favorit": "Favorites", "Dimainkan": "Playing", "Tamat": "Completed",
    "Tambah ke Favorit": "Add to Favorites", "Hapus dari Favorit": "Remove from Favorites",
    "Status": "Status", "Sedang dimainkan": "Playing", "Belum ada status": "No status",
    "Belum ada game di koleksi ini": "No games in this collection yet",
    "Tandai favorit lewat tombol ··· pada game": "Add favorites from a game's ··· menu",
    "Game yang dimainkan 3 minggu terakhir muncul di sini": "Games played in the last 3 weeks show up here",
    "Tandai status Tamat lewat tombol ··· pada game": "Mark games as Completed from the ··· menu",
    "{} ditambahkan ke Favorit": "{} added to Favorites", "{} dihapus dari Favorit": "{} removed from Favorites",
    "Status {}: {}": "{} status: {}",
    # v5 - screenshot
    "Tangkapan layar": "Screenshots", "Belum ada": "None yet", "{} gambar": "{} images",
    "Tekan Share/Create saat bermain": "Press Share/Create while playing",
    "Buka tangkapan layar": "Open screenshots", "Tangkapan layar disimpan": "Screenshot saved",
    "Gagal mengambil tangkapan layar": "Could not take screenshot",
    # v5 - profil
    "Ganti foto profil": "Change profile picture", "Ubah nama": "Change name", "Nama tampilan": "Display name",
    "Foto profil diperbarui": "Profile picture updated", "Ketik nama…": "Type a name…",
    "Enter simpan    Esc batal": "Enter save    Esc cancel", "Nama disimpan": "Name saved",
    "Pilih foto profil": "Choose a profile picture",
    "Pakai foto profil Steam": "Use Steam profile picture",
    "Memindai game…": "Scanning games…",
    "Tidak ada controller": "No controller", "Trofi": "Trophies", "Terbuka {}": "Unlocked {}", "Terkunci {}": "Locked {}",
    "Selesai 100%": "Completed 100%", "Belum ada data trofi": "No trophy data yet",
    "Buka game ini lewat Steam sekali agar tersinkron": "Launch this game via Steam once to sync",
    "Tidak ada trofi di game ini": "This game has no trophies", "Terbaru": "Recent", "Hubungkan lewat USB atau Bluetooth": "Connect via USB or Bluetooth",
    "Baterai: Penuh": "Battery: Full", "Baterai: Sedang": "Battery: Medium", "Baterai: Rendah": "Battery: Low",
    "Baterai: Hampir habis": "Battery: Critical", "Baterai: Kabel USB": "Battery: Wired (USB)",
    "Baterai: tidak tersedia": "Battery: not available", "Ruang kosong": "Free space", "Penyimpanan": "Storage",
    "Lainnya": "Other", "Koleksi": "Collection", "Total: {}": "Total: {}", "Tamat": "Completed",
    "Terbaru": "Recent", "Platinum": "Platinum", "Emas": "Gold", "Perak": "Silver", "Perunggu": "Bronze", "Waktu main": "Play time", "Panel kontrol": "Control panel",
    "Controller terhubung": "Controller connected", "Controller terputus": "Controller disconnected",
    "Baterai controller rendah": "Controller battery low", "{} controller lainnya": "{} more controllers",
    "dari": "of",  "Menyiapkan beranda…": "Preparing home…",
    # v5 - mode konsol & daya
    "Mode konsol": "Console mode", "Muncul lagi setelah game ditutup": "Reappears after a game closes",
    "Daya": "Power", "Mode tidur": "Sleep", "Mulai ulang PC": "Restart PC", "Matikan PC": "Shut down PC",
    "Yakin?": "Are you sure?", "Ya, lanjutkan": "Yes, continue", "Batal": "Cancel",
    "Semua pekerjaan yang belum disimpan akan hilang": "Any unsaved work will be lost",
    "Lanjutkan": "Continue", "Sesi terpanjang": "Longest session", "Belum ada riwayat 7 hari": "No history for the last 7 days",
    "Statistik bermain": "Play statistics", "7 hari terakhir": "Last 7 days", "Rata-rata per hari": "Average per day",
    "{} hari aktif": "{} active days", "14 hari terakhir": "Last 14 days",
    "Riwayat harian mulai tercatat dari sekarang": "Daily history starts being recorded from now",
    "Paling sering dimainkan": "Most played", "Belum ada game yang dimainkan": "No games played yet",
    "Filter": "Filter", "Urut": "Sort", "Nama": "Name", "Terakhir dimainkan": "Last played", "Waktu bermain": "Play time",
    "Ukuran": "Size", "Semua": "All", "Favorit": "Favorites", "Belum dimainkan": "Unplayed", "Tamat": "Completed",
    "Trofi terbuka": "Trophy unlocked", "Game baru ditemukan": "New game found", "Pilih foto profil": "Choose profile picture", "Avatar {}": "Avatar {}", "Foto profil Steam": "Steam profile picture", "Inisial nama": "Name initial", "Pilih dari file…": "Choose from file…", "Enter pilih    Esc kembali": "Enter select    Esc back", "Game Xbox hanya bisa dijalankan di Windows": "Xbox games can only run on Windows", "Trofi {} tidak tersedia di sini": "{} trophies are not available here", "Lihat pencapaian di aplikasi {}": "See achievements in the {} app", "Buka Epic Games Launcher": "Open Epic Games Launcher", "Pasang gratis resmi (Steam)": "Install free, official (Steam)", "Game gratis: pasang resmi, lalu jalankan dari sini": "Free game: install officially, then run from here", "Pilih file .exe": "Choose .exe file", "Folder game tidak ditemukan": "Game folder not found", "Tidak ada file .exe di folder ini": "No .exe file in this folder", "File peluncur diatur: {}": "Launcher file set: {}", "Deteksi otomatis": "Auto-detect", "Kembali ke deteksi otomatis": "Back to auto-detect", "Pilih file yang menjalankan game": "Pick the file that starts the game", "Drive": "Drive", "game ditemukan": "games found", "terhubung, tidak ada game": "connected, no games found", "dilepas": "removed", "game disembunyikan": "games hidden", "Baca game dari SSD/HDD/flashdisk": "Read games from SSD/HDD/USB drives", "Sembunyikan game terkunci (butuh Steam/Epic, tak dimiliki)": "Hide locked games (need Steam/Epic, not owned)", "{} game ditampilkan": "{} games shown", "{} game dihapus dari daftar": "{} games removed from the list",
    "Cadangan dibuat": "Backup created", "Gagal membuat cadangan: {}": "Backup failed: {}", "Belum ada cadangan": "No backups yet",
    "Ya, pulihkan": "Yes, restore", "Pulihkan cadangan?": "Restore backup?",
    "Favorit, status, koleksi & waktu main akan diganti dengan isi cadangan": "Favorites, status, collections & play time will be replaced by the backup",
    "Cadangan dipulihkan": "Backup restored", "Gagal memulihkan: {}": "Restore failed: {}",
    "Cadangkan pengaturan": "Back up settings", "Pulihkan dari cadangan": "Restore from backup", "Buka folder cadangan": "Open backup folder",
    "Belum ada": "None yet", "L1 / Shift+Tab": "L1 / Shift+Tab", "R1 / Tab": "R1 / Tab",
}


def _(text):
    """Terjemahkan teks UI sesuai bahasa aktif."""
    return EN.get(text, text) if LANG["code"] == "en" else text


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path, data):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(path) + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except Exception as e:
        print("Gagal menyimpan", path, e)


def system_lang():
    """'id' bila bahasa tampilan Windows/OS Bahasa Indonesia, selain itu 'en'."""
    try:
        if sys.platform == "win32":
            import ctypes
            return "id" if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x21 else "en"
        import locale
        loc = (locale.getlocale()[0] or os.environ.get("LANG", "")).lower()
        return "id" if loc.startswith(("id", "indonesian")) else "en"
    except Exception:
        return "en"


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    user = read_json(CONFIG_PATH, None)
    if isinstance(user, dict):
        cfg.update(user)
    if not (isinstance(user, dict) and user.get("language")):
        cfg["language"] = system_lang()               # pertama kali: ikuti bahasa Windows
    write_json(CONFIG_PATH, cfg)  # tulis key baru agar mudah diedit
    CFG_FLAGS["local_achievements"] = bool(cfg.get("local_achievements", True))
    return cfg


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s)[:80]


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


TITLE_ALIAS = {"gtav": "Grand Theft Auto V", "gta v": "Grand Theft Auto V", "gta5": "Grand Theft Auto V", "gta 5": "Grand Theft Auto V",
               "gtaiv": "Grand Theft Auto IV", "gta iv": "Grand Theft Auto IV", "gtasa": "Grand Theft Auto: San Andreas",
               "gta sa": "Grand Theft Auto: San Andreas", "rdr2": "Red Dead Redemption 2", "fh4": "Forza Horizon 4", "forzahorizon4": "Forza Horizon 4", "forza horizon 4": "Forza Horizon 4",
               "fh5": "Forza Horizon 5", "forzahorizon5": "Forza Horizon 5", "l4d2": "Left 4 Dead 2", "cs2": "Counter-Strike 2", "pes": "eFootball"}


FREE_TO_PLAY = {   # game gratis: tawarkan pemasangan resmi lewat Steam
    "warframe": ("230410", "Warframe"), "brawlhalla": ("291550", "Brawlhalla"),
    "stumble guys": ("1677740", "Stumble Guys"), "stumbleguys": ("1677740", "Stumble Guys"),
    "sky children of the light": ("2325290", "Sky: Children of the Light"),
    "skychildrenofthelight": ("2325290", "Sky: Children of the Light"),
}
FIXED_APPID = {"grand theft auto v": ("271590", "Grand Theft Auto V"), "red dead redemption 2": ("1174180", "Red Dead Redemption 2"),
               "grand theft auto iv": ("12210", "Grand Theft Auto IV: The Complete Edition"),
               "forza horizon 4": ("1293830", "Forza Horizon 4"), "forza horizon 5": ("1551360", "Forza Horizon 5")}


ROMAN = {"i":1,"ii":2,"iii":3,"iv":4,"v":5,"vi":6,"vii":7,"viii":8,"ix":9,"x":10}

def _seq_num(title):
    """Angka seri di akhir judul (arab atau romawi); None bila tak ada. 'Forza Horizon 4' -> 4, 'GTA V' -> 5."""
    toks = re.findall(r"[a-z0-9]+", title.lower())
    if not toks:
        return None
    t = toks[-1]
    if t.isdigit():
        return int(t)
    return ROMAN.get(t)


def clean_title(name):
    alias = TITLE_ALIAS.get(re.sub(r"[._\-]+", " ", name).strip().lower())
    if alias:
        return alias
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)        # GodOfWar -> God Of War
    s = re.sub(r"[._\-]+", " ", s)
    s = re.sub(r"[\[\(].*?[\]\)]", " ", s)
    s = NAME_NOISE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


# ============================================================================
# STEAM LOKAL
# ============================================================================
def find_steam_path():
    if sys.platform == "win32":
        try:
            import winreg
            for hive, key, val in [
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            ]:
                try:
                    with winreg.OpenKey(hive, key) as k:
                        p = Path(winreg.QueryValueEx(k, val)[0])
                        if p.exists():
                            return p
                except OSError:
                    continue
        except ImportError:
            pass
        for p in [r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"]:
            if Path(p).exists():
                return Path(p)
    else:
        for p in ["~/.steam/steam", "~/.local/share/Steam"]:
            pp = Path(p).expanduser()
            if pp.exists():
                return pp
    return None


def steam_libraries(steam):
    libs = {steam}
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        txt = vdf.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
            libs.add(Path(m.group(1).replace("\\\\", "\\")))
    return [l for l in libs if (l / "steamapps").exists()]


def parse_vdf(text):
    """Parser VDF (format KeyValues Valve) sederhana."""
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text)
    root, stack, key = {}, [], None
    cur = root
    for s, brace in tokens:
        if brace == "{":
            new = {}
            cur[key if key is not None else ""] = new
            stack.append(cur)
            cur, key = new, None
        elif brace == "}":
            cur = stack.pop() if stack else root
            key = None
        elif key is None:
            key = s
        else:
            cur[key] = s
            key = None
    return root


def dig(d, *path):
    for p in path:
        if not isinstance(d, dict):
            return None
        hit = next((v for k, v in d.items() if k.lower() == p.lower()), None)
        d = hit
    return d


def steam_playtime(steam):
    """{appid: (menit_bermain, last_played_ts)} dari localconfig.vdf user Steam terbaru."""
    out = {}
    if not steam:
        return out
    files = list((steam / "userdata").glob("*/config/localconfig.vdf"))
    if not files:
        return out
    f = max(files, key=lambda p: p.stat().st_mtime)
    try:
        data = parse_vdf(f.read_text(encoding="utf-8", errors="ignore"))
        apps = dig(data, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps") or {}
        for appid, info in apps.items():
            if isinstance(info, dict):
                pt = int(info.get("Playtime", info.get("playtime", 0)) or 0)
                lp = int(info.get("LastPlayed", 0) or 0)
                out[appid] = (pt, lp)
    except Exception as e:
        print("localconfig gagal dibaca:", e)
    return out


def steam_profile(steam):
    """Akun Steam yang terakhir login: {'steamid', 'name', 'avatar'} (dari file lokal, tanpa internet)."""
    out = {"steamid": None, "name": None, "avatar": None}
    if not steam:
        return out
    try:
        data = parse_vdf((steam / "config" / "loginusers.vdf").read_text(encoding="utf-8", errors="ignore"))
        users = dig(data, "users") or {}
        pick = None
        for sid, info in users.items():
            if isinstance(info, dict) and (pick is None or str(info.get("MostRecent", "0")) == "1"):
                pick = (sid, info)
        if pick:
            out["steamid"], out["name"] = pick[0], pick[1].get("PersonaName")
            for ext in (".png", ".jpg"):
                p = steam / "config" / "avatarcache" / f"{pick[0]}{ext}"
                if p.exists():
                    out["avatar"] = p
                    break
    except Exception as e:
        print("steam profile:", e)
    return out


def local_steam_art(steam, appid):
    res = {"cover": None, "hero": None, "logo": None}
    if not steam or not appid:
        return res
    cache = steam / "appcache" / "librarycache"
    sub = cache / str(appid)
    want = {
        "cover": ["library_600x900_2x.jpg", "library_600x900.jpg", "library_capsule_2x.jpg", "library_capsule.jpg"],
        "hero": ["library_hero_2x.jpg", "library_hero.jpg"],
        "logo": ["logo_2x.png", "logo.png"],
    }
    for kind, names in want.items():
        for n in names:
            p = cache / f"{appid}_{n}"
            if p.exists():
                res[kind] = p
                break
            if sub.is_dir():
                hit = next(iter(sub.rglob(n)), None)
                if hit:
                    res[kind] = hit
                    break
    return res


# ============================================================================
# SCAN GAME
# ============================================================================
def scan_steam(steam):
    if not steam:
        return []
    games, seen = [], set()
    for lib in steam_libraries(steam):
        for acf in (lib / "steamapps").glob("appmanifest_*.acf"):
            try:
                txt = acf.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            aid = re.search(r'"appid"\s+"(\d+)"', txt)
            name = re.search(r'"name"\s+"([^"]+)"', txt)
            idir = re.search(r'"installdir"\s+"([^"]+)"', txt)
            size = re.search(r'"SizeOnDisk"\s+"(\d+)"', txt)
            if not (aid and name):
                continue
            appid, title = aid.group(1), name.group(1)
            if appid in seen or STEAM_SKIP.search(title):
                continue
            seen.add(appid)
            games.append({
                "id": f"steam:{appid}",
                "title": title,
                "source": "Steam",
                "appid": appid,
                "launch": f"steam://rungameid/{appid}",
                "install": lib / "steamapps" / "common" / idir.group(1) if idir else None,
                "size": int(size.group(1)) if size else None,
            })
    return games


# ============================================================================
# EPIC GAMES & XBOX (Microsoft Store / Game Pass)
# ============================================================================
EPIC_SKIP_CATS = {"plugins", "engines", "digitalextras"}


def epic_manifest_dir():
    base = os.environ.get("ProgramData", r"C:\ProgramData")
    return Path(base) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"


def scan_epic(mdir=None):
    """Game yang terpasang lewat Epic Games Launcher, dari file manifest *.item (JSON). Diluncurkan lewat Epic Launcher
    agar login, cloud save, dan pencapaian Epic tetap berjalan."""
    mdir = Path(mdir) if mdir else epic_manifest_dir()
    games, seen = [], set()
    try:
        items = sorted(mdir.glob("*.item"))
    except OSError:
        return games
    for f in items:
        try:
            j = json.loads(f.read_text("utf-8", "replace"))
        except Exception:
            continue
        if not isinstance(j, dict):
            continue
        app = str(j.get("AppName") or "").strip()
        ns = str(j.get("CatalogNamespace") or "").strip()
        item = str(j.get("CatalogItemId") or "").strip()
        title = str(j.get("DisplayName") or app).strip()
        loc = str(j.get("InstallLocation") or "").strip()
        if not (app and ns and item and title and loc) or app in seen:
            continue
        if j.get("bIsIncompleteInstall") or (j.get("MainGameAppName") and j.get("MainGameAppName") != app):
            continue                                        # unduhan belum selesai, atau DLC
        cats = {str(c.get("path", c) if isinstance(c, dict) else c).lower() for c in (j.get("AppCategories") or [])}
        if cats & EPIC_SKIP_CATS or (cats and "games" not in cats):
            continue                                        # plugin/engine Unreal, bukan game
        install = Path(loc)
        if not install.is_dir():
            continue
        exe = str(j.get("LaunchExecutable") or "").strip()
        seen.add(app)
        games.append({
            "id": f"epic:{app}",
            "title": title,
            "source": "Epic",
            "appid": None,
            "launch": f"com.epicgames.launcher://apps/{ns}%3A{item}%3A{app}?action=launch&silent=true",
            "install": install,
            "size": int(j.get("InstallSize") or 0) or None,
            "exe_name": Path(exe).name.lower() if exe else None,
        })
    return games


XBOX_REG = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"


def _xml_attr(xml, tag, attr):
    m = re.search(r"<(?:\w+:)?%s\b[^>]*?\b%s\s*=\s*\"([^\"]*)\"" % (tag, attr), xml, re.S | re.I)
    return m.group(1).strip() if m else ""


def xbox_packages():
    """[(package_full_name, root_folder)] dari registry pengguna (cepat, tanpa PowerShell)."""
    out = []
    if sys.platform != "win32":
        return out
    try:
        import winreg
        h = winreg.OpenKey(winreg.HKEY_CURRENT_USER, XBOX_REG)
    except OSError:
        return out
    try:
        for i in range(winreg.QueryInfoKey(h)[0]):
            try:
                full = winreg.EnumKey(h, i)
                with winreg.OpenKey(h, full) as k:
                    root = winreg.QueryValueEx(k, "PackageRootFolder")[0]
                out.append((full, root))
            except OSError:
                continue
    finally:
        winreg.CloseKey(h)
    return out


def scan_xbox(packages=None):
    """Game Xbox / Game Pass / Microsoft Store (format GDK: ada MicrosoftGame.config). Diluncurkan lewat Windows
    (shell:AppsFolder), sama seperti dari Start Menu; file .exe-nya dilindungi sehingga tidak bisa dibuka langsung."""
    games, seen = [], set()
    for full, root in (xbox_packages() if packages is None else packages):
        parts = full.split("_")
        if len(parts) < 5 or parts[3]:                     # paket sumber daya (split.scale-150, bahasa) dilewati
            continue
        pfn = f"{parts[0]}_{parts[-1]}"
        if pfn in seen:
            continue
        rootp = Path(root)
        cfg_f = rootp / "MicrosoftGame.config"
        try:
            if not cfg_f.is_file():
                continue
            gcfg = cfg_f.read_text("utf-8", "replace")
        except OSError:
            continue
        man = ""
        try:
            man = (rootp / "AppxManifest.xml").read_text("utf-8", "replace")
        except OSError:
            pass
        app_id = _xml_attr(man, "Application", "Id") or _xml_attr(gcfg, "Executable", "Id") or "Game"
        title = _xml_attr(gcfg, "ShellVisuals", "DefaultDisplayName")
        if not title or title.lower().startswith("ms-resource"):
            m = re.search(r"<DisplayName>([^<]+)</DisplayName>", man)
            title = m.group(1).strip() if m and not m.group(1).lower().startswith("ms-resource") else ""
        if not title:
            title = re.sub(r"([a-z])([A-Z])", r"\1 \2", parts[0].split(".")[-1])
        exe = _xml_attr(gcfg, "Executable", "Name")
        art = {}
        for kind, key in (("cover", "Square480x480Logo"), ("hero", "SplashScreenImage"), ("logo", "StoreLogo")):
            rel = _xml_attr(gcfg, "ShellVisuals", key)
            if rel:
                fp = rootp / rel.replace("/", "\\" if os.sep == "\\" else "/")
                if fp.is_file():
                    art[kind] = fp
        seen.add(pfn)
        games.append({
            "id": f"xbox:{pfn}",
            "title": title,
            "source": "Xbox",
            "appid": None,
            "launch": f"shell:AppsFolder\\{pfn}!{app_id}",
            "install": rootp,
            "size": None,
            "exe_name": Path(exe).name.lower() if exe else None,
            "pkg_art": art,
        })
    return games



LAUNCH_SCRIPT = re.compile(r"^(start|launch|play|run)[-_ ]", re.I)


def pick_launch_script(folder: Path, key):
    """Skrip peluncur (.bat/.cmd) resmi di folder game, mis. start-tModLoader.bat. Hindari versi server/family-share."""
    best = None
    try:
        for f in list(folder.glob("*.bat")) + list(folder.glob("*.cmd")):
            low = f.stem.lower()
            if "server" in low or "familyshare" in low or "config" in low:
                continue
            if LAUNCH_SCRIPT.match(f.name) or (key and key in norm(f.stem)):
                # prioritaskan yang namanya memuat nama folder, lalu yang terpendek
                rank = (1 if key and key in norm(f.stem) else 0, -len(f.stem))
                if best is None or rank > best[0]:
                    best = (rank, f)
    except (PermissionError, OSError):
        pass
    return best[1] if best else None


_WALK_SKIP = {"paks", "content", "data", "assets", "streamingassets", "movies", "videos", "video", "audio",
              "sound", "sounds", "music", "textures", "texture", "soundbanks", "localization", "locale",
              "cache", "logs", "save", "saves", "screenshots", "redist", "_commonredist", "directx", "vcredist"}
_INSPECT_CACHE = {}


def inspect_folder(folder, max_depth=3, max_entries=4000):
    """Satu penelusuran folder game yang DIBATASI (kedalaman & jumlah entri) dan di-cache per mtime.
    Mengembalikan {exes:[(path,size)], sig:bool, scripts:[path]}. Melewati folder aset besar supaya cepat di HDD lambat."""
    folder = Path(folder)
    try:
        key = (str(folder), folder.stat().st_mtime_ns)
    except OSError:
        return {"exes": [], "sig": False, "scripts": []}
    hit = _INSPECT_CACHE.get(key)
    if hit is not None:
        return hit
    exes, scripts, sig = [], [], False
    folder_key = norm(folder.name)
    base = len(folder.parts)
    seen = 0
    try:
        for cur, dirs, files in os.walk(folder):
            d = len(Path(cur).parts) - base
            for dn in dirs:                                   # nama subfolder = penanda (tanpa harus masuk)
                low = dn.lower()
                if low.endswith("_data") or low in GAME_SIG_DIRS:
                    sig = True
            if d >= max_depth:
                dirs[:] = []
            else:                                             # jangan masuk ke folder aset besar (cepat di drive lambat)
                dirs[:] = [dn for dn in dirs if dn.lower() not in _WALK_SKIP and not dn.lower().endswith("_data")]
            for f in files:
                seen += 1
                low = f.lower()
                ext = os.path.splitext(low)[1]
                if low in GAME_SIG_FILES or ext in GAME_SIG_EXT or low.startswith("fmod"):
                    sig = True
                if low.endswith("_install.vdf") or low in ("installscript.vdf", "steam_emu.ini", "steam_api.ini"):
                    sig = True
                if ext == ".exe" and d <= 2 and not EXE_BLACKLIST.search(Path(f).stem):
                    fp = os.path.join(cur, f)
                    try:
                        sz = os.path.getsize(fp)
                    except OSError:
                        sz = 0
                    exes.append((Path(fp), sz, d))
                    if sz >= 30 * 1024 * 1024:
                        sig = True
                    if folder_key and folder_key in norm(Path(f).stem):
                        sig = True
                elif ext in (".bat", ".cmd") and d == 0:
                    scripts.append(Path(os.path.join(cur, f)))
            if seen >= max_entries:                           # batas aman: folder sangat besar tidak ditelusuri habis
                break
    except OSError:
        pass
    res = {"exes": exes, "sig": sig, "scripts": scripts}
    if len(_INSPECT_CACHE) > 4000:
        _INSPECT_CACHE.clear()
    _INSPECT_CACHE[key] = res
    return res


def pick_exe(folder: Path):
    folder = Path(folder)
    info = inspect_folder(folder)
    cands = info["exes"]
    key = norm(folder.name)

    def score(item):
        exe, size, depth = item
        stem = norm(exe.stem)
        match = 1 if key and (key in stem or stem in key) else 0
        return (match, size > 1_000_000, -depth, size)

    best = max(cands, key=score)[0] if cands else None
    best_sz = max(cands, key=score)[1] if cands else 0
    best_matches = best and (key in norm(best.stem) or norm(best.stem) in key) and best_sz > 1_000_000
    if not best_matches:                                      # exe lemah/tidak ada -> coba skrip peluncur resmi (mis. tModLoader .bat)
        for sc in info["scripts"]:
            low = sc.stem.lower()
            if "server" in low or "familyshare" in low or "config" in low:
                continue
            if LAUNCH_SCRIPT.match(sc.name) or (key and key in norm(sc.stem)):
                return sc
    return best


def pick_launch(folder: Path):
    """File peluncur terbaik: .exe utama, atau start-*.bat bila game dijalankan lewat skrip (tModLoader dsb.)."""
    exe = pick_exe(folder)
    try:
        scripts = list(folder.glob("*.bat")) + list(folder.glob("*.cmd"))
    except OSError:
        scripts = []
    start = [s for s in scripts if s.stem.lower().startswith("start")
             and all(w not in s.stem.lower() for w in ("server", "familyshare", "config", "uninstall"))]
    if start:
        k = norm(folder.name)
        if exe is None or (k and k not in norm(exe.stem) and norm(exe.stem) not in k):
            return min(start, key=lambda x: len(x.name))        # start-tModLoader.bat sebelum varian lain
    return exe


def user_art(folder: Path):
    res = {}
    names = {"cover": ["cover", "poster", "boxart"], "hero": ["hero", "background", "bg", "wallpaper"], "logo": ["logo"]}
    if not folder or not folder.is_dir():
        return res
    for kind, ns in names.items():
        for n in ns:
            hit = next((f for f in folder.glob(n + ".*") if f.suffix.lower() in IMG_EXT), None)
            if hit:
                res[kind] = hit
                break
    return res


def scan_folders(folders, steam_installs, only=None):
    games, done = [], set()
    for root in folders:
        root = Path(os.path.expandvars(os.path.expanduser(root)))
        if not root.is_dir():
            continue
        key = str(root.resolve()).lower()
        if key in done:
            continue
        done.add(key)
        for item in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if only and item.name != only:
                continue
            try:
                if item.is_dir():
                    if item.resolve() in steam_installs:
                        continue
                    exe = pick_launch(item)
                    if exe:
                        games.append({
                            "id": f"folder:{norm(item.name)}",
                            "title": item.name,
                            "source": "Folder",
                            "appid": None,
                            "launch": str(exe),
                            "install": item,
                            "size": None,
                        })
                elif item.suffix.lower() in (".exe", ".lnk", ".url") and not EXE_BLACKLIST.search(item.stem):
                    games.append({
                        "id": f"folder:{norm(item.stem)}",
                        "title": item.stem,
                        "source": "Folder",
                        "appid": None,
                        "launch": str(item),
                        "install": None,
                        "size": None,
                    })
            except (PermissionError, OSError):
                continue
    return games


# ---------------------------------------------------------------- drive eksternal (SSD / HDD / flashdisk)
DRIVE_DIRS = ["Games", "Game", "Game Steam", "GameSteam", "Steam Games", "SteamLibrary", "Steam", "Epic Games",
              "GOG Games", "GOG", "PC Games", "Games PC", "Game PC", "My Games", "Permainan"]
DRIVE_SKIP = re.compile(r"^(\$|system volume information|recovery|found\.\d+|config\.msi|msocache|windows|program files|programdata|users|boot|efi)", re.I)


def external_drives():
    """Daftar [(root: Path, label)] untuk drive selain drive sistem (removable & fixed). Windows: ctypes; Linux/mac: /media, /Volumes."""
    out = []
    try:
        if os.name == "nt":
            import ctypes
            k = ctypes.windll.kernel32
            k.SetErrorMode(1)                        # jangan munculkan dialog 'Disk tidak ada' untuk drive kosong
            sysdrive = os.environ.get("SystemDrive", "C:").upper()[:2]
            mask = k.GetLogicalDrives()
            for i in range(26):
                if not mask & (1 << i):
                    continue
                letter = chr(65 + i) + ":"
                root = letter + "\\"
                if letter == sysdrive or k.GetDriveTypeW(root) not in (2, 3):
                    continue
                buf = ctypes.create_unicode_buffer(261)
                label = buf.value if k.GetVolumeInformationW(root, buf, 261, None, None, None, None, 0) else ""
                if os.path.isdir(root):
                    out.append((Path(root), letter + (f" {buf.value}" if buf.value else "")))
        else:
            for base in ("/media", "/run/media", "/Volumes", "/mnt"):
                b = Path(base)
                if not b.is_dir():
                    continue
                for d in sorted(b.iterdir()):
                    subs = [x for x in d.iterdir() if x.is_dir()] if d.is_dir() and d.parent.name in ("media", "run") else []
                    for r in (subs or [d]):
                        if r.is_dir() and os.path.ismount(r):
                            out.append((r, r.name))
    except Exception as e:
        print("drive:", e)
    return out


GAME_SIG_FILES = {"steam_api.dll", "steam_api64.dll", "steam_appid.txt", "unityplayer.dll", "gameassembly.dll", "data.win",
                  "love.dll", "openal32.dll", "eossdk-win64-shipping.dll", "galaxy64.dll", "galaxy.dll", "easyanticheat.exe",
                  "beclient.dll", "beclient_x64.dll", "unitycrashhandler64.exe", "unitycrashhandler32.exe", "steamclient64.dll",
                  "binkw32.dll", "binkw64.dll", "bink2w64.dll", "gameexplorerhelper.dll", "x3daudio1_7.dll", "xinput1_3.dll",
                  "d3dx9_43.dll", "mss32.dll", "wrap_oal.dll", "steam_api.so", "paks"}
GAME_SIG_EXT = {".pak", ".pck", ".bsa", ".ba2", ".assets", ".wad", ".vpk", ".forge", ".rpa", ".arc", ".cpk", ".big", ".rpf",
                ".ucas", ".utoc", ".bundle", ".xp3", ".bank", ".vpp", ".sga", ".dcx", ".sarc"}
GAME_SIG_DIRS = {"binaries", "engine", "paks", "streamingassets", "battleye", "easyanticheat", "bepinex", "mono", "monobleedingedge"}
NOT_GAME_DIR = re.compile(r"^(\$|system volume information|recovery|found\.\d+|config\.msi|msocache|windows|program files|programdata|users|"
                          r"boot|efi|documents?|downloads?|desktop|pictures?|photos?|music|videos?|movies?|backups?|back ?up|drivers?|"
                          r"programs?|software|setup|installers?|tools?|utilit(y|ies)|apps?|appdata|new folder|oppo|piagam|"
                          r"redist\w*|_?commonredist|directx|vcredist\w*|battleye|easyanticheat|eac|\.\w+|update|crashpad|crashreport\w*|__\w+)\b", re.I)


def looks_like_game(folder, depth=3):
    """True bila folder tampak seperti game yang bisa dimainkan: ada .exe (bukan installer/driver) DAN ada ciri game.
    Memakai inspect_folder (dibatasi & di-cache) supaya cepat, termasuk di HDD lambat."""
    info = inspect_folder(folder)
    exe = any(d <= 1 for _p, _s, d in info["exes"])
    return bool(exe and info["sig"])


def has_exe_shallow(folder, depth=2):
    return looks_like_game(folder, depth + 1)


def drive_game_roots(root):
    """Folder di dalam satu drive yang kemungkinan berisi game. Hasilnya (daftar folder, apakah root drive dipindai langsung)."""
    roots = []
    try:
        for name in DRIVE_DIRS:
            d = root / name
            if d.is_dir():
                common = d / "steamapps" / "common"
                roots.append(common if common.is_dir() else d)
        common = root / "steamapps" / "common"
        if common.is_dir():
            roots.append(common)
    except OSError:
        pass
    return roots


def detect_store(folder):
    """Toko asal game di drive: Steam (steam_appid.txt / steam_api), Epic (.egstore). Tanpa lisensi dari toko itu game tidak jalan."""
    out = {}
    try:
        f = Path(folder)
        if (f / ".egstore").is_dir():
            out["store"] = out["drm"] = "epic"
        for cur, dirs, files in os.walk(f):
            if len(Path(cur).parts) - len(f.parts) >= 2:
                dirs[:] = []
            low = {x.lower(): x for x in files}
            if "steam_appid.txt" in low:
                try:
                    aid = (Path(cur) / low["steam_appid.txt"]).read_text(errors="ignore").strip().split()[0]
                    if aid.isdigit():
                        out["store_appid"] = aid
                except (OSError, IndexError):
                    pass
                out["store"] = "steam"
            if "steam_api.dll" in low or "steam_api64.dll" in low:
                out["store"] = out["drm"] = "steam"       # file DRM Steam nyata ada -> butuh Steam
            if any(x.startswith("eossdk") and x.endswith(".dll") for x in low):
                out["store"] = out.setdefault("drm", "epic")  # Epic Online Services
            if out.get("store_appid") and out.get("drm"):
                break
        if f.parent.name.lower() == "common":
            out.setdefault("store", "steam")
    except (OSError, TypeError):
        pass
    return out


def scan_drive_games(drives, steam_installs):
    """Game di drive eksternal. Hanya yang benar-benar bisa dimainkan; folder dokumen, driver, installer, dan backup diabaikan."""
    games, seen = [], set()

    def add(found, letter):
        for g in found:
            if g["id"] not in seen:
                seen.add(g["id"])
                g["drive"] = letter
                g.update(detect_store(g.get("install")))
                games.append(g)

    for root, label in drives:
        letter = label.split()[0]
        named = drive_game_roots(root)
        for r in named:                                        # folder bernama (Games, steamapps\common, dll)
            try:
                if r.name.lower() == "common" and r.parent.name.lower() == "steamapps":
                    add(scan_folders([str(r)], steam_installs), letter)      # pustaka Steam: semua isinya game
                else:                                                         # folder lain: hanya yang benar-benar game
                    for k in sorted(x for x in r.iterdir() if x.is_dir()):
                        if not NOT_GAME_DIR.match(k.name) and looks_like_game(k):
                            add(scan_folders([str(r)], steam_installs, only=k.name), letter)
            except OSError:
                pass
        try:
            items = sorted((x for x in root.iterdir() if x.is_dir() and not NOT_GAME_DIR.match(x.name)), key=lambda p: p.name.lower())
        except OSError:
            continue
        named_set = {str(r.resolve()) for r in named} | {str(r.parent.resolve()) for r in named}
        for item in items:
            try:
                if str(item.resolve()) in named_set:
                    continue
                direct = any(f.suffix.lower() == ".exe" and not EXE_BLACKLIST.search(f.stem) for f in item.iterdir() if f.is_file())
                if direct and looks_like_game(item):           # folder game langsung di root drive (ada .exe game di dalamnya)
                    add(scan_folders([str(item.parent)], steam_installs, only=item.name), letter)
                    continue
                kids = [k for k in item.iterdir() if k.is_dir() and not NOT_GAME_DIR.match(k.name)]
                ok = [k for k in kids if looks_like_game(k)]
                if len(ok) >= 2:                               # pustaka game (mis. 'common'): hanya isi yang benar-benar game
                    for k in ok:
                        add(scan_folders([str(k.parent)], steam_installs, only=k.name), letter)
                elif looks_like_game(item):
                    add(scan_folders([str(item.parent)], steam_installs, only=item.name), letter)
            except OSError:
                continue
    return games


def resolve_art(g, steam):
    """Urutan prioritas: file buatan user di folder game > cache Steam lokal > hasil unduhan."""
    art = {"cover": None, "hero": None, "logo": None}
    dl = ART_DIR / safe_name(g["id"])
    for kind in art:
        hit = next((dl / f"{kind}{e}" for e in (".jpg", ".png") if (dl / f"{kind}{e}").exists()), None)
        art[kind] = hit
    local = local_steam_art(steam, g.get("appid"))
    for kind, p in local.items():
        if p:
            art[kind] = p
    for kind, p in user_art(g.get("install")).items():
        art[kind] = p
    g["_dl_missing"] = [k for k in art if not art[k]]          # untuk pengambil artwork: yang belum ada sungguhan
    for kind, p in (g.get("pkg_art") or {}).items():           # gambar bawaan paket Xbox, hanya bila tak ada yang lebih baik
        if not art.get(kind):
            art[kind] = p
    g.update(art)


LOCAL_SOURCES = ("Folder", "Epic", "Xbox")   # game non-Steam: appid dicocokkan dari judul untuk artwork
STORE_SOURCES = ("Epic", "Xbox")              # punya nama resmi & diluncurkan lewat aplikasi tokonya


def launchable(g):
    """True bila game punya target peluncur yang nyata ada (file .exe/.bat ada, atau lewat Steam/Epic). Tidak menjalankan apa pun."""
    t = g.get("launch")
    if not t:
        return False
    if t.startswith(("steam://", "com.epicgames", "shell:AppsFolder")):
        return True
    try:
        return os.path.exists(t)
    except OSError:
        return False


def scan_all(cfg):
    steam = find_steam_path()
    steam_games = scan_steam(steam)
    installs = set()
    for g in steam_games:
        try:
            if g["install"] and g["install"].exists():
                installs.add(g["install"].resolve())
        except OSError:
            pass
    store_games = []
    if cfg.get("scan_epic", True):
        try:
            store_games += scan_epic()
        except Exception as e:
            print("epic:", e)
    if cfg.get("scan_xbox", True):
        try:
            store_games += scan_xbox()
        except Exception as e:
            print("xbox:", e)
    for g in store_games:
        try:
            installs.add(g["install"].resolve())           # folder ini jangan dibaca ulang sebagai game folder/drive
        except OSError:
            pass
    games = steam_games + store_games + scan_folders(cfg["game_folders"], installs)
    owned = {str(g.get("appid")) for g in steam_games}
    if cfg.get("auto_drives", True):
        have = {g["id"] for g in games}
        games += [g for g in scan_drive_games(external_drives(), installs)
                  if g["id"] not in have and g.get("store_appid") not in owned]
    meta = read_json(META_PATH, {})
    stats = read_json(STATS_PATH, {})
    pt = steam_playtime(steam)
    overrides = {norm(k): str(v) for k, v in cfg.get("appid_overrides", {}).items()}
    for g in games:
        m = meta.get(g["id"], {})
        if g["source"] in LOCAL_SOURCES:
            g["appid"] = overrides.get(norm(g["title"])) or m.get("appid")
            if m.get("size") and not g.get("size"):
                g["size"] = m["size"]
        st = stats.get(g["id"], {})
        if isinstance(st, (int, float)):  # format lama recent.json
            st = {"last": st}
        steam_pt = pt.get(str(g.get("appid")), (0, 0)) if g["source"] == "Steam" else (0, 0)
        g["playtime"] = int(st.get("playtime", 0)) + steam_pt[0] * 60  # detik
        g["last"] = max(float(st.get("last", 0)), steam_pt[1])
        g["best"] = int(st.get("best", 0))
        g["developer"] = m.get("developer")
        g["genre"] = m.get("genre")
        g["display"] = g["title"] if g["source"] in STORE_SOURCES else (m.get("name") or g["title"])
        g["hidden"] = g["id"] in cfg.get("hidden", [])
        resolve_art(g, steam)
    games = [g for g in games if launchable(g)]       # buang game yang berkas peluncurnya hilang/rusak
    if cfg.get("hide_locked"):
        def allowed(g):
            if g["source"] == "Steam" or not g.get("drm"):
                return True                               # game Steam (dimiliki) atau tanpa DRM toko -> tampilkan
            if str(g.get("appid")) in owned or str(g.get("store_appid")) in owned:
                return True                               # dimiliki di Steam
            if norm(g["title"]) in FREE_TO_PLAY or re.sub(r"[._\-]+", " ", g["title"]).strip().lower() in FREE_TO_PLAY:
                return True                               # gratis resmi: bisa dipasang legal
            return False                                  # butuh Steam/Epic tapi tidak dimiliki -> sembunyikan
        games = [g for g in games if allowed(g)]
    games.sort(key=lambda g: (-g["last"], g["display"].lower()))
    return games, steam


# ============================================================================
# PENGAMBIL ARTWORK OTOMATIS
# ============================================================================
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) GameLauncher/3"}
CDN_HOSTS = [
    "https://steamcdn-a.akamaihd.net/steam/apps/{appid}/{file}",
    "https://cdn.akamai.steamstatic.com/steam/apps/{appid}/{file}",
    "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{appid}/{file}",
]
SHARED = "https://shared.akamai.steamstatic.com/store_item_assets/"


def http_get(url, timeout=15):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
            return r.read()
    except Exception:
        return None


def is_image(b):
    return bool(b) and len(b) > 1500 and (b[:3] == b"\xff\xd8\xff" or b[:8] == b"\x89PNG\r\n\x1a\n" or b[:4] == b"RIFF")


class ArtFetcher:
    """Mencari appid + mengunduh cover/hero/logo + info developer di thread terpisah."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.q = queue.Queue()
        self.done = queue.Queue()
        self.busy = 0
        self.total = 0
        self.status = ""
        self._applist = None
        threading.Thread(target=self._worker, daemon=True).start()

    def submit(self, games, force=False, retry=False):
        meta = read_json(META_PATH, {})
        for g in games:
            m = meta.get(g["id"], {})
            missing = g.get("_dl_missing") if "_dl_missing" in g else [k for k in ("cover", "hero", "logo") if not g.get(k)]
            stale = time.time() - m.get("checked", 0) > 3 * 86400
            need_meta = g.get("appid") and not m.get("developer") and not m.get("info_checked")
            if force or (missing and (stale or not m or retry)) or need_meta or (g["source"] in LOCAL_SOURCES and not g.get("size")):
                self.total += 1
                self.busy += 1
                self.q.put((dict(g), force))

    # -------------------- helper jaringan --------------------
    def fetch_image(self, url):
        b = http_get(url)
        if is_image(b):
            return b
        if self.cfg.get("use_proxies", False):
            b = http_get("https://images.weserv.nl/?url=" + urllib.parse.quote(url.split("://", 1)[1], safe="/"), 25)
            if is_image(b):
                return b
        return None

    def store_assets(self, appid):
        inp = {"ids": [{"appid": int(appid)}], "context": {"language": "english", "country_code": "US"},
               "data_request": {"include_assets": True}}
        api = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json=" + urllib.parse.quote(json.dumps(inp))
        for url in [api] + (["https://r.jina.ai/" + api] if self.cfg.get("use_proxies", False) else []):
            b = http_get(url, 25)
            if not b:
                continue
            txt = b.decode("utf-8", "ignore")
            i = txt.find('{"response"')
            if i < 0:
                continue
            try:
                data = json.loads(txt[i:txt.rindex("}") + 1])
                item = data["response"]["store_items"][0]
                return item.get("assets") or {}, item.get("name")
            except Exception:
                continue
        return {}, None

    def applist(self, refresh=False):
        if self._applist is not None and not refresh:
            return self._applist
        if refresh or not APPLIST_PATH.exists():
            self.status = "applist"
            b = http_get(APPLIST_URL, 120)
            if b and b[:1] == b"[":
                APPLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
                APPLIST_PATH.write_bytes(b)
        items = read_json(APPLIST_PATH, [])
        idx = {}
        for it in items:
            try:
                idx.setdefault(norm(it["name"]), (str(it["appid"]), it["name"]))
            except Exception:
                continue
        self._applist = idx
        return idx

    def match_appid(self, title):
        fixed = FIXED_APPID.get(clean_title(title).lower())
        if fixed:
            return fixed
        hit = self._match(title, self.applist())
        # game sangat baru belum ada di daftar lama -> perbarui daftar (maks. 1x per 3 hari)
        if not hit[0] and APPLIST_PATH.exists() and time.time() - APPLIST_PATH.stat().st_mtime > 3 * 86400:
            hit = self._match(title, self.applist(refresh=True))
        return hit

    @staticmethod
    def _match(title, idx):
        if not idx:
            return None, None
        for cand in (title, clean_title(title)):
            k = norm(cand)
            if k in idx:
                return idx[k]
        k = norm(clean_title(title))
        if len(k) < 4:
            return None, None
        pool = [n for n in idx if n[:2] == k[:2]]
        qn = _seq_num(clean_title(title))
        for cand in difflib.get_close_matches(k, pool, n=5, cutoff=0.86):
            aid, name = idx[cand]
            cn = _seq_num(name)
            if qn is not None and cn is not None and qn != cn:   # 'Forza Horizon 4' != 'Forza Horizon 6'
                continue
            return aid, name
        return None, None

    def steamspy(self, appid):
        b = http_get(f"https://steamspy.com/api.php?request=appdetails&appid={appid}", 15)
        try:
            d = json.loads(b)
            return d.get("developer") or None, (d.get("genre") or "").split(",")[0].strip() or None
        except Exception:
            return None, None

    @staticmethod
    def check_sgdb_key(key):
        try:
            req = urllib.request.Request("https://www.steamgriddb.com/api/v2/search/autocomplete/portal",
                                         headers={**UA, "Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return bool(json.loads(r.read()).get("success"))
        except Exception:
            return False

    def sgdb(self, appid, title, kind):
        key = self.cfg.get("steamgriddb_api_key")
        if not key:
            return None
        h = {**UA, "Authorization": f"Bearer {key}"}

        def api(path):
            try:
                req = urllib.request.Request("https://www.steamgriddb.com/api/v2/" + path, headers=h)
                with urllib.request.urlopen(req, timeout=15) as r:
                    return json.loads(r.read())
            except Exception:
                return None

        gid = None
        if appid:
            d = api(f"games/steam/{appid}")
            gid = d and d.get("data", {}).get("id")
        if not gid:
            d = api("search/autocomplete/" + urllib.parse.quote(clean_title(title)))
            gid = d and d.get("data") and d["data"][0]["id"]
        if not gid:
            return None
        path = {"cover": f"grids/game/{gid}?dimensions=600x900", "hero": f"heroes/game/{gid}", "logo": f"logos/game/{gid}"}[kind]
        d = api(path)
        if d and d.get("data"):
            return http_get(d["data"][0]["url"], 25)
        return None

    # -------------------- worker --------------------
    def _worker(self):
        while True:
            g, force = self.q.get()
            try:
                self._process(g, force)
            except Exception as e:
                print("Artwork gagal untuk", g.get("title"), e)
            finally:
                self.busy = max(0, self.busy - 1)
                if self.busy == 0:
                    self.total = 0
                    self.status = ""
                self.done.put(g["id"])

    def _process(self, g, force):
        with _lock:
            meta = read_json(META_PATH, {})
        m = meta.get(g["id"], {})
        self.status = f"Mencari artwork: {g['title']}"
        appid = g.get("appid")
        if not appid and g["source"] in LOCAL_SOURCES:
            appid, name = self.match_appid(g["title"])
            if appid:
                m["appid"], m["name"] = appid, name
        elif appid and g["source"] == "Folder" and not m.get("name"):
            alias = TITLE_ALIAS.get(re.sub(r"[._\-]+", " ", g["title"]).strip().lower())
            if alias:
                m["name"] = alias                              # appid dari override: pakai nama alias yang rapi bila ada
        out = ART_DIR / safe_name(g["id"])
        out.mkdir(parents=True, exist_ok=True)
        have_dl = g.get("_dl_missing")
        need = [k for k in ("cover", "hero", "logo") if force or (k in have_dl if have_dl is not None else not g.get(k))]
        files = {"cover": ["library_600x900_2x.jpg", "library_600x900.jpg"],
                 "hero": ["library_hero_2x.jpg", "library_hero.jpg"],
                 "logo": ["logo_2x.png", "logo.png"]}
        assets = None
        for kind in need:
            data = None
            if appid:
                for f in files[kind]:
                    for host in CDN_HOSTS:
                        data = http_get(host.format(appid=appid, file=f), 12)
                        if is_image(data):
                            break
                        data = None
                    if data:
                        break
                if not data and kind != "logo":
                    if assets is None:
                        assets, _ = self.store_assets(appid)
                    fmt = assets.get("asset_url_format", "")
                    for key in ({"cover": ["library_capsule_2x", "library_capsule"],
                                 "hero": ["library_hero_2x", "library_hero"]}[kind]):
                        if fmt and assets.get(key):
                            data = self.fetch_image(SHARED + fmt.replace("${FILENAME}", assets[key]).split("?")[0])
                            if data:
                                break
                if not data and kind == "logo" and self.cfg.get("use_proxies", False):
                    data = self.fetch_image(f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{appid}/logo.png")
            if not data:
                data = self.sgdb(appid, g["title"], kind)
            if is_image(data):
                ext = ".png" if data[:4] == b"\x89PNG" else ".jpg"
                for old in out.glob(kind + ".*"):
                    old.unlink(missing_ok=True)
                (out / f"{kind}{ext}").write_bytes(data)
        if appid and (force or not m.get("info_checked")):
            dev, genre = self.steamspy(appid)
            m.update({"developer": dev, "genre": genre, "info_checked": time.time()})
        if g["source"] in LOCAL_SOURCES and g.get("install") and not g.get("size") and not m.get("size"):
            m["size"] = folder_size(Path(g["install"]))
        m["checked"] = time.time()
        with _lock:
            meta = read_json(META_PATH, {})
            meta[g["id"]] = {**meta.get(g["id"], {}), **m}
            write_json(META_PATH, meta)


def folder_size(folder: Path):
    total = 0
    for root, _, files in os.walk(folder):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def day_key(ts=None):
    return datetime.fromtimestamp(ts or time.time()).strftime("%Y-%m-%d")


def add_stat(gid, seconds=0, touch=True, count=True):
    """Catat waktu main. count=False: hanya riwayat harian (playtime game Steam dihitung Steam sendiri)."""
    with _lock:
        stats = read_json(STATS_PATH, {})
        st = stats.get(gid, {})
        if isinstance(st, (int, float)):
            st = {"last": st}
        if touch:
            st["last"] = time.time()
        if count:
            st["playtime"] = int(st.get("playtime", 0)) + int(seconds)
        else:
            st.setdefault("playtime", int(st.get("playtime", 0)))
        if seconds > 0:
            days = st.get("days") if isinstance(st.get("days"), dict) else {}
            k = day_key()
            days[k] = int(days.get(k, 0)) + int(seconds)
            if len(days) > 120:
                for old in sorted(days)[:len(days) - 120]:
                    days.pop(old, None)
            st["days"] = days
        stats[gid] = st
        write_json(STATS_PATH, stats)


def add_session(gid, dur):
    """Simpan sesi terpanjang & jumlah sesi per game."""
    with _lock:
        stats = read_json(STATS_PATH, {})
        st = stats.get(gid, {})
        if isinstance(st, (int, float)):
            st = {"last": st}
        st["best"] = max(int(st.get("best", 0)), int(dur))
        st["sessions"] = int(st.get("sessions", 0)) + 1
        stats[gid] = st
        write_json(STATS_PATH, stats)


_STATS_MEMO = {"t": 0.0, "d": {}}


def stats_all():
    """recent.json dengan memo 2 dtk (aman dipanggil tiap frame)."""
    now = time.time()
    if now - _STATS_MEMO["t"] > 2:
        d = read_json(STATS_PATH, None)
        if isinstance(d, dict):
            _STATS_MEMO["d"] = d
        _STATS_MEMO["t"] = now
    return _STATS_MEMO["d"]


def best_of(gid):
    st = stats_all().get(gid)
    return int(st.get("best", 0)) if isinstance(st, dict) else 0


def days_series(n, gid=None):
    """[(date, detik)] n hari terakhir (terlama -> hari ini), untuk satu game atau semua game."""
    st = stats_all()
    out = []
    today = datetime.now().date()
    for i in range(n - 1, -1, -1):
        d = today - timedelta(days=i)
        k = d.strftime("%Y-%m-%d")
        if gid is not None:
            v = int((st.get(gid) or {}).get("days", {}).get(k, 0)) if isinstance(st.get(gid), dict) else 0
        else:
            v = sum(int(x.get("days", {}).get(k, 0)) for x in st.values() if isinstance(x, dict))
        out.append((d, v))
    return out


# ---------------------------------------------------------------- cadangan
BACKUP_DIR = SCRIPT_DIR / "backups"
BACKUP_FILES = [("config.json", CONFIG_PATH), ("recent.json", STATS_PATH), ("meta.json", META_PATH)]


def make_backup(auto=False):
    """Zip berisi config.json (favorit/status/koleksi), recent.json (waktu main), meta.json. Mengembalikan path."""
    import zipfile
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d" if auto else "%Y%m%d-%H%M%S")
    path = BACKUP_DIR / (f"auto-{stamp}.zip" if auto else f"manual-{stamp}.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, src in BACKUP_FILES:
            if Path(src).exists():
                z.write(src, name)
    for prefix, keep in (("auto-", 7), ("manual-", 20)):          # rapikan cadangan lama
        olds = sorted(BACKUP_DIR.glob(prefix + "*.zip"), reverse=True)[keep:]
        for o in olds:
            try:
                o.unlink()
            except OSError:
                pass
    return path


def list_backups():
    if not BACKUP_DIR.exists():
        return []
    return sorted(BACKUP_DIR.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)


def restore_backup(path):
    import zipfile
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        for name, dst in BACKUP_FILES:
            if name in names:
                data = z.read(name)
                json.loads(data.decode("utf-8"))             # pastikan JSON valid sebelum menimpa
                tmp = Path(str(dst) + ".restore")
                tmp.write_bytes(data)
                os.replace(tmp, dst)


def shot_dirname(title):
    t = re.sub(r"[®™©]", "", title)
    t = re.sub(r'[<>:"/\\|?*]+', " ", t)
    return re.sub(r"\s+", " ", t).strip(" .") or "Game"


def screenshot_root(cfg):
    p = cfg.get("screenshot_dir") or str(Path.home() / "Pictures" / "Game Launcher")
    return Path(p)


def shots_for(cfg, title):
    d = screenshot_root(cfg) / shot_dirname(title)
    if not d.is_dir():
        return []
    return sorted((f for f in d.iterdir() if f.suffix.lower() in (".png", ".jpg")), key=lambda f: f.stat().st_mtime, reverse=True)


def take_screenshot(cfg, title):
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab()
        d = screenshot_root(cfg) / shot_dirname(title)
        d.mkdir(parents=True, exist_ok=True)
        path = d / datetime.now().strftime("%Y-%m-%d_%H-%M-%S.png")
        img.save(path)
        return path
    except Exception as e:
        print("screenshot:", e)
        return None


def running_exes():
    try:
        if sys.platform == "win32":
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                 creationflags=NO_WINDOW_FLAG, timeout=15, errors="ignore").stdout
            return {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line.startswith('"')}
        out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, timeout=15).stdout
        return {Path(l.strip()).name.lower() for l in out.splitlines() if l.strip()}
    except Exception:
        return set()


def running_steam_appid():
    if sys.platform != "win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            v = int(winreg.QueryValueEx(k, "RunningAppID")[0])
            return str(v) if v else None
    except Exception:
        return None


class PlayTracker:
    """Mendeteksi game yang sedang berjalan & mencatat waktu bermain game folder
    (juga bila game dibuka di luar launcher, selama launcher ini aktif)."""
    INTERVAL = 10

    def __init__(self):
        self.running = set()
        self.games = []
        self.started = {}
        self.stopped = queue.Queue()   # id game yang baru saja ditutup
        threading.Thread(target=self._loop, daemon=True).start()

    def set_games(self, games):
        self.games = games

    def _loop(self):
        last = time.time()
        while True:
            time.sleep(self.INTERVAL)
            now = time.time()
            delta = min(now - last, self.INTERVAL * 3)
            last = now
            try:
                exes = running_exes()
                sid = running_steam_appid()
                cur = set()
                for g in list(self.games):
                    if g["source"] == "Steam":
                        if sid and g.get("appid") == sid:
                            cur.add(g["id"])
                        continue
                    name = g.get("exe_name")
                    if not name and g["source"] == "Folder" and g["launch"].lower().endswith(".exe"):
                        name = Path(g["launch"]).name.lower()
                    if name and name in exes:
                        cur.add(g["id"])
                for g in list(self.games):
                    if g["id"] in cur and g["source"] != "Steam":
                        g["playtime"] = g.get("playtime", 0) + delta
                        g["last"] = now
                        add_stat(g["id"], delta)
                    elif g["id"] in cur:
                        g["last"] = now
                        add_stat(g["id"], delta, touch=False, count=False)   # riwayat harian saja
                for gid in cur - self.running:
                    self.started[gid] = now
                for gid in self.running - cur:
                    dur = now - self.started.pop(gid, now)
                    if dur > 20:
                        add_session(gid, dur)
                        self.stopped.put(gid)
                self.running = cur
            except Exception as e:
                print("Tracker:", e)


# ============================================================================
# AKSI SISTEM
# ============================================================================
NO_WINDOW = NO_WINDOW_FLAG


def launch(game, on_exit=None):
    target = game["launch"]
    try:
        if target.startswith("shell:AppsFolder"):
            if sys.platform != "win32":
                return _("Game Xbox hanya bisa dijalankan di Windows")
            subprocess.Popen(["explorer.exe", target])          # sama seperti membuka dari Start Menu
        elif target.startswith("com.epicgames"):
            if sys.platform == "win32":
                os.startfile(target)                              # Epic Games Launcher yang menjalankan game
            else:
                subprocess.Popen(["xdg-open", target])
        elif sys.platform == "win32" and (target.startswith("steam://") or target.lower().endswith((".lnk", ".url"))):
            os.startfile(target)
        elif target.startswith("steam://"):
            subprocess.Popen(["xdg-open", target])
        elif sys.platform == "win32" and target.lower().endswith((".bat", ".cmd")):
            proc = subprocess.Popen(["cmd", "/c", target], cwd=str(Path(target).parent))
            if on_exit:
                start = time.time()
                threading.Thread(target=lambda: (proc.wait(), on_exit(time.time() - start)), daemon=True).start()
        elif target.lower().endswith((".bat", ".cmd")):
            proc = subprocess.Popen(["cmd", "/c", target], cwd=str(Path(target).parent),
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0)
            if on_exit:
                start = time.time()
                threading.Thread(target=lambda: (proc.wait(), on_exit(time.time() - start)), daemon=True).start()
        else:
            proc = subprocess.Popen([target], cwd=str(Path(target).parent))
            if on_exit:
                start = time.time()
                threading.Thread(target=lambda: (proc.wait(), on_exit(time.time() - start)), daemon=True).start()
        return None
    except Exception as e:
        return str(e)


def open_path(p):
    try:
        if sys.platform == "win32":
            os.startfile(str(p))
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception as e:
        return str(e)


def startup_link():
    return Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup\Game Launcher.lnk"


def set_startup(enable):
    if sys.platform != "win32":
        return _("Hanya tersedia di Windows")
    lnk = startup_link()
    if not enable:
        lnk.unlink(missing_ok=True)
        return None
    pyw = Path(sys.executable).with_name("pythonw.exe")
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');"
          f"$s.TargetPath='{pyw}';$s.Arguments='\"{Path(__file__).resolve()}\"';"
          f"$s.WorkingDirectory='{SCRIPT_DIR}';$s.IconLocation='{SCRIPT_DIR / 'gamepad.ico'},0';$s.Save()")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=NO_WINDOW, timeout=20)
        return None if lnk.exists() else _("Gagal membuat shortcut startup")
    except Exception as e:
        return str(e)


# ============================================================================
# TROFI / ACHIEVEMENT STEAM (dibaca dari cache lokal Steam, tanpa internet)
# ============================================================================
def parse_bkv(b):
    """Parser KeyValues biner Valve (file appcache/stats/*.bin)."""
    pos = 0
    n = len(b)

    def cstr():
        nonlocal pos
        e = b.index(b"\x00", pos)
        v = b[pos:e].decode("utf-8", "replace")
        pos = e + 1
        return v

    def node():
        nonlocal pos
        d = {}
        while pos < n:
            t = b[pos]
            pos += 1
            if t == 8:
                return d
            k = cstr()
            if t == 0:
                d[k] = node()
            elif t == 1:
                d[k] = cstr()
            elif t in (2, 4, 6):
                d[k] = int.from_bytes(b[pos:pos + 4], "little")
                pos += 4
            elif t == 3:
                d[k] = 0.0
                pos += 4
            elif t in (7, 10):
                d[k] = int.from_bytes(b[pos:pos + 8], "little")
                pos += 8
            elif t == 5:
                e = pos
                while e + 1 < n and not (b[e] == 0 and b[e + 1] == 0):
                    e += 2
                d[k] = b[pos:e].decode("utf-16le", "replace")
                pos = e + 2
            else:
                raise ValueError(f"tipe KV tidak dikenal {t}")
        return d
    return node()


_BKV_MEMO = {}


def parse_bkv_file(path):
    """parse_bkv dengan memo berdasarkan waktu ubah file (hindari parse ulang tiap detik)."""
    key = str(path)
    mt = Path(path).stat().st_mtime
    m = _BKV_MEMO.get(key)
    if m and m[0] == mt:
        return m[1]
    d = parse_bkv(Path(path).read_bytes())
    _BKV_MEMO[key] = (mt, d)
    return d


_ACH_CACHE = {}
_ACH_DIR = CACHE_DIR / "ach"
_ach_q = queue.Queue()
_ach_started = False
_ach_pending = set()
TIERS = [("platinum", (120, 220, 255)), ("gold", (255, 205, 70)), ("silver", (205, 210, 222)), ("bronze", (205, 127, 80))]


def tier_of(pct):
    """Tingkat trofi menurut kelangkaan global (Steam tidak punya Platinum/Emas/Perak/Perunggu)."""
    if pct is None:
        return None
    return 0 if pct < 5 else 1 if pct < 15 else 2 if pct < 40 else 3


def _ach_fetch_schema(appid):
    """Skema + kelangkaan trofi dari halaman komunitas Steam (publik, tanpa API key)."""
    r = urllib.request.urlopen(urllib.request.Request(
        f"https://steamcommunity.com/stats/{appid}/achievements?l=english", headers=UA), timeout=25)
    t = r.read().decode("utf-8", "replace")
    t = re.sub(r'\\(["\\])', r"\1", t)           # buka escape string JS -> JSON mentah
    dec = json.JSONDecoder()
    i = t.find('"groups":[', t.find(f'"appid":{appid},'))
    if i < 0:
        raise ValueError("skema tidak ditemukan")
    groups, _ = dec.raw_decode(t[i + len('"groups":'):])
    j = t.find('"percentages":{')
    pcts = dec.raw_decode(t[j + len('"percentages":'):])[0] if j >= 0 else {}
    items = []
    for gr in groups:
        for a in gr.get("achievements", []):
            if a.get("archived"):
                continue
            k = str(a.get("internal_key"))
            pc = pcts.get(k)
            items.append({"api": a.get("api_name"), "name": a.get("name", ""), "desc": a.get("description", ""),
                          "hidden": bool(a.get("hidden")), "pct": round(pc, 1) if isinstance(pc, (int, float)) else None})
    return items


def _ach_worker():
    while True:
        appid = _ach_q.get()
        try:
            _ACH_DIR.mkdir(parents=True, exist_ok=True)
            f = _ACH_DIR / f"{appid}.json"
            try:
                items = _ach_fetch_schema(appid)
                write_json(f, {"ts": time.time(), "items": items})
            except Exception as e:
                print("ach net:", appid, e)
                old = read_json(f, None)
                write_json(f, {"ts": time.time() - 13 * 86400, "items": (old or {}).get("items", []), "fail": True})
            _ACH_CACHE.pop(appid, None)          # paksa hitung ulang di draw berikutnya
        finally:
            _ach_pending.discard(appid)
            time.sleep(0.4)


def ach_request(appid):
    global _ach_started
    appid = str(appid)
    if appid in _ach_pending:
        return
    _ach_pending.add(appid)
    if not _ach_started:
        _ach_started = True
        threading.Thread(target=_ach_worker, daemon=True).start()
    _ach_q.put(appid)


CFG_FLAGS = {}


def local_unlocks(appid):
    """Trofi terbuka dari file achievement lokal (mode offline): {api_name: unix_time}. Hanya membaca.
    Mendukung format achievements.ini dan format Goldberg/GSE (emulator Steam API open-source untuk main offline/LAN).
    Bisa dimatikan lewat config: local_achievements = false."""
    out = {}
    if not CFG_FLAGS.get("local_achievements", True):
        return out
    pub = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Documents" / "Steam"
    app = os.environ.get("APPDATA", "")
    for ini in list(pub.glob(f"*/{appid}/achievements.ini")):
        try:
            cur = None
            for ln in ini.read_text("utf-8", "replace").splitlines():
                ln = ln.strip()
                if ln.startswith("[") and ln.endswith("]"):
                    cur = ln[1:-1]
                    out.setdefault(cur, 0) if cur != "SteamAchievements" else None
                elif cur and cur != "SteamAchievements" and ln.lower().startswith("achieved=") and ln.endswith("1"):
                    out[cur] = out.get(cur) or 1
                elif cur and ln.lower().startswith("unlocktime="):
                    try:
                        out[cur] = int(ln.split("=", 1)[1])
                    except ValueError:
                        pass
            out = {k: v for k, v in out.items() if v}
        except Exception as e:
            print("ach ini:", e)
    for d in ("Goldberg SteamEmu Saves", "GSE Saves"):
        f = Path(app) / d / appid / "achievements.json"
        if f.exists():
            try:
                for k, v in json.loads(f.read_text("utf-8", "replace")).items():
                    if isinstance(v, dict) and v.get("earned"):
                        out[k] = int(v.get("earned_time") or 1)
            except Exception as e:
                print("ach json:", e)
    return out


def ach_for(steam_path, appid, max_age=5.0):
    """Ringkasan trofi: {'total','unlocked','items','tiers'} atau None bila tak ada data sama sekali.
    Skema+kelangkaan: halaman komunitas Steam (di-cache). Terbuka: cache Steam lokal + file achievement lokal (opsional)."""
    if not appid:
        return None
    appid = str(appid)
    now = time.time()
    ent = _ACH_CACHE.get(appid)
    if ent and now - ent["chk"] < max_age:
        return ent["res"]
    try:
        net = read_json(_ACH_DIR / f"{appid}.json", None)
        if (not net) or now - net.get("ts", 0) > 14 * 86400:
            ach_request(appid)
        schema = [dict(x) for x in (net or {}).get("items", [])]
        got = {}                                           # api_name -> waktu
        # --- cache Steam lokal (bit achievement)
        d = Path(steam_path) / "appcache" / "stats" if steam_path else None
        local_items = []
        if d and (d / f"UserGameStatsSchema_{appid}.bin").exists():
            stats = sorted(d.glob(f"UserGameStats_*_{appid}.bin"), key=lambda p: p.stat().st_mtime, reverse=True)
            sch = parse_bkv_file(d / f"UserGameStatsSchema_{appid}.bin")
            root = sch.get(appid) or next(iter(sch.values()), {})
            cache = parse_bkv_file(stats[0]).get("cache", {}) if stats else {}
            for sid, st in (root.get("stats") or {}).items():
                bits = st.get("bits") if isinstance(st, dict) else None
                if not isinstance(bits, dict):
                    continue
                user = cache.get(sid) if isinstance(cache.get(sid), dict) else {}
                times = user.get("AchievementTimes") if isinstance(user.get("AchievementTimes"), dict) else {}
                data = user.get("data") if isinstance(user.get("data"), int) else 0
                for bit, a in bits.items():
                    if not (isinstance(a, dict) and str(bit).isdigit()):
                        continue
                    disp = a.get("display", {}) if isinstance(a.get("display"), dict) else {}
                    api = a.get("name", f"{sid}.{bit}")
                    ts = times.get(bit, 0)
                    local_items.append({"api": api, "name": disp.get("name", api), "desc": disp.get("desc", ""),
                                        "hidden": bool(a.get("hidden") or disp.get("hidden")), "pct": None})
                    if ts or (data >> int(bit)) & 1:
                        got[api] = int(ts) or 1
        got.update({k: v for k, v in local_unlocks(appid).items() if k not in got})
        if not schema:
            schema = local_items
        else:                                              # lengkapi nama dari skema lokal jika ada
            names = {x["api"]: x for x in local_items}
        if not schema and not got:
            res = None
        else:
            known = {x["api"] for x in schema}
            items = []
            for x in schema:
                x["got"] = x["api"] in got
                x["time"] = got.get(x["api"], 0) if x["got"] else 0
                items.append(x)
            for api, ts in got.items():                    # terbuka tapi tidak ada di skema (belum terunduh)
                if api not in known:
                    items.append({"api": api, "name": api.replace("_", " ").title(), "desc": "", "hidden": False,
                                  "pct": None, "got": True, "time": ts})
            total = len(schema) if schema else None
            tiers = [0, 0, 0, 0]
            for x in items:
                tt = tier_of(x.get("pct"))
                if x["got"] and tt is not None:
                    tiers[tt] += 1
            have_pct = any(x.get("pct") is not None for x in items)
            res = {"total": total, "unlocked": sum(1 for x in items if x["got"]), "items": items,
                   "tiers": tiers if have_pct else None}
        _ACH_CACHE[appid] = {"chk": now, "res": res}
        return res
    except Exception as e:
        print("ach:", appid, e)
        _ACH_CACHE[appid] = {"chk": now, "res": None}
        return None


def ach_text(v):
    """Pilih teks sesuai bahasa aktif dari dict {'english':..., ...} (atau string biasa)."""
    if isinstance(v, dict):
        pref = "indonesian" if LANG["code"] == "id" else "english"
        return v.get(pref) or v.get("english") or next((x for x in v.values() if isinstance(x, str)), "")
    return v or ""



def human_size(n):
    if not n:
        return None
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}" if unit in ("GB", "TB") else f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def human_time(sec):
    if not sec:
        return "—"
    h = sec / 3600
    if h < 1:
        return f"{max(1, int(sec // 60))} {_('mnt')}"
    val = f"{h:.0f}" if h >= 10 else f"{h:.1f}".replace(".0", "")
    return f"{val} {_('j')}"


def human_ago(ts):
    if not ts:
        return _("Belum pernah")
    d = time.time() - ts
    if d < 60:
        return _("Baru saja")
    if d < 3600:
        return _("{} menit lalu").format(int(d // 60))
    if d < 86400:
        return _("{} jam lalu").format(int(d // 3600))
    if d < 86400 * 30:
        return _("{} hari lalu").format(int(d // 86400))
    return datetime.fromtimestamp(ts).strftime("%d %b %Y")


def username():
    try:
        return os.getlogin()
    except Exception:
        return os.environ.get("USERNAME") or os.environ.get("USER") or _("Pemain")


# ============================================================================
# IKON VEKTOR (digambar 4x lalu diperkecil => halus/anti-alias)
# ============================================================================
_icon_cache = {}


def icon(name, size, color=(255, 255, 255)):
    key = (name, size, color)
    if key in _icon_cache:
        return _icon_cache[key]
    _AA["on"] = False
    S = size * 4
    s = pygame.Surface((S, S), pygame.SRCALPHA)
    u = S / 24.0
    c = (*color, 255)
    clear = (0, 0, 0, 0)

    def P(x, y):
        return (int(x * u), int(y * u))

    def line(a, b, w):
        pygame.draw.line(s, c, P(*a), P(*b), max(1, int(w * u)))
        for p in (a, b):
            pygame.draw.circle(s, c, P(*p), int(w * u / 2))

    def ring(cx, cy, r, w):
        pygame.draw.circle(s, c, P(cx, cy), int(r * u))
        pygame.draw.circle(s, clear, P(cx, cy), int((r - w) * u))

    def pad_shape(ox, oy, k):
        R = [(12, 7.1), (14.5, 6.0), (17.2, 5.1), (19.8, 5.9), (21.8, 8.6), (22.9, 12.6), (22.7, 16.6),
             (21.6, 19.2), (19.6, 19.8), (18.0, 18.4), (16.8, 15.9), (15.0, 14.4), (12, 13.9)]
        pts = R + [(24 - x, y) for x, y in reversed(R[1:-1])]
        n = len(pts)
        out = []
        for i in range(n):                                   # Catmull-Rom tertutup -> kurva mulus
            p0, p1, p2, p3 = pts[(i - 1) % n], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
            for t in [j / 10 for j in range(10)]:
                t2, t3 = t * t, t * t * t
                out.append(tuple(0.5 * ((2 * p1[m]) + (-p0[m] + p2[m]) * t + (2 * p0[m] - 5 * p1[m] + 4 * p2[m] - p3[m]) * t2
                                        + (-p0[m] + 3 * p1[m] - 3 * p2[m] + p3[m]) * t3) for m in (0, 1)))
        T = lambda x, y: P(ox + x * k, oy + y * k)
        pygame.draw.polygon(s, c, [T(x, y) for x, y in out])
        # D-pad (plus) di kiri
        dx, dy, arm, th = 6.9, 10.5, 2.4, 0.95
        for (x0, y0, x1, y1) in ((dx - th, dy - arm, dx + th, dy + arm), (dx - arm, dy - th, dx + arm, dy + th)):
            pygame.draw.rect(s, clear, (*T(x0, y0), int((x1 - x0) * k * u), int((y1 - y0) * k * u)), border_radius=max(1, int(0.35 * k * u)))
        # empat tombol bulat di kanan
        bx, by, o = 17.1, 10.5, 1.75
        for ex, ey in ((0, -o), (0, o), (-o, 0), (o, 0)):
            pygame.draw.circle(s, clear, T(bx + ex, by + ey), max(1, int(1.08 * k * u)))

    if name == "search":
        ring(10, 10, 7, 2.3)
        line((15.2, 15.2), (20.5, 20.5), 2.6)
    elif name == "gear":
        pts = []
        for i in range(48):
            a = math.radians(i * 7.5)
            tooth = (i % 6) in (0, 1, 2)
            r = 10.2 if tooth else 7.9
            pts.append(P(12 + math.cos(a) * r, 12 + math.sin(a) * r))
        pygame.draw.polygon(s, c, pts)
        pygame.draw.circle(s, clear, P(12, 12), int(3.4 * u))
    elif name == "user":
        pygame.draw.circle(s, c, P(12, 8), int(4.3 * u))
        pygame.draw.ellipse(s, c, (*P(4, 13.5), int(16 * u), int(14 * u)))
        pygame.draw.rect(s, clear, (0, int(21 * u), S, S))
    elif name == "clock":
        ring(12, 12, 9.5, 2.2)
        line((12, 12), (12, 7), 2.2)
        line((12, 12), (15.5, 13.5), 2.2)
    elif name == "disk":
        pygame.draw.rect(s, c, (*P(3, 6), int(18 * u), int(12 * u)), border_radius=int(2.5 * u))
        pygame.draw.rect(s, clear, (*P(5, 8), int(14 * u), int(4.5 * u)), border_radius=int(1 * u))
        pygame.draw.circle(s, clear, P(17, 15), int(1.3 * u))
    elif name == "usb":                       # flashdisk: lubang gantungan kiri, badan memanjang membulat, konektor USB kanan dengan 2 lubang
        pygame.draw.rect(s, c, (*P(1.0, 8.4), int(5.8 * u), int(7.2 * u)), border_radius=int(2.2 * u))
        pygame.draw.rect(s, clear, (*P(2.6, 10.0), int(2.6 * u), int(4.0 * u)), border_radius=int(1.0 * u))
        pygame.draw.rect(s, c, (*P(5.0, 6.9), int(12.4 * u), int(10.2 * u)), border_radius=int(2.6 * u))
        pygame.draw.rect(s, c, (*P(17.0, 9.0), int(6.0 * u), int(6.0 * u)), border_radius=int(0.7 * u))
        pygame.draw.rect(s, clear, (*P(19.3, 10.1), int(1.5 * u), int(1.3 * u)), border_radius=int(0.3 * u))
        pygame.draw.rect(s, clear, (*P(19.3, 12.6), int(1.5 * u), int(1.3 * u)), border_radius=int(0.3 * u))
    elif name == "folder":
        pygame.draw.polygon(s, c, [P(2.5, 5), P(9.5, 5), P(11.5, 7.5), P(21.5, 7.5), P(21.5, 19.5), P(2.5, 19.5)])
        pygame.draw.rect(s, clear, (*P(4.3, 10), int(15.4 * u), int(7.7 * u)), border_radius=int(1 * u))
    elif name == "dots":
        for x in (4.5, 12, 19.5):
            pygame.draw.circle(s, c, P(x, 12), int(2.6 * u))
    elif name == "play":
        pygame.draw.polygon(s, c, [P(7, 4.5), P(19.5, 12), P(7, 19.5)])
    elif name == "power":
        pygame.draw.arc(s, c, (*P(4, 4.5), int(16 * u), int(16 * u)), math.radians(-50), math.radians(230), int(2.3 * u))
        line((12, 2.8), (12, 11), 2.3)
    elif name == "refresh":
        pygame.draw.arc(s, c, (*P(4, 4), int(16 * u), int(16 * u)), math.radians(20), math.radians(300), int(2.3 * u))
        pygame.draw.polygon(s, c, [P(15, 2.5), P(21, 6.5), P(14.5, 9.5)])
    elif name == "eye_off":
        pygame.draw.ellipse(s, c, (*P(1.5, 6), int(21 * u), int(12 * u)))
        pygame.draw.ellipse(s, clear, (*P(3.7, 8), int(16.6 * u), int(8 * u)))
        pygame.draw.circle(s, c, P(12, 12), int(3 * u))
        pygame.draw.line(s, clear, P(3, 2), P(21, 22), int(4.6 * u))
        line((4, 3), (20, 21), 2.2)
    elif name == "eye":
        pygame.draw.ellipse(s, c, (*P(1.5, 6), int(21 * u), int(12 * u)))
        pygame.draw.ellipse(s, clear, (*P(3.7, 8), int(16.6 * u), int(8 * u)))
        pygame.draw.circle(s, c, P(12, 12), int(3 * u))
    elif name == "monitor":
        pygame.draw.rect(s, c, (*P(2, 3.5), int(20 * u), int(13.5 * u)), border_radius=int(2 * u))
        pygame.draw.rect(s, clear, (*P(4, 5.5), int(16 * u), int(9.5 * u)))
        line((12, 17), (12, 20), 2.2)
        line((7.5, 20.5), (16.5, 20.5), 2.2)
    elif name == "sound":
        pygame.draw.polygon(s, c, [P(3, 9), P(7, 9), P(12, 4.5), P(12, 19.5), P(7, 15), P(3, 15)])
        pygame.draw.arc(s, c, (*P(9, 7.5), int(8 * u), int(9 * u)), math.radians(-60), math.radians(60), int(2 * u))
        pygame.draw.arc(s, c, (*P(8.5, 4), int(13 * u), int(16 * u)), math.radians(-60), math.radians(60), int(2 * u))
    elif name == "image":
        pygame.draw.rect(s, c, (*P(2.5, 4), int(19 * u), int(16 * u)), border_radius=int(2.5 * u))
        pygame.draw.rect(s, clear, (*P(4.5, 6), int(15 * u), int(12 * u)), border_radius=int(1 * u))
        pygame.draw.polygon(s, c, [P(5.5, 17), P(10, 11), P(13.5, 15), P(15.5, 12.5), P(18.5, 17)])
        pygame.draw.circle(s, c, P(15.5, 9), int(1.6 * u))
    elif name == "file":
        pygame.draw.polygon(s, c, [P(5, 2.5), P(14, 2.5), P(19, 7.5), P(19, 21.5), P(5, 21.5)])
        pygame.draw.polygon(s, clear, [P(7, 4.5), P(13, 4.5), P(13, 8.5), P(17, 8.5), P(17, 19.5), P(7, 19.5)])
        for y in (12, 15.5):
            line((9, y), (15, y), 1.8)
    elif name == "rocket":
        line((12, 21), (12, 6), 2.4)
        pygame.draw.polygon(s, c, [P(5.5, 11.5), P(12, 4), P(18.5, 11.5), P(15.5, 11.5), P(12, 7.8), P(8.5, 11.5)])
        line((6, 21), (18, 21), 2.4)
    elif name == "exit":
        pygame.draw.rect(s, c, (*P(3, 3), int(11 * u), int(18 * u)), border_radius=int(2 * u))
        pygame.draw.rect(s, clear, (*P(5, 5), int(7 * u), int(14 * u)))
        line((10, 12), (21, 12), 2.3)
        pygame.draw.polygon(s, c, [P(17.5, 7.5), P(22, 12), P(17.5, 16.5)])
    elif name == "store":
        pygame.draw.rect(s, c, (*P(4, 8), int(16 * u), int(13.5 * u)), border_radius=int(2 * u))
        pygame.draw.arc(s, c, (*P(8, 3), int(8 * u), int(9 * u)), 0, math.pi, int(2 * u))
    elif name == "info":
        ring(12, 12, 9.5, 2.2)
        line((12, 11), (12, 16.5), 2.4)
        pygame.draw.circle(s, c, P(12, 7.6), int(1.5 * u))
    elif name == "library":
        for gx in range(3):
            for gy in range(2):
                pygame.draw.rect(s, c, (*P(3 + gx * 4.3, 3 + gy * 4.3), int(3.2 * u), int(3.2 * u)), border_radius=int(0.6 * u))
        pad_shape(6.8, 7.7, 0.72)                                   # gamepad mini
    elif name == "gamepad":
        pygame.draw.rect(s, c, (*P(2, 7), int(20 * u), int(11 * u)), border_radius=int(5.5 * u))
        line((6, 12.5), (10, 12.5), 1.8)
        line((8, 10.5), (8, 14.5), 1.8)
        pygame.draw.circle(s, (0, 0, 0, 0), P(16, 11), int(1.2 * u))
        pygame.draw.circle(s, (0, 0, 0, 0), P(18, 13.5), int(1.2 * u))
    elif name == "padps":                     # gamepad klasik: siluet mulus (spline), D-pad & 4 tombol bulat
        pad_shape(0.0, 0.0, 1.0)
    elif name == "star":
        pts = []
        for k in range(10):
            a = math.radians(-90 + k * 36)
            r = 10.5 if k % 2 == 0 else 4.4
            pts.append(P(12 + math.cos(a) * r, 12.8 + math.sin(a) * r))
        pygame.draw.polygon(s, c, pts)
    elif name == "flag":
        line((5, 3), (5, 21.5), 2.3)
        pygame.draw.polygon(s, c, [P(5, 3.5), P(19.5, 3.5), P(16, 8.5), P(19.5, 13.5), P(5, 13.5)])
    elif name == "moon":
        pygame.draw.circle(s, c, P(11, 12.5), int(9 * u))
        pygame.draw.circle(s, clear, P(16, 8.5), int(7.6 * u))
    elif name == "key":
        ring(7.5, 12, 5, 2.3)
        line((12.3, 12), (21, 12), 2.4)
        line((18, 12), (18, 15.5), 2.4)
        line((21, 12), (21, 14.5), 2.4)
    elif name == "globe":
        ring(12, 12, 9.6, 2)
        pygame.draw.ellipse(s, c, (*P(7.6, 2.4), int(8.8 * u), int(19.2 * u)), int(1.9 * u))
        line((3, 12), (21, 12), 1.9)
        pygame.draw.arc(s, c, (*P(4, -3), int(16 * u), int(12 * u)), math.radians(200), math.radians(340), int(1.7 * u))
        pygame.draw.arc(s, c, (*P(4, 15), int(16 * u), int(12 * u)), math.radians(20), math.radians(160), int(1.7 * u))
    elif name == "battery":
        pygame.draw.rect(s, c, (*P(2.5, 7), int(17 * u), int(10 * u)), width=int(1.9 * u), border_radius=int(2.4 * u))
        pygame.draw.rect(s, c, (*P(20, 10), int(2 * u), int(4 * u)), border_radius=int(0.8 * u))
        pygame.draw.rect(s, c, (*P(4.6, 9.1), int(4.5 * u), int(5.8 * u)), border_radius=int(0.8 * u))
    elif name == "trophy":
        pygame.draw.rect(s, c, (*P(6.5, 3), int(11 * u), int(8 * u)), border_bottom_left_radius=int(5.5 * u),
                         border_bottom_right_radius=int(5.5 * u))
        pygame.draw.arc(s, c, (*P(2.2, 4), int(6 * u), int(6 * u)), math.radians(90), math.radians(270), int(1.7 * u))
        pygame.draw.arc(s, c, (*P(15.8, 4), int(6 * u), int(6 * u)), math.radians(-90), math.radians(90), int(1.7 * u))
        pygame.draw.rect(s, c, (*P(10.8, 11), int(2.4 * u), int(5 * u)))
        pygame.draw.rect(s, c, (*P(7, 16), int(10 * u), int(2.6 * u)), border_radius=int(1 * u))
        pygame.draw.rect(s, c, (*P(5.5, 18.6), int(13 * u), int(2.6 * u)), border_radius=int(1.2 * u))
    elif name == "check":
        line((5, 12.5), (10, 17.5), 2.6)
        line((10, 17.5), (19.5, 6.5), 2.6)
    img = pygame.transform.smoothscale(s, (size, size))
    _icon_cache[key] = img
    _AA["on"] = True
    return img


# ============================================================================
# SUARA UI (disintesis, tanpa file)
# ============================================================================
class NullSounds:
    enabled = True
    ok = False

    def play(self, name):
        pass


class Sounds:
    def __init__(self, enabled):
        self.enabled = enabled
        self.ok = False
        try:
            pygame.mixer.init(44100, -16, 1, 512)
            self.move = self._tone([(1320, 0.035)], 0.10)
            self.select = self._tone([(880, 0.05), (1320, 0.07)], 0.16)
            self.back = self._tone([(700, 0.05), (520, 0.06)], 0.13)
            self.shutter = self._tone([(2400, 0.02), (1600, 0.05)], 0.22)
            self.boot = self._tone([(523, 0.10), (659, 0.10), (784, 0.10), (1047, 0.32)], 0.10)
            self.ok = True
        except Exception:
            pass

    @staticmethod
    def _tone(parts, vol):
        rate = 44100
        buf = array.array("h")
        for freq, dur in parts:
            n = int(rate * dur)
            for i in range(n):
                env = min(1.0, i / 120) * (1 - i / n) ** 2
                buf.append(int(32767 * vol * env * math.sin(2 * math.pi * freq * i / rate)))
        return pygame.mixer.Sound(buffer=buf.tobytes())

    def play(self, name):
        if self.enabled and self.ok:
            try:
                getattr(self, name).play()
            except Exception:
                pass


# ============================================================================
# TAMPILAN
# ============================================================================
WHITE = (255, 255, 255)
SOFT = (226, 230, 240)
DIM = (160, 168, 186)
BG_DARK = (5, 8, 18)
PANEL = (22, 25, 34)

# Avatar bawaan: gradien + simbol (digambar program, tanpa gambar berhak cipta)
AVATAR_PRESETS = [
    ((47, 128, 255), (122, 64, 255), "padps"), ((255, 94, 98), (255, 170, 60), "power"),
    ((0, 196, 150), (0, 120, 220), "globe"), ((255, 196, 40), (255, 110, 30), "trophy"),
    ((166, 76, 255), (255, 72, 168), "star"), ((40, 52, 80), (90, 110, 160), "moon"),
    ((255, 66, 120), (140, 40, 220), "sound"), ((30, 200, 90), (150, 220, 40), "flag"),
    ((0, 170, 255), (0, 230, 210), "play"), ((255, 120, 70), (220, 40, 90), "key"),
    ((90, 100, 255), (40, 200, 255), "monitor"), ((60, 60, 70), (150, 150, 165), "user"),
]


def preset_avatar(n, d):
    """Avatar bawaan nomor n berdiameter d: lingkaran bergradien diagonal + simbol putih."""
    c1, c2, glyph = AVATAR_PRESETS[n % len(AVATAR_PRESETS)]
    mid = tuple((a + b) // 2 for a, b in zip(c1, c2))
    g = pygame.Surface((2, 2))
    g.set_at((0, 0), c1); g.set_at((1, 0), mid); g.set_at((0, 1), mid); g.set_at((1, 1), c2)
    big = d * 2
    img = pygame.transform.smoothscale(g, (big, big)).convert_alpha()
    mask = pygame.Surface((big, big), pygame.SRCALPHA)
    _orig_circle(mask, (255, 255, 255, 255), (big // 2, big // 2), big // 2)
    img.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    ic = icon(glyph, int(big * 0.5), WHITE)
    sh = icon(glyph, int(big * 0.5), (0, 0, 0))
    sh.set_alpha(60)
    r = ic.get_rect(center=(big // 2, big // 2))
    img.blit(sh, r.move(0, max(1, big // 60)))
    img.blit(ic, r)
    return pygame.transform.smoothscale(img, (d, d))



def lerp(a, b, t):
    return a + (b - a) * t


def font(names, size, bold=False):
    return pygame.font.SysFont(names, max(8, int(size)), bold=bold)


def strip_logo_bg(surf):
    """Hapus latar putih/hitam polos pada logo (yang terhubung ke tepi gambar) agar tampil transparan."""
    try:
        from PIL import Image, ImageChops, ImageDraw, ImageFilter
        w, h = surf.get_size()
        im = Image.frombytes("RGBA", (w, h), pygame.image.tobytes(surf, "RGBA"))
        a = im.getchannel("A")
        if a.getextrema()[0] < 250:  # sudah punya transparansi
            return surf
        rgb = im.convert("RGB")
        corners = [rgb.getpixel(c) for c in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
        if all(min(c) >= 215 for c in corners):
            pass
        elif all(max(c) <= 40 for c in corners):
            pass
        else:
            return surf
        mark = (255, 0, 255)
        work = rgb.copy()
        pts = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
               (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]
        for pt in pts:
            if work.getpixel(pt) != mark:
                ImageDraw.floodfill(work, pt, mark, thresh=48)
        r, g, b = work.split()
        hit = ImageChops.multiply(ImageChops.multiply(r.point(lambda v: 255 if v == 255 else 0),
                                                      g.point(lambda v: 255 if v == 0 else 0)),
                                  b.point(lambda v: 255 if v == 255 else 0))
        if hit.getextrema()[1] == 0:
            return surf
        alpha = hit.point(lambda v: 0 if v else 255)
        alpha = alpha.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
        im.putalpha(alpha)
        out = pygame.image.frombytes(im.tobytes(), (w, h), "RGBA").convert_alpha()
        return out
    except Exception as e:
        print("strip_logo_bg:", e)
        return surf



class Launcher:
    TABS = ["Semua", "Favorit", "Steam", "Folder"]
    TOP_ICONS = ["search", "settings", "panel", "power", "profile"]
    TAB_LABELS = {"Folder": "PC"}   # nama tampilan tab (nama internal tetap)

    def __init__(self, cfg):
        # hanya modul yang dibutuhkan untuk menampilkan jendela; font & suara menyusul di thread latar
        pygame.display.init()
        pygame.font.init()
        try:
            pygame.joystick.init()
        except Exception:
            pass
        self.cfg = cfg
        LANG["code"] = cfg.get("language", "id")
        icon_png = SCRIPT_DIR / "gamepad.png"
        if icon_png.exists():
            try:
                pygame.display.set_icon(pygame.image.load(str(icon_png)))
            except Exception:
                pass
        pygame.display.set_caption("Game Launcher")
        self.t0 = time.time()
        self.cache = {}
        self.open_window()
        self.instant_frame()               # jendela langsung berisi latar (bukan layar hitam)
        self.sounds = NullSounds()
        self._prep_done = False
        self._snd_ready = False
        threading.Thread(target=self._prep_worker, daemon=True).start()
        self.controllers = {}
        self.ctrl_joy_ids = set()
        self.pads = {}              # instance_id -> {"name", "ctrl", "joy"}
        self.started = time.time()
        self._storage = None
        self._pad_poll = 0.0
        self._low_warned = set()
        self.joys = {}
        if sdl_controller:
            try:
                sdl_controller.init()
            except Exception:
                pass
            self.scan_pads()
        self.clock = pygame.time.Clock()
        self.fetcher = ArtFetcher(cfg)
        self.tracker = PlayTracker()
        self.focused = True
        self.pad_down = set()
        self.tab = 0
        self.index = 0
        self.zone = "row"          # "top" | "row" | "actions"
        self.top_index = 0          # 0..len(TABS)-1 = tab, sesudahnya = ikon kanan (TOP_ICONS)
        self.back_down_at = 0
        self.combo_used = False
        self.action_index = 0       # 0 Mainkan, 1 ...
        self.overlay = None
        self.toast = None
        self.axis_state = {}
        self.holds = {}           # arah yang sedang ditahan (stik/D-pad/keyboard) -> pengulangan otomatis
        self.t0 = time.time()
        self.dt = 1 / 60
        self.toast_q = []              # antrean toast (mis. beberapa trofi sekaligus)
        self._tro_seen = {}            # id game -> set trofi yang sudah diketahui
        self._tro_t = 0.0
        self._dec_q = queue.Queue()      # antrean decode gambar di thread latar (cover/hero tetangga)
        self._raw_pre = {}
        self._dec_asked = set()
        threading.Thread(target=self._decoder, daemon=True).start()
        self._auto_q = queue.Queue()   # hasil pindai otomatis dari thread pemantau folder
        self.boot()
        self.start_watcher()

    # ---------------------------------------------------------------- setup
    def open_window(self):
        self.fps_cap = 120
        flags, size = (pygame.FULLSCREEN, (0, 0)) if self.cfg.get("fullscreen", True) else (0, (1600, 900))
        self.screen = None
        try:   # vsync = animasi mulus tanpa patah/sobek (butuh SCALED); dicek, jika aneh kembali ke mode biasa
            want = tuple(pygame.display.get_desktop_sizes()[0]) if flags else size
            scr = pygame.display.set_mode(want, flags | pygame.SCALED, vsync=1)
            if scr.get_size() == want:
                self.screen, self.fps_cap = scr, 240
        except Exception as e:
            print("vsync:", e)
        if self.screen is None:
            self.screen = pygame.display.set_mode(size, flags)
        self.W, self.H = self.screen.get_size()
        self.s = s = min(self.W / 1920, self.H / 1080)
        self.tile = int(104 * s)
        self.tile_sel = int(168 * s)
        self.gap = int(12 * s)
        self.left = int(96 * s)
        self.row_y = int(126 * s)
        self.cache = {}
        self.scroll = 0.0
        self.scales = {}
        self.bg_cur = self.bg_prev = self.bg_for = self.bg_snap = None
        self.bg_fade = 1.0
        self.bg_pad = int(14 * s)         # latar dibuat lebih lebar agar gerak paralaks tidak menampakkan strip hitam di tepi

    def load_fonts(self):
        s = self.s
        ui = "Segoe UI,SF Pro Display,Helvetica,Arial"
        sb = "Segoe UI Semibold,Segoe UI,Arial"
        light = "Segoe UI Light,Segoe UI,Arial"
        black = "Segoe UI Black,Arial Black,Arial"
        f = {
            "tab": font("Segoe UI Bold,Segoe UI,Arial", 36 * s, True),
            "tab_dim": font(light, 36 * s),
            "clock": font(light, 40 * s),
            "sel": font(ui, 32 * s),
            "badge": font(black, 17 * s, True),
            "title": font(black, 96 * s, True),
            "sub": font(ui, 32 * s),
            "subtitle": font("Segoe UI Semilight,Segoe UI Light,Segoe UI,Arial", 40 * s),
            "pill": font(sb, 24 * s),
            "btn": font(sb, 32 * s),
            "card_h": font(sb, 24 * s),
            "card": font(ui, 26 * s),
            "card_big": font(light, 46 * s),
            "menu_h": font(sb, 34 * s),
            "menu": font(ui, 29 * s),
            "menu_v": font(ui, 26 * s),
            "small": font(ui, 22 * s),
            "grid": font(ui, 22 * s),
            "search": font(light, 44 * s),
            "toast": font(ui, 26 * s),
            "initial": font(black, 46 * s, True),
        }
        self.f = f

    def setup_display(self):
        """Dipakai saat ganti layar penuh/jendela: buka ulang jendela + font + vinyet."""
        self.open_window()
        self.load_fonts()
        self.vignette = self.make_vignette()
        self._prep_done = True

    def instant_frame(self):
        """Bingkai pertama secepat mungkin: gradasi biru senada layar loading (tanpa teks/font)."""
        W, H = self.W, self.H
        sw, sh = 48, 27
        small = pygame.Surface((sw, sh))
        for y in range(sh):
            t = y / (sh - 1)
            small.fill((int(lerp(14, 3, t)), int(lerp(30, 6, t)), int(lerp(78, 20, t))), (0, y, sw, 1))
        self._quick_bg = pygame.transform.smoothscale(small, (W, H)).convert()
        self.screen.blit(self._quick_bg, (0, 0))
        pygame.display.flip()

    def _prep_worker(self):
        """Pekerjaan berat di thread latar saat layar loading sudah tampil: font, suara, latar bawaan."""
        try:
            self.load_fonts()
        except Exception as e:
            print("fonts:", e)
        self._prep_done = True
        try:
            snd = Sounds(self.cfg.get("ui_sounds", True))
            self.sounds = snd
            self._snd_ready = True
        except Exception as e:
            print("sounds:", e)
        try:
            self.default_bg()
        except Exception as e:
            print("bg:", e)

    # ---------------------------------------------------------------- layar loading
    def boot(self):
        """Layar pembuka: logo muncul perlahan + indikator memuat, sementara game dipindai di belakang."""
        result = {}

        def work():
            try:
                if not (BACKUP_DIR / f"auto-{datetime.now():%Y%m%d}.zip").exists():
                    make_backup(auto=True)                  # cadangan otomatis harian
            except Exception as e:
                print("backup:", e)
            try:
                result["data"] = scan_all(self.cfg)
                games, steam = result["data"]
                for g in games:                       # kenalan dulu dengan data trofi (parse sekali, di thread latar)
                    if g["source"] not in STORE_SOURCES:
                        ach_for(steam, g.get("appid"), max_age=0)
            except Exception as e:
                print("scan:", e)
                result["data"] = ([], find_steam_path())
        th = threading.Thread(target=work, daemon=True)
        th.start()
        logo_path = next((p for p in (SCRIPT_DIR / "gamepad_512.png", SCRIPT_DIR / "gamepad.png") if p.exists()), None)
        try:
            self._logo = pygame.image.load(str(logo_path)).convert_alpha() if logo_path else icon("gamepad", 256)
            bb = self._logo.get_bounding_rect()
            if bb.w > 0 and bb.h > 0:
                self._logo = self._logo.subsurface(bb).copy()
        except Exception:
            self._logo = icon("gamepad", 256)
        import gc
        gc.collect()
        gc.disable()                  # tanpa jeda GC di tengah animasi
        self.sp_init()
        t0 = time.perf_counter()
        last = t0
        skip = False
        prepared = False
        booted = False
        warm = []
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    pygame.quit()
                    sys.exit(0)
                elif e.type == pygame.MOUSEBUTTONDOWN:
                    self.sp_burst(e.pos)
                    skip = True
                elif e.type == getattr(pygame, "CONTROLLERDEVICEADDED", -1):
                    self.pad_added(e.device_index, silent=True)
                elif e.type == pygame.KEYDOWN or e.type == getattr(pygame, "CONTROLLERBUTTONDOWN", -1) \
                        or e.type == getattr(pygame, "JOYBUTTONDOWN", -1):
                    skip = True
            now = time.perf_counter()
            el = now - t0
            dt = min(0.05, now - last)
            last = now
            if not booted and self._snd_ready:
                booted = True
                self.sounds.play("boot")
            done = not th.is_alive() and self._prep_done
            if done and not prepared:
                prepared = True
                self.vignette = self.make_vignette()
                self.rescan(first=True, data=result.get("data"))
                warm = self.warm_tasks()
            self.draw_splash(el, done, dt)
            pygame.display.flip()
            # pemanasan beranda dicicil per frame (cover/latar didekode di balik layar loading)
            budget = time.perf_counter() + 0.009
            while warm and time.perf_counter() < budget:
                try:
                    warm.pop(0)()
                except Exception as ex:
                    print("warm:", ex)
            self.clock.tick(self.fps_cap)
            if done and prepared and not warm and (el >= 3.0 or (skip and el >= 0.9)):
                break
        # transisi sinematik: kamera "menembus" logo -> layar loading membesar & memudar, beranda terungkap
        snap = self.screen.copy()                  # bingkai terakhir layar loading
        cx, cy = self.W // 2, int(self.H * 0.44)
        self.t0 = time.time()
        W, H = self.W, self.H
        dur = 1.1
        f0 = time.perf_counter()
        last = f0
        while True:
            now = time.perf_counter()
            k = (now - f0) / dur
            if k >= 1:
                break
            self.dt = max(0.001, min(0.05, now - last))
            last = now
            pygame.event.pump()
            ease_o = 1 - (1 - k) ** 3                          # keluar: cepat lalu melambat
            ease_i = k * k * (3 - 2 * k)                       # halus
            self.draw()
            # beranda sedikit "mendarat" dari agak besar -> normal (gelap di awal, terang di akhir)
            # layar loading: membesar ke arah logo sambil memudar
            z = 1.0 + 0.18 * ease_o
            sw, sh = int(W * z), int(H * z)
            layer = pygame.transform.smoothscale(snap, (sw, sh))
            ox = int(cx - (cx * z))
            oy = int(cy - (cy * z))
            layer.set_alpha(int(255 * (1 - ease_i) ** 1.3))
            self.screen.blit(layer, (ox, oy))
            # gelombang cahaya dari logo
            if k < 0.85:
                kk = k / 0.85
                self.sp_ring(cx, cy, (80 + 900 * (1 - (1 - kk) ** 2.2)) * self.s, 170 * (1 - kk) ** 1.3, max(2, int(4 * self.s)))
                self.sp_ring(cx, cy, (40 + 640 * (1 - (1 - kk) ** 2.2)) * self.s, 90 * (1 - kk) ** 1.3, max(1, int(2 * self.s)))
            pygame.display.flip()
            self.clock.tick(self.fps_cap)
        self.t0 = time.time()
        gc.enable()

    def warm_tasks(self):
        """Daftar pekerjaan kecil untuk 'memanaskan' beranda selagi layar loading tampil."""
        s = self.s
        tasks = []
        games = self.games[:10]
        for g in games:
            for k in ("cover", "hero", "logo"):
                if g.get(k):
                    tasks.append(lambda p=g[k]: self.load(p))
        sel = self.sel
        if sel:
            tasks.append(lambda: self.bg_img(sel))
            tasks.append(lambda: self.logo_img(sel, int(600 * s), int(220 * s)))
        tasks.append(lambda: self.default_bg())

        def offscreen():
            real = self.screen
            self.screen = pygame.Surface((self.W, self.H)).convert()
            try:
                self.draw()
                self.draw()
            finally:
                self.screen = real
        tasks.append(offscreen)
        return tasks

    # --- layar loading interaktif -------------------------------------------------
    SP_COLORS = [(64, 224, 176), (255, 90, 110), (70, 150, 255), (255, 130, 200)]

    def sp_init(self):
        import random
        from pygame import gfxdraw
        self._gfx = gfxdraw
        W, H, s = self.W, self.H, self.s
        self._sp = {"parts": [], "rings": [], "ripples": [], "prog": 0.0, "mx": W / 2.0, "my": H / 2.0,
                    "ring_t": 0.0, "rnd": random}
        self._sp_cache = {}
        # --- aset digambar SEKALI (bukan tiap frame) supaya animasi tetap mulus
        # logo ukuran penuh (dihaluskan 1x); animasi hanya rotozoom
        lw, lh = self._logo.get_size()
        tw = int(400 * s)
        self._sp_logo = pygame.transform.smoothscale(self._logo, (tw, max(1, round(tw * lh / lw))))
        # cahaya lembut (satu gambar, denyutnya lewat alpha)
        r = int(290 * s)
        glow = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
        for k in range(48, 0, -1):
            pygame.draw.circle(glow, (60, 140, 255, max(1, int(7 * (1 - k / 48) ** 1.3))), (r, r), int(r * k / 48))
        self._sp_glow = glow
        # huruf judul
        self._sp_glyphs = None            # dibuat begitu font siap (font dimuat di thread latar)
        # titik partikel awal
        for _i in range(40):
            self._sp["parts"].append(self.sp_particle(True))

    def sp_particle(self, anywhere=False, pos=None, burst=False):
        r = self._sp["rnd"]
        W, H = self.W, self.H
        z = r.uniform(0.35, 1.0)
        p = {"x": r.uniform(0, W), "y": r.uniform(0, H) if anywhere else H + 50, "z": z,
             "kind": r.randrange(4), "col": self.SP_COLORS[r.randrange(4)], "rot": r.uniform(0, 360),
             "vr": r.uniform(-35, 35), "sz": int(r.uniform(22, 42) * z), "vx": 0.0,
             "vy": -r.uniform(16, 36) * z, "life": None, "ph": r.uniform(0, 6.28)}
        if burst and pos:
            ang = r.uniform(0, math.tau)
            sp = r.uniform(180, 460)
            p.update(x=pos[0], y=pos[1], vx=math.cos(ang) * sp, vy=math.sin(ang) * sp, life=1.0, z=1.0,
                     sz=int(r.uniform(18, 30)), vr=r.uniform(-240, 240))
        return p

    def sp_burst(self, pos):
        sp = self._sp
        sp["ripples"].append([pos[0], pos[1], 0.0])
        for _i in range(16):
            sp["parts"].append(self.sp_particle(burst=True, pos=pos))
        self.sounds.play("select")

    def sp_shape(self, kind, size, col):
        """Sprite simbol (digambar 4x lalu dihaluskan = tepi anti-alias), di-cache per jenis/ukuran/warna."""
        key = (kind, size, col)
        c = self._sp_cache
        if key in c:
            return c[key]
        n = size * 2
        K = 4
        big = pygame.Surface((n * K, n * K), pygame.SRCALPHA)
        m, r, w = n * K // 2, size * K / 2, max(3, int(size * K / 9))
        colr = (*col, 255)
        if kind == 0:
            pts = [(m, m - r), (m + r * 0.87, m + r * 0.5), (m - r * 0.87, m + r * 0.5)]
            pygame.draw.polygon(big, colr, pts, w)
            for q in pts:
                pygame.draw.circle(big, colr, q, w // 2)
        elif kind == 1:
            pygame.draw.circle(big, colr, (m, m), int(r * 0.85), w)
        elif kind == 2:
            d = r * 0.72
            pygame.draw.line(big, colr, (m - d, m - d), (m + d, m + d), w)
            pygame.draw.line(big, colr, (m - d, m + d), (m + d, m - d), w)
            for q in ((m - d, m - d), (m + d, m + d), (m - d, m + d), (m + d, m - d)):
                pygame.draw.circle(big, colr, q, w // 2)
        else:
            d = r * 0.72
            pygame.draw.rect(big, colr, (m - d, m - d, d * 2, d * 2), w, border_radius=w // 2)
        surf = pygame.transform.smoothscale(big, (n, n))
        c[key] = surf
        return surf

    def sp_ring(self, cx, cy, rad, alpha, width):
        """Lingkaran anti-alias beralpha langsung ke layar (tanpa membuat surface baru)."""
        g = self._gfx
        col = (120, 180, 255, max(0, min(255, int(alpha))))
        for dr in range(width):
            g.aacircle(self.screen, int(cx), int(cy), int(rad + dr), col)

    def draw_splash(self, el, done, dt=1 / 60):
        s = self.s
        sp = self._sp
        W, H = self.W, self.H
        ease = lambda x: 1 - (1 - max(0.0, min(1.0, x))) ** 3
        smooth = lambda x: (lambda t: t * t * (3 - 2 * t))(max(0.0, min(1.0, x)))
        full = self.cache.get(("bg", "__default__"))
        if full is None:
            self.screen.blit(self._quick_bg, (0, 0))
        else:
            if "bg_t" not in sp:
                sp["bg_t"] = el
            ka = smooth((el - sp["bg_t"]) / 0.7)
            if ka < 1:
                self.screen.blit(self._quick_bg, (0, 0))
                full.set_alpha(int(255 * ka))
                self.screen.blit(full, (0, 0))
                full.set_alpha(255)
            else:
                self.screen.blit(full, (0, 0))
        mx, my = pygame.mouse.get_pos()
        k = 1 - math.exp(-dt * 7)                       # peredam bergantung waktu (bukan frame)
        sp["mx"] += (mx - sp["mx"]) * k
        sp["my"] += (my - sp["my"]) * k
        nx, ny = sp["mx"] / W - 0.5, sp["my"] / H - 0.5
        fade_in = ease(el / 1.2)
        # --- partikel simbol PS
        keep = []
        free = 0
        R = 180 * s
        for p in sp["parts"]:
            dx, dy = p["x"] - mx, p["y"] - my
            d2 = dx * dx + dy * dy
            if d2 < R * R and d2 > 1:
                d = math.sqrt(d2)
                f = (1 - d / R) ** 2 * 900 * dt
                p["vx"] += dx / d * f
                p["vy"] += dy / d * f
            damp = math.exp(-dt * (0.9 if p["life"] is None else 3.2))
            p["vx"] *= damp
            if p["life"] is None:
                p["vy"] += (-22 * p["z"] - p["vy"]) * (1 - math.exp(-dt * 1.2))   # kembali melayang naik
                free += 1
            else:
                p["vy"] *= damp
                p["life"] -= dt * 0.85
                if p["life"] <= 0:
                    continue
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["rot"] += p["vr"] * dt
            if p["life"] is None and (p["y"] < -60 or p["x"] < -80 or p["x"] > W + 80):
                p = self.sp_particle()
            keep.append(p)
            al = (150 * p["z"] if p["life"] is None else 235 * p["life"]) * fade_in
            if p["life"] is None:
                al *= 0.8 + 0.2 * math.sin(el * 1.7 + p["ph"])
            sh = self.sp_shape(p["kind"], p["sz"], p["col"])
            sh = pygame.transform.rotozoom(sh, p["rot"], 1.0)
            sh.set_alpha(int(al))
            self.screen.blit(sh, sh.get_rect(center=(p["x"] - nx * 70 * p["z"] * s, p["y"] - ny * 46 * p["z"] * s)))
        sp["parts"] = keep
        # --- logo
        a = ease(el / 0.9)
        cx = W / 2 - nx * 28 * s
        cy = H * 0.44 - ny * 20 * s + math.sin(el * 1.8) * 8 * s
        sp["ring_t"] += dt
        if sp["ring_t"] > 1.6 and el > 0.5:
            sp["ring_t"] = 0.0
            sp["rings"].append(0.0)
        live = []
        for t in sp["rings"]:
            t += dt / 2.4
            if t < 1:
                live.append(t)
                self.sp_ring(cx, cy, (150 + 360 * ease(t)) * s, 85 * (1 - t) ** 1.6 * a, max(2, int(2.5 * s)))
        sp["rings"] = live
        pulse = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(el * 2.4))
        self._sp_glow.set_alpha(int(255 * a * pulse))
        self.screen.blit(self._sp_glow, self._sp_glow.get_rect(center=(int(cx), int(cy))))
        zoom = 0.82 + 0.18 * ease(el / 1.0) + 0.012 * math.sin(el * 2.4)
        logo = pygame.transform.rotozoom(self._sp_logo, -nx * 7 + math.sin(el * 1.3) * 1.4, zoom)
        logo.set_alpha(int(255 * a))
        self.screen.blit(logo, logo.get_rect(center=(int(cx), int(cy))))
        # --- riak klik
        live = []
        for rp in sp["ripples"]:
            rp[2] += dt / 0.95
            if rp[2] < 1:
                live.append(rp)
                e = ease(rp[2])
                self.sp_ring(rp[0], rp[1], (14 + 250 * e) * s, 200 * (1 - rp[2]) ** 1.4, max(2, int(3 * s)))
                self.sp_ring(rp[0], rp[1], (6 + 170 * e) * s, 110 * (1 - rp[2]) ** 1.4, max(1, int(2 * s)))
        sp["ripples"] = live
        # --- judul huruf demi huruf
        if self._sp_glyphs is None and self._prep_done:
            self._sp_glyphs = [self.text("tab", ch) for ch in "Game Launcher"]
            sp["gt"] = max(0.5, el)
        glyphs = self._sp_glyphs or []
        tw = sum(g.get_width() for g in glyphs)
        x = cx - tw / 2
        ty = cy + logo.get_height() / 2 + 40 * s
        g0 = sp.get("gt", 0.5)
        for i, g in enumerate(glyphs):
            kk = ease((el - g0 - i * 0.05) / 0.5)
            if kk > 0:
                g.set_alpha(int(255 * kk))
                self.screen.blit(g, (int(x), int(ty + (1 - kk) * 18 * s)))
            x += g.get_width()
        # --- bilah kemajuan
        target = 1.0 if done else min(0.88, 0.12 + el * 0.3)
        sp["prog"] += (target - sp["prog"]) * (1 - math.exp(-dt * 3.5))
        la = smooth((el - 0.9) / 0.5)
        if la > 0:
            bw, bh = int(380 * s), max(5, int(6 * s))
            bx, by = int(cx - bw / 2), int(H * 0.80)
            bar = pygame.Surface((bw, bh), pygame.SRCALPHA)
            pygame.draw.rect(bar, (255, 255, 255, int(38 * la)), (0, 0, bw, bh), border_radius=bh // 2)
            fw = max(bh, int(bw * sp["prog"]))
            pygame.draw.rect(bar, (120, 185, 255, int(240 * la)), (0, 0, fw, bh), border_radius=bh // 2)
            sx = int(((el * 0.7) % 1.4 - 0.25) * bw)
            shine = pygame.Surface((int(70 * s), bh), pygame.SRCALPHA)
            for xx in range(shine.get_width()):
                al = math.sin(math.pi * xx / shine.get_width())
                pygame.draw.line(shine, (255, 255, 255, int(120 * la * al)), (xx, 0), (xx, bh))
            mask = pygame.Surface((bw, bh), pygame.SRCALPHA)
            pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, fw, bh), border_radius=bh // 2)
            tmp = pygame.Surface((bw, bh), pygame.SRCALPHA)
            tmp.blit(shine, (sx, 0))
            tmp.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
            bar.blit(tmp, (0, 0))
            self.screen.blit(bar, (bx, by))
            if self._prep_done:
                m = self.text("small", _("Menyiapkan beranda…") if done else _("Memindai game…"), DIM)
                m.set_alpha(int(255 * la))
                self.screen.blit(m, m.get_rect(center=(int(cx), by + int(36 * s))))

    # ---------------------------------------------------------------- data
    def rescan(self, first=False, force_art=False, data=None):
        sel_id = self.sel["id"] if getattr(self, "games", None) and self.sel else None
        self.all_games, self.steam = data if data else scan_all(self.cfg)
        self.steam_user = steam_profile(self.steam)
        self.update_tabs()
        self.tracker.set_games(self.all_games)
        self.apply_tab(keep=sel_id)
        if self.cfg.get("auto_artwork", True) or force_art:
            self.fetcher.submit(self.all_games, force=force_art)

    def update_tabs(self):
        """Tab Epic / Xbox hanya muncul bila ada game-nya; tab yang sedang aktif tetap dipertahankan."""
        cur = self.TABS[self.tab] if 0 <= self.tab < len(self.TABS) else "Semua"
        srcs = {g["source"] for g in getattr(self, "all_games", [])}
        extra = [x for x in STORE_SOURCES if x in srcs]
        self.TABS = ["Semua", "Favorit", "Steam"] + extra + ["Folder"]
        self.FILTERS = ["Semua", "Favorit", "Steam"] + extra + ["Folder", "Belum dimainkan", "Tamat"]
        self.tab = self.TABS.index(cur) if cur in self.TABS else 0
        self.top_index = min(getattr(self, "top_index", 0), len(self.TABS) + len(self.TOP_ICONS) - 1)

    def trophies(self, g, max_age=5.0):
        """Trofi Steam untuk game Steam/folder; game Epic & Xbox menyimpan pencapaian di server tokonya sendiri."""
        if not g or g.get("source") in STORE_SOURCES:
            return None
        return ach_for(self.steam, g.get("appid"), max_age=max_age)

    def apply_tab(self, keep=None):
        t = self.TABS[self.tab]
        show_hidden = self.cfg.get("show_hidden", False)
        games = [g for g in self.all_games if show_hidden or not g["hidden"]]
        fav = set(self.cfg.get("favorites", []))
        status = self.cfg.get("status", {})
        recent = time.time() - 21 * 86400
        if t == "Semua":
            self.games = games
        elif t == "Favorit":
            self.games = [g for g in games if g["id"] in fav]
        elif t == "Dimainkan":
            self.games = [g for g in games if status.get(g["id"]) == "playing"
                          or (g["last"] > recent and status.get(g["id"]) != "done")]
        elif t == "Tamat":
            self.games = [g for g in games if status.get(g["id"]) == "done"]
        else:
            self.games = [g for g in games if g["source"] == t]
        if keep:
            self.index = next((i for i, g in enumerate(self.games) if g["id"] == keep), self.index)
        self.index = min(self.index, max(0, len(self.games) - 1))
        self.scales = {}

    def refresh_game(self, gid):
        g = next((x for x in self.all_games if x["id"] == gid), None)
        if not g:
            return
        meta = read_json(META_PATH, {}).get(gid, {})
        if g["source"] in LOCAL_SOURCES:
            g["appid"] = g["appid"] or meta.get("appid")
            g["size"] = g["size"] or meta.get("size")
        g["developer"] = meta.get("developer")
        g["genre"] = meta.get("genre")
        g["display"] = g["title"] if g["source"] in STORE_SOURCES else (meta.get("name") or g["title"])
        resolve_art(g, self.steam)
        self.cache = {k: v for k, v in self.cache.items() if not (len(k) > 1 and k[1] == gid)}
        if self.bg_for == gid:
            self.bg_for = None

    def damp(self, rate):
        """Faktor pelunakan bebas-frame-rate: setara lerp(x, target, k) tetapi sama di 60/144/240 Hz."""
        return 1 - math.exp(-self.dt * rate)

    @property
    def sel(self):
        return self.games[self.index] if 0 <= self.index < len(self.games) else None

    def player_name(self):
        return self.cfg.get("display_name") or getattr(self, "steam_user", {}).get("name") or username()

    def avatar_choice(self):
        """('preset', n) | ('file', Path) | ('initial', None) | ('steam', Path)."""
        p = str(self.cfg.get("avatar_path") or "")
        if p.startswith("preset:"):
            try:
                return ("preset", int(p.split(":", 1)[1]) % len(AVATAR_PRESETS))
            except ValueError:
                pass
        if p == "initial":
            return ("initial", None)
        if p and not p.startswith("preset:") and Path(p).exists():
            return ("file", Path(p))
        st = getattr(self, "steam_user", {}).get("avatar")
        return ("steam", st) if st else ("initial", None)

    def avatar_path(self):
        kind, val = self.avatar_choice()
        return val if kind in ("file", "steam") else None

    def use_steam_avatar(self):
        self.cfg["avatar_path"] = ""
        self.save_cfg()
        for old in SCRIPT_DIR.glob("avatar.*"):
            old.unlink(missing_ok=True)
        self.cache = {k: v for k, v in self.cache.items() if k[0] != "avatar"}
        self.notify(_("Foto profil diperbarui"))
        self.open_menu("profile", keep_i=5)

    def avatar_img(self, d, choice=None):
        choice = choice or self.avatar_choice()
        key = ("avatar", "me", d, str(choice), self.player_name()[:1])
        if key in self.cache:
            return self.cache[key]
        if choice[0] == "preset":
            self.cache[key] = preset_avatar(choice[1], d)
            return self.cache[key]
        av = pygame.Surface((d, d), pygame.SRCALPHA)
        ap = choice[1] if choice[0] in ("file", "steam") else None
        src = self.load(ap) if ap else None
        if src:
            img = self.fill_crop(src, (d, d), 0.35).convert_alpha()
            mask = pygame.Surface((d, d), pygame.SRCALPHA)
            pygame.draw.circle(mask, (255, 255, 255, 255), (d // 2, d // 2), d // 2)
            img.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
            av.blit(img, (0, 0))
        else:
            pygame.draw.circle(av, (52, 120, 255), (d // 2, d // 2), d // 2)
            f = font("Segoe UI Semibold,Segoe UI,Arial", d * 0.5)
            ini = f.render(self.player_name()[:1].upper(), True, WHITE)
            av.blit(ini, ini.get_rect(center=(d // 2, d // 2 + 1)))
        self.cache[key] = av
        return av

    def avatar_options(self):
        opts = [("preset", i) for i in range(len(AVATAR_PRESETS))]
        st = getattr(self, "steam_user", {}).get("avatar")
        if st:
            opts.append(("steam", st))
        opts += [("initial", None), ("file", None)]
        return opts

    def choose_avatar(self, opt):
        kind, val = opt
        if kind == "file":
            self.close_overlay()
            self.pick_avatar()
            return
        if kind == "steam":
            self.close_overlay()
            self.use_steam_avatar()
            return
        self.cfg["avatar_path"] = f"preset:{val}" if kind == "preset" else "initial"
        self.save_cfg()
        self.cache = {k: v for k, v in self.cache.items() if k[0] != "avatar"}
        self.close_overlay()
        self.notify(_("Foto profil diperbarui"))
        self.open_menu("profile", keep_i=5)

    def pick_avatar(self):
        path = None
        try:
            import tkinter as tk
            from tkinter import filedialog
            if self.cfg.get("fullscreen", True):
                pygame.display.iconify()
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            path = filedialog.askopenfilename(title=_("Pilih foto profil"),
                                              filetypes=[("Image", "*.png *.jpg *.jpeg *.bmp *.webp")])
            root.destroy()
        except Exception as e:
            print("avatar:", e)
        self.summon_force()
        if path:
            ext = Path(path).suffix.lower()
            dst = SCRIPT_DIR / f"avatar{ext}"
            try:
                for old in SCRIPT_DIR.glob("avatar.*"):
                    old.unlink(missing_ok=True)
                dst.write_bytes(Path(path).read_bytes())
                self.cfg["avatar_path"] = str(dst)
                self.save_cfg()
                self.cache = {k: v for k, v in self.cache.items() if k[0] not in ("avatar", "raw")}
                self.notify(_("Foto profil diperbarui"))
            except Exception as e:
                self.notify(str(e))
        self.open_menu("profile")

    def open_text_input(self, kind):
        if kind == "name":
            self.overlay = {"type": "input", "kind": "name", "title": _("Nama tampilan"), "icon": "user",
                            "value": self.cfg.get("display_name") or self.player_name(),
                            "hint": "", "placeholder": _("Ketik nama…"), "keys": _("Enter simpan    Esc batal")}
        pygame.key.start_text_input()

    def save_cfg(self):
        write_json(CONFIG_PATH, self.cfg)

    def add_stat(self, gid, seconds=0):
        add_stat(gid, seconds)

    # ---------------------------------------------------------------- gambar
    def _decoder(self):
        while True:
            k = self._dec_q.get()
            try:
                self._raw_pre[k] = pygame.image.load(k)
            except Exception:
                self._raw_pre[k] = None
            self._dec_asked.discard(k)

    def want(self, path):
        """Minta thread latar men-decode gambar lebih dulu; True bila sudah siap dipakai tanpa menunggu."""
        if not path:
            return True
        k = str(path)
        if ("raw", k) in self.cache or k in self._raw_pre:
            return True
        if k not in self._dec_asked:
            self._dec_asked.add(k)
            self._dec_q.put(k)
        return False

    def load(self, path):
        key = ("raw", str(path))
        if key not in self.cache:
            img = None
            if path:
                try:
                    k = str(path)
                    img = self._raw_pre.pop(k) if k in self._raw_pre else pygame.image.load(k)
                    img = img.convert_alpha() if k.lower().endswith(".png") else img.convert()
                except Exception:
                    img = None
            self.cache[key] = img
        return self.cache[key]

    @staticmethod
    def fill_crop(img, size, anchor_y=0.5):
        iw, ih = img.get_size()
        sc = max(size[0] / iw, size[1] / ih)
        nw, nh = max(size[0], int(iw * sc + 0.5)), max(size[1], int(ih * sc + 0.5))
        img = pygame.transform.smoothscale(img, (nw, nh))
        return img.subsurface(((nw - size[0]) // 2, int((nh - size[1]) * anchor_y), size[0], size[1])).copy()

    @staticmethod
    def fit_art(img, size, anchor_y=0.5):
        """Gambar utuh tanpa terpotong: bila rasio beda jauh, tampilkan penuh di tengah dengan latar versi buram gambar itu sendiri."""
        iw, ih = img.get_size()
        tw, th = size
        if abs((iw / ih) / (tw / th) - 1) < 0.12:
            return Launcher.fill_crop(img, size, anchor_y)
        bg = Launcher.fill_crop(img, size, 0.5)
        sw, sh = max(6, tw // 14), max(6, th // 14)
        bg = pygame.transform.smoothscale(pygame.transform.smoothscale(bg, (sw, sh)), (tw, th))   # buram halus
        bg.fill((118, 118, 128), special_flags=pygame.BLEND_RGB_MULT)                              # sedikit digelapkan
        sc = min(tw / iw, th / ih)
        nw, nh = max(1, int(iw * sc + 0.5)), max(1, int(ih * sc + 0.5))
        fg = pygame.transform.smoothscale(img, (nw, nh))
        bg.blit(fg, ((tw - nw) // 2, (th - nh) // 2))
        return bg

    @staticmethod
    def rounded(surf, r):
        mask = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
        pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=r)
        out = surf.convert_alpha()
        out.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        return out

    def hue(self, g):
        return sum(ord(c) * (i + 7) for i, c in enumerate(g["title"])) % 360

    def gen_art(self, g, size, big=False):
        surf = pygame.Surface(size)
        h = self.hue(g)
        c1, c2 = pygame.Color(0), pygame.Color(0)
        c1.hsva = (h, 60, 62 if not big else 40, 100)
        c2.hsva = ((h + 45) % 360, 80, 16 if not big else 8, 100)
        w, hh = size
        for y in range(hh):
            t = y / hh
            _orig_rect(surf, [int(lerp(c1[i], c2[i], t)) for i in range(3)], (0, y, w, 1))
        surf.blit(radial_glow(size, (w * 0.8, hh * 0.25), min(w, hh) * 0.62, tuple(c1[:3]), 70), (0, 0))
        if big:
            dither(surf)
        if not big:
            words = re.findall(r"[A-Za-z0-9]+", clean_title(g["display"]))
            ini = "".join(w[0] for w in words[:2]).upper() or "?"
            f = font("Segoe UI Black,Arial Black,Arial", hh * 0.38, True)
            t = f.render(ini, True, WHITE)
            surf.blit(t, t.get_rect(center=(w // 2, int(hh * 0.46))))
        return surf

    TILE_AR = 1.5          # tinggi/lebar kotak game = rasio cover Steam (2:3), jadi cover tampil utuh tanpa dipotong

    def tile_ph(self, px):
        """Kotak sementara murah saat tile asli belum dirender (dipakai ketika scroll cepat)."""
        key = ("ph", px)
        if key not in self.cache:
            ph = int(px * self.TILE_AR)
            surf = pygame.Surface((px, ph)).convert()
            for y in range(ph):                               # gradien vertikal lembut, sekali saja lalu di-cache
                t = y / ph
                surf.fill((int(26 + 10 * t), int(30 + 10 * t), int(40 + 12 * t)), (0, y, px, 1))
            self.cache[key] = self.rounded(surf, max(6, int(px * 0.12)))
        return self.cache[key]

    def tile_base(self, g):
        """Kotak game dirender SEKALI pada ukuran terpilih; ukuran lain didapat dengan skala cepat (bukan render ulang per frame)."""
        key = ("tilebase", g["id"], self.tile_sel)
        if key not in self.cache:
            px = self.tile_sel
            ph = int(px * self.TILE_AR)
            src = self.load(g.get("cover")) or self.load(g.get("hero"))
            img = self.fit_art(src, (px, ph), 0.12) if src else self.gen_art(g, (px, ph))
            self.cache[key] = self.rounded(img, max(6, int(px * 0.12)))
        return self.cache[key]

    def tile_img(self, g, px):
        base = self.tile_base(g)
        if px == base.get_width():
            return base
        key = ("tile", g["id"], px)
        if key in self.cache:
            return self.cache[key]
        img = pygame.transform.smoothscale(base, (px, int(px * self.TILE_AR)))
        if px == self.tile:                      # ukuran diam: simpan; ukuran sementara saat animasi: jangan menumpuk di cache
            self.cache[key] = img
        return img

    def cover_img(self, g, w, h):
        key = ("cover", g["id"], w, h)
        if key not in self.cache:
            src = self.load(g.get("cover")) or self.load(g.get("hero"))
            img = self.fit_art(src, (w, h), 0.2) if src else self.gen_art(g, (w, h))
            self.cache[key] = self.rounded(img, int(10 * self.s))
        return self.cache[key]

    def bg_size(self):
        return (self.W + 2 * self.bg_pad, self.H)

    def bg_img(self, g, block=True):
        key = ("bg", g["id"])
        if key not in self.cache:
            hero, cover = g.get("hero"), g.get("cover")
            if not block:
                path = hero or cover
                if path and not self.want(path):
                    return None                       # belum selesai di-decode di thread latar: tampilkan latar lama dulu
            size = self.bg_size()
            src = self.load(hero)
            if src:
                img = self.fill_crop(src, size, 0.3)
            else:
                cov = self.load(cover)
                if cov:
                    img = self.fill_crop(cov, size, 0.25)
                    small = pygame.transform.smoothscale(img, (max(1, size[0] // 30), max(1, size[1] // 30)))
                    img = pygame.transform.smoothscale(small, size)
                else:
                    img = self.gen_art(g, size, big=True)
            self.cache[key] = img.convert()
        return self.cache[key]

    def logo_img(self, g, max_w, max_h):
        key = ("logo", g["id"], max_w, max_h)
        if key not in self.cache:
            src = self.load(g.get("logo"))
            if src:
                src = strip_logo_bg(src)
                sc = min(max_w / src.get_width(), max_h / src.get_height())
                src = pygame.transform.smoothscale(src, (max(1, int(src.get_width() * sc)), max(1, int(src.get_height() * sc))))
            self.cache[key] = src
        return self.cache[key]

    def make_vignette(self):
        W, H = self.W, self.H
        v = pygame.Surface((W, H), pygame.SRCALPHA)
        for x in range(0, int(W * 0.55) + 1):
            a = int(150 * max(0.0, 1 - x / (W * 0.55)) ** 1.8)
            if a:
                _orig_rect(v, (*BG_DARK, a), (x, 0, 1, H))
        bottom = pygame.Surface((W, H), pygame.SRCALPHA)
        for y in range(int(H * 0.52), H):
            a = int(215 * max(0.0, (y / H - 0.52) / 0.48) ** 1.4)
            if a:
                _orig_rect(bottom, (*BG_DARK, a), (0, y, W, 1))
        v.blit(bottom, (0, 0))
        top = pygame.Surface((W, int(H * 0.36)), pygame.SRCALPHA)
        for y in range(top.get_height()):
            a = int(175 * (1 - y / top.get_height()) ** 1.5)
            pygame.draw.line(top, (*BG_DARK, a), (0, y), (W, y))
        v.blit(top, (0, 0))
        return v

    def text(self, key, s, color=WHITE):
        return self.f[key].render(str(s), True, color)

    def ellip(self, key, text, max_w, color=WHITE):
        """Render teks; kalau terlalu panjang dipotong rapi dengan '…' di akhir."""
        f = self.f[key]
        text = str(text)
        if f.size(text)[0] <= max_w:
            return f.render(text, True, color)
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if f.size(text[:mid].rstrip() + "…")[0] <= max_w:
                lo = mid
            else:
                hi = mid - 1
        return f.render(text[:lo].rstrip() + "…", True, color)

    def ellip_path(self, key, path, max_w, color=WHITE):
        """Path panjang dipendekkan di TENGAH: C:\\Users\\…\\Game Steam\\Nama Game."""
        f = self.f[key]
        path = str(path)
        if f.size(path)[0] <= max_w:
            return f.render(path, True, color)
        sep = "\\" if "\\" in path else "/"
        parts = [p for p in path.split(sep) if p]
        head = parts[0] + sep if parts else ""
        if path.startswith(sep):
            head = sep + head
        tail = []
        for p in reversed(parts[1:]):
            cand = head + "…" + sep + sep.join([p] + tail)
            if f.size(cand)[0] <= max_w or not tail:
                tail.insert(0, p)
                if f.size(cand)[0] > max_w:
                    break
            else:
                break
        out = head + "…" + sep + sep.join(tail)
        if f.size(out)[0] <= max_w:
            return f.render(out, True, color)
        return self.ellip(key, "…" + sep + tail[-1] if tail else path, max_w, color)

    def fit(self, surf, max_w):
        if surf.get_width() <= max_w:
            return surf
        return surf.subsurface((0, 0, max(1, max_w), surf.get_height()))

    def shadow_text(self, key, s, pos, color=WHITE, alpha=130, off=3):
        sh = self.text(key, s, (0, 0, 0))
        sh.set_alpha(alpha)
        self.screen.blit(sh, (pos[0] + off, pos[1] + off))
        self.screen.blit(self.text(key, s, color), pos)


    # ---------------------------------------------------------------- controller & panel kontrol
    BATTERY = {"empty": (5, "Baterai: Hampir habis"), "low": (25, "Baterai: Rendah"), "medium": (60, "Baterai: Sedang"),
               "full": (100, "Baterai: Penuh"), "max": (100, "Baterai: Penuh"), "wired": (100, "Baterai: Kabel USB"),
               "unknown": (None, "Baterai: tidak tersedia")}

    @staticmethod
    def pretty_pad_name(raw):
        n = (raw or "").lower()
        if "dualsense" in n or "ps5" in n:
            return "DualSense Wireless Controller"
        if "dualshock" in n or "ps4" in n or "wireless controller" in n:
            return "DualShock 4 Wireless Controller"
        if "xbox" in n or "xinput" in n:
            return "Xbox Wireless Controller"
        if "switch" in n or "pro controller" in n:
            return "Switch Pro Controller"
        return raw or "Controller"

    def scan_pads(self):
        try:
            for i in range(sdl_controller.get_count()):
                if sdl_controller.is_controller(i):
                    self.pad_added(i, silent=True)
        except Exception as e:
            print("scan_pads:", e)

    def pad_added(self, device_index, silent=False):
        try:
            c = sdl_controller.Controller(device_index)
            j = c.as_joystick()
            iid = j.get_instance_id()
        except Exception as e:
            print("pad:", e)
            return
        if iid in self.pads:
            return
        name = self.pretty_pad_name(j.get_name())
        self.pads[iid] = {"name": name, "ctrl": c, "joy": j}
        self.controllers[device_index] = c
        self.ctrl_joy_ids.add(iid)
        if not silent:
            self.sounds.play("select")
            self.notify(_("Controller terhubung") + " · " + name, "padps", (60, 220, 130))

    def pad_removed(self, iid):
        pad = self.pads.pop(iid, None)
        self.holds.clear()
        self.ctrl_joy_ids.discard(iid)
        self._low_warned.discard(iid)
        if pad:
            for k, v in list(self.controllers.items()):
                if v is pad["ctrl"]:
                    self.controllers.pop(k, None)
            try:
                pad["ctrl"].quit()
            except Exception:
                pass
            self.sounds.play("back")
            self.notify(_("Controller terputus") + " · " + pad["name"], "padps", (255, 150, 70))

    def pad_battery(self, pad):
        try:
            lvl = pad["joy"].get_power_level()
        except Exception:
            lvl = "unknown"
        return self.BATTERY.get(lvl, self.BATTERY["unknown"]) + (lvl,)

    def poll_pads(self):
        """Dipanggil berkala dari loop utama: peringatan baterai rendah."""
        now = time.time()
        if now - self._pad_poll < 5:
            return
        self._pad_poll = now
        for iid, pad in list(self.pads.items()):
            pct, _txt, lvl = self.pad_battery(pad)
            if lvl in ("low", "empty"):
                if iid not in self._low_warned:
                    self._low_warned.add(iid)
                    self.notify(_("Baterai controller rendah") + " · " + pad["name"], "battery", (255, 190, 60))
            else:
                self._low_warned.discard(iid)

    def refresh_storage(self, force=False):
        now = time.time()
        if not force and self._storage and now - self._storage["t"] < 8:
            return self._storage
        import shutil
        drives = {}
        for g in self.all_games:
            ins = g.get("install")
            if ins:
                a = Path(ins).anchor or str(SCRIPT_DIR.anchor)
                drives.setdefault(a, 0)
                drives[a] += g.get("size") or 0
        anchor = max(drives, key=lambda k: (drives[k], k == str(SCRIPT_DIR.anchor))) if drives else str(SCRIPT_DIR.anchor)
        try:
            total, used, free = shutil.disk_usage(anchor)
        except Exception:
            total = used = free = 0
        games_b = min(drives.get(anchor, 0), used)
        self._storage = {"t": now, "drive": anchor.rstrip("\\/") or anchor, "total": total, "used": used, "free": free,
                         "games": games_b, "other": max(0, used - games_b)}
        return self._storage

    def pad_ring(self, d, frac, col):
        key = ("padring", d, round(frac, 2), col)
        if key in self.cache:
            return self.cache[key]
        K = 3
        S = d * K
        surf = pygame.Surface((S, S), pygame.SRCALPHA)
        w = max(3, int(S * 0.075))
        cx = cy = S / 2
        r_out, r_in = S / 2 - 2, S / 2 - 2 - w
        pygame.draw.circle(surf, (255, 255, 255, 28), (cx, cy), r_out, w)
        if frac > 0:
            n = max(2, int(180 * frac))
            a0 = -math.pi / 2
            pts_o, pts_i = [], []
            for k in range(n + 1):
                a = a0 + math.tau * frac * k / n
                pts_o.append((cx + math.cos(a) * r_out, cy + math.sin(a) * r_out))
                pts_i.append((cx + math.cos(a) * r_in, cy + math.sin(a) * r_in))
            pygame.draw.polygon(surf, (*col, 255), pts_o + pts_i[::-1])
            mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            for a, b in ((pts_o[0], pts_i[0]), (pts_o[-1], pts_i[-1])):
                pygame.draw.circle(surf, (*col, 255), mid(a, b), w / 2)
        out = pygame.transform.smoothscale(surf, (d, d))
        self.cache[key] = out
        return out

    def draw_battery_icon(self, center, w, h, pct, col):
        s = self.s
        r = pygame.Rect(0, 0, w, h)
        r.center = center
        pygame.draw.rect(self.screen, SOFT, r, width=max(1, int(2 * s)), border_radius=int(3 * s))
        pygame.draw.rect(self.screen, SOFT, (r.right + 1, r.centery - h // 5, max(2, int(3 * s)), h * 2 // 5), border_radius=1)
        if pct:
            inner = r.inflate(-int(6 * s), -int(6 * s))
            inner.w = max(2, int(inner.w * pct / 100))
            pygame.draw.rect(self.screen, col, inner, border_radius=int(2 * s))

    def draw_panel(self, ov):
        s = self.s
        t = time.time() - ov["t0"]
        e = 1 - (1 - min(1.0, t / 0.32)) ** 3
        d = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        d.fill((0, 0, 0, int(120 * e)))
        self.screen.blit(d, (0, 0))
        w = int(590 * s)
        gap = int(20 * s)
        pad_x = int(28 * s)
        h1, h2, h3 = int(190 * s), int(206 * s), int(196 * s)
        x = self.W - int(64 * s) - w + int((1 - e) * 70 * s)
        y = int(138 * s)
        total_h = h1 + h2 + h3 + gap * 2
        ov["panel"] = pygame.Rect(x, y, w, total_h)
        ov["rects"] = []
        layer = pygame.Surface((w, total_h), pygame.SRCALPHA)

        def card(top, h):
            r = pygame.Rect(0, top, w, h)
            pygame.draw.rect(layer, (18, 22, 36, 238), r, border_radius=int(22 * s))
            pygame.draw.rect(layer, (255, 255, 255, 26), r, width=1, border_radius=int(22 * s))
            return r

        # ---- kartu 1: controller
        r1 = card(0, h1)
        pads = list(self.pads.values())
        sub = self.screen
        self.screen = layer              # helper menggambar ke layer
        try:
            D = int(124 * s)
            cx0, cy0 = pad_x + D // 2, r1.centery
            if pads:
                pad = pads[0]
                pct, txt, lvl = self.pad_battery(pad)
                col = (60, 220, 130) if pct is None or pct > 30 else ((255, 190, 60) if pct > 10 else (255, 90, 80))
                ring = self.pad_ring(D, 1.0 if pct is None else max(0.06, pct / 100), col)
                name = pad["name"]
                line2 = _(txt)
                if len(pads) > 1:
                    line2 += "   ·   " + _("{} controller lainnya").format(len(pads) - 1)
            else:
                ring = self.pad_ring(D, 1.0, (110, 118, 140))
                name = _("Tidak ada controller")
                line2 = _("Hubungkan lewat USB atau Bluetooth")
            layer.blit(ring, ring.get_rect(center=(cx0, cy0)))
            ic = icon("padps", int(D * 0.46), WHITE if pads else DIM)
            layer.blit(ic, ic.get_rect(center=(cx0, cy0 + int(4 * s))))
            if pads:
                n = self.text("small", "1", WHITE)
                layer.blit(n, n.get_rect(center=(cx0, cy0 - int(D * 0.30))))
                pct = self.pad_battery(pads[0])[0]
                self.draw_battery_icon((cx0 - int(2 * s), cy0 + int(D * 0.30)), int(26 * s), int(12 * s), pct,
                                       (60, 220, 130) if pct is None or pct > 30 else (255, 190, 60))
            tx = cx0 + D // 2 + int(30 * s)
            nm = self.ellip("card", name, w - tx - pad_x, WHITE)
            l2 = self.ellip("small", line2, w - tx - pad_x, DIM)
            layer.blit(nm, (tx, r1.centery - nm.get_height() // 2 - int(14 * s)))
            layer.blit(l2, (tx, r1.centery + int(10 * s)))

            # ---- kartu 2: penyimpanan
            top2 = h1 + gap
            r2 = card(top2, h2)
            st = self.refresh_storage()
            layer.blit(icon("disk", int(30 * s), WHITE), (pad_x, top2 + int(24 * s)))
            hd = self.text("card_h", _("Penyimpanan") + f" ({st['drive']})", WHITE)
            layer.blit(hd, (pad_x + int(46 * s), top2 + int(25 * s)))
            pygame.draw.circle(layer, (120, 128, 150), (pad_x + int(8 * s), top2 + int(96 * s)), int(6 * s))
            fl = self.text("card", _("Ruang kosong"), SOFT)
            layer.blit(fl, (pad_x + int(26 * s), top2 + int(96 * s) - fl.get_height() // 2))
            fv = self.text("card_h", human_size(st["free"]) or "—", WHITE)
            layer.blit(fv, (w - pad_x - fv.get_width(), top2 + int(96 * s) - fv.get_height() // 2))
            bw, bh = w - pad_x * 2, int(16 * s)
            bx, by = pad_x, top2 + int(128 * s)
            pygame.draw.rect(layer, (70, 76, 96, 255), (bx, by, bw, bh), border_radius=bh // 2)
            tot = max(1, st["total"])
            gw = int(bw * st["games"] / tot)
            ow = int(bw * st["other"] / tot)
            if st["games"] and gw < bh:
                gw = bh
            seg = pygame.Surface((bw, bh), pygame.SRCALPHA)
            if gw:
                for xx in range(gw):
                    k = xx / max(1, gw)
                    pygame.draw.line(seg, (int(0 + 40 * k), int(170 - 40 * k), 255), (xx, 0), (xx, bh))
            if ow:
                pygame.draw.rect(seg, (112, 56, 250), (gw, 0, ow, bh))
            mask = pygame.Surface((bw, bh), pygame.SRCALPHA)
            pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, bw, bh), border_radius=bh // 2)
            seg.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
            layer.blit(seg, (bx, by))
            layer.blit(self.ellip("small", f"{_('Game')} {human_size(st['games']) or '0 B'}   ·   {_('Lainnya')} "
                                           f"{human_size(st['other']) or '0 B'}   ·   Total {human_size(st['total']) or '—'}",
                                  bw, DIM), (bx, by + bh + int(14 * s)))

            # ---- kartu 3: akumulasi seluruh trofi dari semua game
            top3 = h1 + h2 + gap * 2
            r3 = card(top3, h3)
            tiers = [0, 0, 0, 0]
            got = tot = 0
            for g in self.all_games:
                a_ = self.trophies(g, 60)
                if not a_:
                    continue
                got += a_.get("unlocked", 0)
                tot += a_.get("total", 0)
                for i, v in enumerate(a_.get("tiers") or ()):
                    tiers[i] += v
            layer.blit(icon("trophy", int(30 * s), WHITE), (pad_x, top3 + int(24 * s)))
            hd = self.text("card_h", _("Trofi"), WHITE)
            layer.blit(hd, (pad_x + int(46 * s), top3 + int(25 * s)))
            tt = self.text("card_h", _("Total: {}").format(got), WHITE)
            layer.blit(tt, (w - pad_x - tt.get_width(), top3 + int(25 * s)))
            cw = (w - pad_x * 2) // 4
            cyy = top3 + int(h3 * 0.68)
            for i, (nm, col) in enumerate(TIERS):
                cx = pad_x + cw * i
                layer.blit(icon("trophy", int(34 * s), col), (cx, cyy - int(17 * s)))
                v = self.text("card_h", str(tiers[i]), WHITE)
                layer.blit(v, (cx + int(48 * s), cyy - v.get_height() // 2))
        finally:
            self.screen = sub
        layer.set_alpha(int(255 * e))
        self.screen.blit(layer, (x, y))

    def notify(self, msg, icon_name=None, color=(120, 185, 255)):
        self.toast = (msg, time.time(), icon_name, color)

    def queue_toast(self, msg, icon_name, color):
        self.toast_q.append((msg, icon_name, color))

    def pump_toasts(self):
        """Tampilkan toast antrean satu per satu setelah toast sebelumnya selesai."""
        if self.toast_q and (not self.toast or time.time() - self.toast[1] >= 3.6):
            msg, ic, col = self.toast_q.pop(0)
            self.notify(msg, ic, col)
            self.sounds.play("select")

    # ---------------------------------------------------------------- trofi baru
    def check_trophies(self, g):
        """Bandingkan trofi terbuka dengan yang sudah diketahui; trofi baru -> toast. Panggilan pertama hanya mencatat."""
        a = self.trophies(g, 0)
        if not a:
            return
        cur = {x["api"]: x for x in a["items"] if x["got"]}
        seen = self._tro_seen.get(g["id"])
        self._tro_seen[g["id"]] = set(cur)
        if seen is None:
            return
        for api in sorted(set(cur) - seen, key=lambda k: cur[k].get("time", 0)):
            x = cur[api]
            tt = tier_of(x.get("pct"))
            col = TIERS[tt][1] if tt is not None else (255, 205, 70)
            self.queue_toast(f"{_('Trofi terbuka')} · {ach_text(x['name'])}", "trophy", col)

    def poll_trophies(self):
        now = time.time()
        if now - self._tro_t < 12 or not self.tracker.running:
            return
        self._tro_t = now
        for gid in list(self.tracker.running):
            g = next((x for x in self.all_games if x["id"] == gid), None)
            if g and g.get("appid"):
                try:
                    self.check_trophies(g)
                except Exception as e:
                    print("trofi:", e)

    # ---------------------------------------------------------------- pindai otomatis
    def folder_signature(self):
        sig = []
        for f in self.cfg.get("game_folders", []):
            try:
                with os.scandir(f) as it:
                    sig += [e.path for e in it if e.is_dir()]
            except OSError:
                pass
        try:
            for lib in steam_libraries(self.steam):
                sig += [x.name for x in (lib / "steamapps").glob("appmanifest_*.acf")]
        except Exception:
            pass
        if self.cfg.get("scan_epic", True):
            try:
                sig += ["epic:" + x.name for x in epic_manifest_dir().glob("*.item")]
            except OSError:
                pass
        if self.cfg.get("scan_xbox", True):
            sig += ["xbox:" + full.split("_")[0] for full, _root in xbox_packages()]
        if self.cfg.get("auto_drives", True):
            for root, label in external_drives():
                sig.append("drive:" + label)
                try:
                    for r in drive_game_roots(root) or [root]:
                        with os.scandir(r) as it:
                            sig += [e.path for e in it if e.is_dir()]
                except OSError:
                    pass
        return tuple(sorted(sig))

    def drive_labels(self):
        return {label.split()[0]: label for _r, label in external_drives()} if self.cfg.get("auto_drives", True) else {}

    def start_watcher(self):
        def loop():
            last = self.folder_signature()
            drives = self.drive_labels()
            pending = False
            while True:
                time.sleep(12)
                try:
                    cur = self.folder_signature()
                    if cur != last:
                        last, pending = cur, True          # ada perubahan; tunggu stabil (mis. selesai disalin / drive baru terbaca)
                    elif pending:
                        pending = False
                        now = self.drive_labels()
                        added = [now[k] for k in now if k not in drives]
                        removed = [k for k in drives if k not in now]
                        drives = now
                        self._auto_q.put((scan_all(self.cfg), added, removed))
                except Exception as e:
                    print("watch:", e)
        threading.Thread(target=loop, daemon=True).start()

    def apply_auto_scan(self):
        try:
            data, added, removed = self._auto_q.get_nowait()
        except queue.Empty:
            return
        old = {g["id"]: g for g in self.all_games}
        self.rescan(data=data)
        ids = {g["id"] for g in self.all_games}
        new = [g for g in self.all_games if g["id"] not in old]
        gone = [g for gid, g in old.items() if gid not in ids]
        for lab in added:                                   # drive baru dicolok
            letter = lab.split()[0]
            mine = [g for g in new if g.get("drive") == letter]
            if mine:
                names = ", ".join(g["display"] for g in mine[:2]) + (f" +{len(mine) - 2}" if len(mine) > 2 else "")
                self.notify(f"{_('Drive')} {lab} · {len(mine)} {_('game ditemukan')} · {names}", "library", (60, 220, 130))
            else:
                self.notify(f"{_('Drive')} {lab} {_('terhubung, tidak ada game')}", "library", (120, 170, 255))
        for letter in removed:                              # drive dilepas
            n = sum(1 for g in gone if g.get("drive") == letter)
            self.notify(f"{_('Drive')} {letter} {_('dilepas')}" + (f" · {n} {_('game disembunyikan')}" if n else ""), "library", (255, 150, 70))
        if new and not added:
            names = ", ".join(g["display"] for g in new[:2]) + (f" +{len(new) - 2}" if len(new) > 2 else "")
            self.notify(f"{_('Game baru ditemukan')} · {names}", "library", (60, 220, 130))
        elif gone and not removed:
            self.notify(_("{} game dihapus dari daftar").format(len(gone)), "library", (255, 150, 70))

    # ---------------------------------------------------------------- cadangan
    def do_backup(self):
        try:
            path = make_backup()
            self.notify(_("Cadangan dibuat") + f" · {path.name}", "check", (60, 220, 130))
        except Exception as e:
            self.notify(_("Gagal membuat cadangan: {}").format(e))
        self.open_menu("settings", keep_i=self._settings_i("backup"))

    def ask_restore(self):
        bs = list_backups()
        if not bs:
            self.notify(_("Belum ada cadangan"))
            return
        b = bs[0]
        when = datetime.fromtimestamp(b.stat().st_mtime).strftime("%d %b %Y %H:%M")
        items = [("check", _("Ya, pulihkan"), None, lambda: self.do_restore(b)),
                 ("exit", _("Batal"), None, lambda: self.open_menu("settings", keep_i=self._settings_i("restore")))]
        self.overlay = {"type": "menu", "title": _("Pulihkan cadangan?") + f" {when}", "icon": "refresh", "items": items, "i": 1,
                        "note": _("Favorit, status, koleksi & waktu main akan diganti dengan isi cadangan")}

    def do_restore(self, path):
        try:
            make_backup()                                   # simpan kondisi sekarang dulu, jaga-jaga
            restore_backup(path)
            self.cfg.clear()
            self.cfg.update(load_config())
            LANG["code"] = self.cfg.get("language", "id")
            _STATS_MEMO["t"] = 0.0
            self.rescan(force_art=False)
            self.close_overlay()
            self.notify(_("Cadangan dipulihkan"), "check", (60, 220, 130))
        except Exception as e:
            self.close_overlay()
            self.notify(_("Gagal memulihkan: {}").format(e))

    def _settings_i(self, key):
        return {"backup": 15, "restore": 16}.get(key, 0)

    # ---------------------------------------------------------------- game dari drive yang butuh Steam/Epic
    def ask_store(self, g):
        def run_anyway():
            self.close_overlay()
            g["_store_ok"] = True
            self.cfg.setdefault("trusted_drive", [])
            if g["id"] not in self.cfg["trusted_drive"]:
                self.cfg["trusted_drive"].append(g["id"])
                self.save_cfg()
            self.play_selected()

        if g["store"] == "epic":
            items = [("store", _("Buka Epic Games Launcher"), None,
                      lambda: (self.close_overlay(), open_path("com.epicgames.launcher://store") if sys.platform == "win32" else None)),
                     ("store", _("Unduh Epic Games Launcher"), None,
                      lambda: (self.close_overlay(), open_path("https://store.epicgames.com/download"))),
                     ("play", _("Tetap jalankan"), None, run_anyway),
                     ("exit", _("Batal"), None, self.close_overlay)]
            note = _("Masuk akun pemilik game, lalu Install ke folder ini")
        else:
            aid = g.get("store_appid") or g.get("appid")
            items = []
            if aid:
                items.append(("store", _("Pasang lewat Steam"), None,
                              lambda: (self.close_overlay(), open_path(f"steam://install/{aid}"))))
                items.append(("store", _("Buka halaman toko"), None,
                              lambda: (self.close_overlay(), open_path(f"https://store.steampowered.com/app/{aid}"))))
            f2p = FREE_TO_PLAY.get(norm(g["title"])) or FREE_TO_PLAY.get(re.sub(r"[._\-]+", " ", g["title"]).strip().lower())
            if f2p:
                items.insert(0, ("store", _("Pasang gratis resmi (Steam)"), None,
                                 lambda a=f2p[0]: (self.close_overlay(), open_path(f"steam://install/{a}"))))
            items += [("play", _("Tetap jalankan"), None, run_anyway),
                      ("exit", _("Batal"), None, self.close_overlay)]
            note = _("Game gratis: pasang resmi, lalu jalankan dari sini") if f2p else _("Masuk akun pemilik game; Steam memakai file di drive")
        self.overlay = {"type": "menu", "title": g.get("display", g["title"]) + " · " + (_("butuh Epic") if g["store"] == "epic" else _("butuh Steam")),
                        "icon": "usb", "items": items, "i": 0, "note": note}

    # ---------------------------------------------------------------- aksi
    def choose_exe(self, g):
        """Daftar semua .exe di folder game agar pengguna memilih yang benar bila auto-pilih meleset."""
        folder = g.get("install")
        if not folder and g.get("launch"):
            folder = Path(g["launch"]).parent
        folder = Path(folder) if folder else None
        if not folder or not folder.is_dir():
            self.notify(_("Folder game tidak ditemukan"))
            return
        exes = []
        try:
            for e in folder.rglob("*.exe"):
                rel = e.relative_to(folder)
                if len(rel.parts) > 4:
                    continue
                try:
                    exes.append((e, e.stat().st_size))
                except OSError:
                    pass
        except OSError:
            pass
        if not exes:
            self.notify(_("Tidak ada file .exe di folder ini"))
            return
        exes.sort(key=lambda t: (-t[1]))                       # yang terbesar dulu (biasanya game utama)
        cur = self.cfg.get("exe_overrides", {}).get(g["id"]) or g.get("launch")

        def choose(path):
            self.cfg.setdefault("exe_overrides", {})[g["id"]] = str(path)
            self.save_cfg()
            self.close_overlay()
            self.notify(_("File peluncur diatur: {}").format(Path(path).name))
            self.play_selected()

        items = []
        for e, sz in exes[:30]:
            mb = sz / (1024 * 1024)
            mark = " ✓" if cur and os.path.normcase(str(e)) == os.path.normcase(str(cur)) else ""
            label = str(e.relative_to(folder)) + mark
            items.append(("play", label, lambda s=mb: f"{s:.0f} MB", lambda path=e: choose(path)))
        items.append(("gear", _("Deteksi otomatis"), None, lambda: (
            self.cfg.get("exe_overrides", {}).pop(g["id"], None), self.save_cfg(), self.close_overlay(),
            self.notify(_("Kembali ke deteksi otomatis")))))
        items.append(("exit", _("Batal"), None, lambda: self.open_menu("options")))
        self.overlay = {"type": "menu", "title": g.get("display", g["title"]) + " · " + _("Pilih file .exe"),
                        "icon": "play", "items": items, "i": 0, "note": _("Pilih file yang menjalankan game")}

    def play_selected(self):
        g = self.sel
        if not g:
            return
        self.sounds.play("select")
        gid = g["id"]
        if gid in self.tracker.running:      # game sudah jalan -> kembali ke game
            pygame.display.iconify()
            return
        if g.get("drive") and g.get("store") and not g.get("_store_ok") and gid not in self.cfg.get("trusted_drive", []):
            self.ask_store(g)
            return
        g.pop("_store_ok", None)
        ov = self.cfg.get("exe_overrides", {}).get(gid)
        if ov and os.path.exists(ov):
            g["launch"] = ov
        err = launch(g)
        if err:
            self.notify(_("Gagal menjalankan: {}").format(err))
            return
        self.add_stat(gid)
        g["last"] = time.time()
        self.notify(_("Memulai {}…").format(g['display']))
        self.draw()
        pygame.display.flip()
        pygame.time.wait(700)
        if self.cfg.get("fullscreen", True):
            pygame.display.iconify()

    def summon(self):
        """Munculkan launcher ke depan (dipanggil dari controller saat sedang main game)."""
        if self.focused and pygame.display.get_active():
            return
        if sys.platform == "win32":
            try:
                import ctypes
                user32 = ctypes.windll.user32
                hwnd = pygame.display.get_wm_info().get("window")
                user32.ShowWindow(hwnd, 9)                  # SW_RESTORE
                user32.keybd_event(0x12, 0, 0, 0)           # tekan Alt agar Windows mengizinkan fokus
                user32.SetForegroundWindow(hwnd)
                user32.keybd_event(0x12, 0, 2, 0)
            except Exception as e:
                print("summon:", e)
        self.sounds.play("select")
        self.notify(_("Launcher dipanggil"))

    def switch_tab(self, i):
        self.tab = i % len(self.TABS)
        self.index = 0
        self.scroll = 0
        self.apply_tab()
        self.sounds.play("move")

    def open_menu(self, kind, keep_i=0):
        self.sounds.play("select")
        g = self.sel
        if kind == "settings":
            on_off = lambda v: _("Aktif") if v else _("Mati")
            items = [
                ("globe", _("Bahasa"), lambda: "Bahasa Indonesia" if LANG["code"] == "id" else "English", self.toggle_lang),
                ("monitor", _("Mode layar"), lambda: _("Layar penuh") if self.cfg.get("fullscreen", True) else _("Jendela"), self.toggle_fullscreen),
                ("sound", _("Suara navigasi"), lambda: on_off(self.cfg.get("ui_sounds", True)), self.toggle_sound),
                ("image", _("Cari artwork otomatis"), lambda: on_off(self.cfg.get("auto_artwork", True)), self.toggle_art),
                ("usb", _("Baca game dari SSD/HDD/flashdisk"), lambda: on_off(self.cfg.get("auto_drives", True)), self.toggle_drives),
                ("eye_off", _("Sembunyikan game terkunci (butuh Steam/Epic, tak dimiliki)"), lambda: on_off(self.cfg.get("hide_locked")), self.toggle_locked),
                ("eye", _("Tampilkan game tersembunyi"), lambda: _("Ya") if self.cfg.get("show_hidden") else _("Tidak"), self.toggle_hidden),
                ("rocket", _("Buka saat Windows menyala"), lambda: on_off(startup_link().exists()), self.toggle_startup),
                ("padps", _("Panggil dari dalam game"), lambda: _("Tombol PS / Share+Options"), None),
                ("monitor", _("Mode konsol"), lambda: on_off(self.cfg.get("console_mode")), self.toggle_console),
                ("key", _("SteamGridDB API key"), lambda: _("Terpasang") if self.cfg.get("steamgriddb_api_key") else _("Belum diisi"), self.open_key_input),
                ("store", _("Dapatkan API key (browser)"), None, lambda: open_path("https://www.steamgriddb.com/profile/preferences/api")),
                ("refresh", _("Scan ulang game"), None, lambda: (self.rescan(), self.notify(_("{} game ditemukan").format(len(self.all_games))))),
                ("image", _("Unduh ulang semua artwork"), None, self.redownload_all),
                ("folder", _("Buka folder game"), None, self.open_game_folder),
                ("file", _("Cadangkan pengaturan"), lambda: (lambda b: datetime.fromtimestamp(b[0].stat().st_mtime).strftime("%d %b %H:%M") if b else _("Belum ada"))(list_backups()), self.do_backup),
                ("refresh", _("Pulihkan dari cadangan"), None, self.ask_restore),
                ("folder", _("Buka folder cadangan"), None, lambda: (BACKUP_DIR.mkdir(exist_ok=True), open_path(BACKUP_DIR))),
                ("file", _("Edit config.json"), None, lambda: open_path(CONFIG_PATH)),
                ("exit", _("Keluar dari launcher"), None, self.quit),
            ]
            self.overlay = {"type": "menu", "title": _("Pengaturan"), "icon": "gear", "items": items, "i": keep_i}
        elif kind == "panel":
            self.refresh_storage(force=True)
            self.overlay = {"type": "panel", "t0": time.time(), "rects": []}
        elif kind == "stats":
            self.overlay = {"type": "stats", "t0": time.time()}
        elif kind == "avatars":
            opts = self.avatar_options()
            cur = self.avatar_choice()
            cur_i = next((i for i, o in enumerate(opts) if o[0] == cur[0] and (o[0] != "preset" or o[1] == cur[1])), 0)
            self.overlay = {"type": "avatars", "opts": opts, "i": cur_i, "cur": cur_i, "cols": 6, "t0": time.time(), "rects": []}
        elif kind == "profile":
            total = sum(x["playtime"] for x in self.all_games)
            most = max(self.all_games, key=lambda x: x["playtime"], default=None)
            recent = max(self.all_games, key=lambda x: x["last"], default=None)
            items = [
                ("padps", _("Jumlah game"), lambda: str(len(self.all_games)), None),
                ("clock", _("Statistik bermain"), None, lambda: self.open_menu("stats")),
                ("clock", _("Total waktu bermain"), lambda: human_time(total), None),
                ("play", _("Paling sering dimainkan"), lambda: most["display"] if most and most["playtime"] else "-", None),
                ("check", _("Terakhir dimainkan"), lambda: recent["display"] if recent and recent["last"] else "-", None),
                ("image", _("Ganti foto profil"), None, lambda: self.open_menu("avatars")),
                ("user", _("Ubah nama"), lambda: self.player_name(), lambda: self.open_text_input("name")),
                ("store", _("Buka Steam"), None, lambda: open_path("steam://open/games")),
                ("exit", _("Keluar dari launcher"), None, self.quit),
            ]
            self.overlay = {"type": "menu", "title": self.player_name(), "icon": "avatar", "items": items, "i": keep_i or 5}
        elif kind == "power":
            items = [
                ("moon", _("Mode tidur"), None, lambda: self.confirm_power("sleep")),
                ("refresh", _("Mulai ulang PC"), None, lambda: self.confirm_power("restart")),
                ("power", _("Matikan PC"), None, lambda: self.confirm_power("shutdown")),
                ("exit", _("Keluar dari launcher"), None, self.quit),
            ]
            self.overlay = {"type": "menu", "title": _("Daya"), "icon": "power", "items": items, "i": 0}
        elif kind == "confirm":
            pass
        elif kind == "options" and g:
            fav = g["id"] in self.cfg.get("favorites", [])
            st = self.cfg.get("status", {}).get(g["id"])
            st_label = {"playing": _("Sedang dimainkan"), "done": _("Tamat")}.get(st, _("Belum ada status"))
            items = [
                ("play", _("Mainkan"), None, lambda: (self.close_overlay(), self.play_selected())),
                ("star", _("Hapus dari Favorit") if fav else _("Tambah ke Favorit"), None, lambda: self.toggle_fav(g)),
                ("flag", _("Status"), lambda: st_label, lambda: self.cycle_status(g)),
                ("image", _("Buka tangkapan layar"), lambda: str(len(shots_for(self.cfg, g["display"]))), lambda: self.open_shots(g)),
                ("folder", _("Buka lokasi file"), None, lambda: open_path(g["install"] or Path(g["launch"]).parent)),
                ("image", _("Cari ulang artwork game ini"), None, lambda: self.redownload([g])),
                ("eye_off" if not g["hidden"] else "eye", _("Sembunyikan dari beranda") if not g["hidden"] else _("Tampilkan lagi di beranda"), None, lambda: self.toggle_hide(g)),
            ]
            if g["source"] == "Folder" and (g.get("install") or g.get("launch")):
                items.insert(4, ("play", _("Pilih file .exe"), lambda gg=g: Path(self.cfg.get("exe_overrides", {}).get(gg["id"], gg.get("launch", ""))).name or "-", lambda: self.choose_exe(g)))
            if g["source"] == "Epic":
                items.append(("store", _("Buka Epic Games Launcher"), None, lambda: open_path("com.epicgames.launcher://store")))
            elif g.get("appid") and g["source"] != "Xbox":
                items.append(("store", _("Lihat di Steam"), None, lambda: open_path(f"steam://store/{g['appid']}")))
            items.append(("info", _("Info"), lambda: f"{g['source']} · ID {g.get('appid') or '-'}", None))
            self.overlay = {"type": "menu", "title": g["display"], "icon": "dots", "items": items, "i": keep_i}
        elif kind in ("library", "search"):
            self.overlay = {"type": "grid", "mode": kind, "query": "", "i": 0, "scroll": 0.0,
                            "sort": int(self.cfg.get("grid_sort", 0)) % len(self.SORTS), "filt": 0, "chips": []}
            if kind == "search":
                pygame.key.start_text_input()

    def close_overlay(self):
        if self.overlay and self.overlay.get("type") in ("grid", "input"):
            pygame.key.stop_text_input()
        self.overlay = None

    def open_key_input(self):
        self.overlay = {"type": "input", "title": _("SteamGridDB API key"), "icon": "key",
                        "value": self.cfg.get("steamgriddb_api_key", ""), "back_to": "settings"}
        pygame.key.start_text_input()

    def paste_text(self):
        try:
            t = pygame.scrap.get_text()
            if t:
                return t
        except Exception:
            pass
        if sys.platform == "win32":
            try:
                return subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"], capture_output=True,
                                      text=True, creationflags=NO_WINDOW_FLAG, timeout=10).stdout
            except Exception:
                pass
        return ""

    def save_key(self, key):
        key = key.strip()
        self.close_overlay()
        if not key:
            self.cfg["steamgriddb_api_key"] = ""
            self.save_cfg()
            self.notify(_("API key dihapus"))
            return
        self.notify(_("Memeriksa API key…"))

        def work():
            if ArtFetcher.check_sgdb_key(key):
                self.cfg["steamgriddb_api_key"] = key
                self.save_cfg()
                self.notify(_("API key valid. Mencari logo & artwork…"))
                self.fetcher.submit([g for g in self.all_games if not (g.get("cover") and g.get("hero") and g.get("logo"))], retry=True)
            else:
                self.notify(_("API key tidak valid"))
        threading.Thread(target=work, daemon=True).start()

    def quit(self):
        self.running = False

    def toggle_lang(self):
        LANG["code"] = "en" if LANG["code"] == "id" else "id"
        self.cfg["language"] = LANG["code"]
        self.save_cfg()
        self.cache = {k: v for k, v in self.cache.items() if k[0] != "libtile"}
        i = self.overlay["i"] if self.overlay else 0
        self.open_menu("settings", keep_i=i)  # buka ulang agar label ikut berganti
        self.notify(_("Bahasa: Indonesia"))

    def toggle_fullscreen(self):
        self.cfg["fullscreen"] = not self.cfg.get("fullscreen", True)
        self.save_cfg()
        self.setup_display()

    def toggle_sound(self):
        self.cfg["ui_sounds"] = self.sounds.enabled = not self.cfg.get("ui_sounds", True)
        self.save_cfg()

    def toggle_art(self):
        self.cfg["auto_artwork"] = not self.cfg.get("auto_artwork", True)
        self.save_cfg()
        if self.cfg["auto_artwork"]:
            self.fetcher.submit(self.all_games)

    def toggle_drives(self):
        self.cfg["auto_drives"] = not self.cfg.get("auto_drives", True)
        self.save_cfg()
        self.rescan()
        self.notify(_("{} game ditemukan").format(len(self.all_games)))
        self.open_menu("settings", keep_i=4)

    def toggle_locked(self):
        self.cfg["hide_locked"] = not self.cfg.get("hide_locked", False)
        self.save_cfg()
        self.rescan()
        self.notify(_("{} game ditampilkan").format(len([g for g in self.all_games if not g["hidden"]])))
        self.open_menu("settings", keep_i=5)

    def toggle_hidden(self):
        self.cfg["show_hidden"] = not self.cfg.get("show_hidden", False)
        self.save_cfg()
        self.apply_tab(keep=self.sel["id"] if self.sel else None)

    def toggle_startup(self):
        err = set_startup(not startup_link().exists())
        self.notify(err or (_("Launcher akan terbuka saat Windows menyala") if startup_link().exists() else _("Autostart dimatikan")))

    def toggle_fav(self, g):
        fav = list(self.cfg.get("favorites", []))
        if g["id"] in fav:
            fav.remove(g["id"])
            msg = _("{} dihapus dari Favorit")
        else:
            fav.append(g["id"])
            msg = _("{} ditambahkan ke Favorit")
        self.cfg["favorites"] = fav
        self.save_cfg()
        self.notify(msg.format(g["display"]))
        self.open_menu("options", keep_i=1)
        self.apply_tab(keep=g["id"])

    def cycle_status(self, g):
        st = dict(self.cfg.get("status", {}))
        nxt = {None: "playing", "playing": "done", "done": None}[st.get(g["id"])]
        if nxt:
            st[g["id"]] = nxt
        else:
            st.pop(g["id"], None)
        self.cfg["status"] = st
        self.save_cfg()
        label = {"playing": _("Sedang dimainkan"), "done": _("Tamat")}.get(nxt, _("Belum ada status"))
        self.notify(_("Status {}: {}").format(g["display"], label))
        self.open_menu("options", keep_i=2)
        self.apply_tab(keep=g["id"])

    def open_shots(self, g):
        d = screenshot_root(self.cfg) / shot_dirname(g["display"])
        d.mkdir(parents=True, exist_ok=True)
        open_path(d)

    def screenshot(self):
        title = "Desktop"
        running = [x for x in self.all_games if x["id"] in self.tracker.running]
        if running:
            title = running[0]["display"]
        elif self.focused and self.sel:
            title = self.sel["display"]

        def work():
            path = take_screenshot(self.cfg, title)
            if path:
                self.sounds.play("shutter")
                self.notify(_("Tangkapan layar disimpan"))
                self.cache = {k: v for k, v in self.cache.items() if k[0] != "shot"}
            else:
                self.notify(_("Gagal mengambil tangkapan layar"))
        threading.Thread(target=work, daemon=True).start()

    def toggle_console(self):
        self.cfg["console_mode"] = not self.cfg.get("console_mode", False)
        self.save_cfg()
        self.notify(_("Muncul lagi setelah game ditutup") if self.cfg["console_mode"] else _("Mode konsol") + ": " + _("Mati"))

    def confirm_power(self, action):
        label = {"sleep": _("Mode tidur"), "restart": _("Mulai ulang PC"), "shutdown": _("Matikan PC")}[action]
        items = [
            ("check", _("Ya, lanjutkan"), None, lambda: self.do_power(action)),
            ("exit", _("Batal"), None, lambda: self.open_menu("power")),
        ]
        self.overlay = {"type": "menu", "title": label + " — " + _("Yakin?"), "icon": "power", "items": items, "i": 1,
                        "note": _("Semua pekerjaan yang belum disimpan akan hilang") if action != "sleep" else None}

    def do_power(self, action):
        self.close_overlay()
        if sys.platform != "win32":
            self.notify(_("Hanya tersedia di Windows"))
            return
        cmd = {"shutdown": ["shutdown", "/s", "/t", "0"], "restart": ["shutdown", "/r", "/t", "0"],
               "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]}[action]
        try:
            subprocess.Popen(cmd, creationflags=NO_WINDOW_FLAG)
        except Exception as e:
            self.notify(str(e))

    def summon_force(self):
        self.focused = False
        self.summon()
        self.focused = True

    def toggle_hide(self, g):
        hidden = set(self.cfg.get("hidden", []))
        hidden.symmetric_difference_update({g["id"]})
        self.cfg["hidden"] = sorted(hidden)
        g["hidden"] = g["id"] in hidden
        self.save_cfg()
        self.close_overlay()
        self.apply_tab()
        self.notify((_("{} disembunyikan") if g["hidden"] else _("{} ditampilkan lagi")).format(g['display']))

    def redownload(self, games):
        for g in games:
            d = ART_DIR / safe_name(g["id"])
            for f in d.glob("*.*"):
                f.unlink(missing_ok=True)
        self.fetcher.submit(games, force=True)
        self.close_overlay()
        self.notify(_("Mencari artwork…"))

    def redownload_all(self):
        self.redownload(self.all_games)

    def open_game_folder(self):
        for p in self.cfg.get("game_folders", []):
            if Path(p).is_dir():
                open_path(p)
                return
        self.notify(_("Folder game tidak ditemukan. Cek config.json"))

    # ---------------------------------------------------------------- input
    # ---------------------------------------------------------------- tahan arah = ulang otomatis
    HOLD_DELAY = 0.34

    def hold_start(self, src, d, iv):
        self.holds[src] = {"d": d, "iv": iv, "next": time.perf_counter() + self.HOLD_DELAY}

    def hold_stop(self, src):
        self.holds.pop(src, None)

    def pump_holds(self):
        if not self.holds:
            return
        if not self.focused:
            self.holds.clear()
            return
        now = time.perf_counter()
        pressed = None
        for src, h in list(self.holds.items()):
            if src[0] == "kb":
                pressed = pressed or pygame.key.get_pressed()
                if not pressed[src[1]]:
                    self.holds.pop(src, None)
                    continue
            elif src[0] == "pad" and src[1] not in self.pad_down:
                self.holds.pop(src, None)
                continue
            n = 0
            while now >= h["next"] and n < 3:
                self.nav(h["d"])
                h["next"] += h["iv"]
                n += 1
            if now >= h["next"]:
                h["next"] = now + h["iv"]

    def nav(self, d):
        """d: 'left' | 'right' | 'up' | 'down' | 'ok' | 'back' | 'l1' | 'r1'"""
        ov = self.overlay
        if ov:
            return self.nav_overlay(d)
        if self.zone == "mouse":
            self.zone = "row"
            self.hover_tile = None
            if d in ("left", "right", "up", "down"):
                return                       # tekan pertama hanya memunculkan fokus kembali
        if d == "back":
            if self.zone != "row":
                self.zone = "row"
                self.sounds.play("back")
            else:
                self.open_menu("profile")
            return
        if d in ("l1", "r1"):
            self.switch_tab(self.tab + (1 if d == "r1" else -1))
            return
        if self.zone == "top":
            if d in ("left", "right"):
                self.top_index = max(0, min(len(self.TABS) + len(self.TOP_ICONS) - 1, self.top_index + (1 if d == "right" else -1)))
                self.sounds.play("move")
            elif d == "down":
                self.zone = "row"
                self.sounds.play("move")
            elif d == "ok":
                if self.top_index < len(self.TABS):
                    self.switch_tab(self.top_index)
                else:
                    self.open_menu(self.TOP_ICONS[self.top_index - len(self.TABS)])
        elif self.zone == "row":
            if d in ("left", "right") and self.games:
                n = len(self.games)  # indeks n = tile Pustaka
                new = max(0, min(n, self.index + (1 if d == "right" else -1)))
                if new != self.index:
                    self.index = new
                    self.sounds.play("move")
            elif d == "up":
                self.zone = "top"
                self.top_index = self.tab
                self.sounds.play("move")
            elif d == "down" and self.index < len(self.games):
                self.zone = "actions"
                self.action_index = 0
                self.sounds.play("move")
            elif d == "ok":
                if self.index >= len(self.games):
                    self.open_menu("library")
                else:
                    self.play_selected()
        elif self.zone == "actions":
            if d in ("left", "right"):
                self.action_index = 1 if d == "right" else 0
                self.sounds.play("move")
            elif d == "up":
                self.zone = "row"
                self.sounds.play("move")
            elif d == "ok":
                if self.action_index == 0:
                    self.play_selected()
                else:
                    self.open_menu("options")

    SORTS = ["Nama", "Terakhir dimainkan", "Waktu bermain", "Ukuran"]
    FILTERS = ["Semua", "Favorit", "Steam", "Folder", "Belum dimainkan", "Tamat"]

    def grid_games(self):
        ov = self.overlay
        q = norm(ov.get("query", ""))
        show_hidden = self.cfg.get("show_hidden", False)
        games = [g for g in self.all_games if show_hidden or not g["hidden"] or ov["mode"] == "library"]
        if q:
            games = [g for g in games if q in norm(g["display"]) or q in norm(g["title"])]
        f = self.FILTERS[ov.get("filt", 0) % len(self.FILTERS)]
        if f == "Favorit":
            fav = set(self.cfg.get("favorites", []))
            games = [g for g in games if g["id"] in fav]
        elif f in ("Steam", "Folder") + STORE_SOURCES:
            games = [g for g in games if g["source"] == f]
        elif f == "Belum dimainkan":
            games = [g for g in games if not g["last"] and not g["playtime"]]
        elif f == "Tamat":
            st = self.cfg.get("status", {})
            games = [g for g in games if st.get(g["id"]) == "done"]
        mode = ov.get("sort", 0)
        name = lambda g: g["display"].lower()
        if mode == 1:
            return sorted(games, key=lambda g: (-g["last"], name(g)))
        if mode == 2:
            return sorted(games, key=lambda g: (-g["playtime"], name(g)))
        if mode == 3:
            return sorted(games, key=lambda g: (-(g.get("size") or 0), name(g)))
        return sorted(games, key=name)

    def cycle_grid(self, what):
        ov = self.overlay
        if not ov or ov.get("type") != "grid":
            return
        if what == "sort":
            ov["sort"] = (ov["sort"] + 1) % len(self.SORTS)
            self.cfg["grid_sort"] = ov["sort"]
            self.save_cfg()
        else:
            ov["filt"] = (ov["filt"] + 1) % len(self.FILTERS)
        ov["i"], ov["scroll"] = 0, 0.0
        self.sounds.play("move")

    def nav_overlay(self, d):
        ov = self.overlay
        if ov["type"] == "input":
            if d == "ok":
                if ov.get("kind") == "name":
                    self.cfg["display_name"] = ov["value"].strip()
                    self.save_cfg()
                    self.close_overlay()
                    self.notify(_("Nama disimpan"))
                    self.open_menu("profile", keep_i=6)
                else:
                    self.save_key(ov["value"])
            elif d == "back":
                self.close_overlay()
                if ov.get("kind") == "name":
                    self.open_menu("profile", keep_i=6)
                else:
                    self.open_menu("settings", keep_i=8)
            return
        if ov["type"] == "avatars":
            n, cols = len(ov["opts"]), ov.get("cols", 6)
            step = {"left": -1, "right": 1, "up": -cols, "down": cols}.get(d)
            if step:
                ov["i"] = max(0, min(n - 1, ov["i"] + step))
                self.sounds.play("move")
            elif d == "ok":
                self.sounds.play("select")
                self.choose_avatar(ov["opts"][ov["i"]])
            elif d == "back":
                self.sounds.play("back")
                self.close_overlay()
                self.open_menu("profile", keep_i=5)
            return
        if ov["type"] in ("panel", "stats"):
            if d in ("back", "ok"):
                self.sounds.play("back")
                self.close_overlay()
            return
        if d == "back":
            self.sounds.play("back")
            self.close_overlay()
            return
        if ov["type"] == "grid" and d in ("l1", "r1"):
            self.cycle_grid("sort" if d == "l1" else "filter")
            return
        if ov["type"] == "menu":
            items = ov["items"]
            if d in ("up", "down"):
                ov["i"] = (ov["i"] + (1 if d == "down" else -1)) % len(items)
                self.sounds.play("move")
            elif d == "ok":
                action = items[ov["i"]][3]
                if action:
                    self.sounds.play("select")
                    action()
        else:
            games = self.grid_games()
            cols = self.grid_cols()
            if not games:
                return
            step = {"left": -1, "right": 1, "up": -cols, "down": cols}.get(d)
            if step:
                ov["i"] = max(0, min(len(games) - 1, ov["i"] + step))
                self.sounds.play("move")
            elif d == "ok":
                g = games[ov["i"]]
                self.close_overlay()
                if g["hidden"] and not self.cfg.get("show_hidden"):
                    self.toggle_hide(g)
                self.tab = 0
                self.apply_tab(keep=g["id"])
                self.zone = "row"
                self.sounds.play("select")

    def handle(self, e):
        if e.type == pygame.QUIT:
            return False
        if e.type in (pygame.WINDOWFOCUSGAINED, getattr(pygame, "WINDOWRESTORED", -1), getattr(pygame, "WINDOWSHOWN", -1)):
            self.focused = True
            self.pad_down.clear()
            return True
        if e.type in (pygame.WINDOWFOCUSLOST, getattr(pygame, "WINDOWMINIMIZED", -1)):
            self.focused = False
            self.pad_down.clear()
            return True
        # ---- controller saat launcher di belakang: HANYA tombol panggil yang diproses ----
        if e.type == pygame.CONTROLLERBUTTONDOWN:
            self.pad_down.add(e.button)
            if e.button == pygame.CONTROLLER_BUTTON_BACK:
                self.back_down_at = time.time()
                self.combo_used = False
            combo = {pygame.CONTROLLER_BUTTON_BACK, pygame.CONTROLLER_BUTTON_START} <= self.pad_down
            if combo:
                self.combo_used = True
            if e.button == pygame.CONTROLLER_BUTTON_GUIDE or combo:
                if not self.focused:
                    self.summon()
                    return True
                if combo:
                    return True
            if not self.focused:
                return True
        elif e.type == pygame.CONTROLLERBUTTONUP:
            self.pad_down.discard(e.button)
            self.hold_stop(("pad", e.button))
            # Share/Create ditekan sebentar (tanpa Options) = screenshot
            if e.button == pygame.CONTROLLER_BUTTON_BACK and not self.combo_used and self.back_down_at \
                    and time.time() - self.back_down_at < 0.6:
                self.screenshot()
            if e.button == pygame.CONTROLLER_BUTTON_BACK:
                self.back_down_at = 0
            return True
        elif e.type in (pygame.CONTROLLERAXISMOTION, pygame.JOYBUTTONDOWN, pygame.JOYHATMOTION) and not self.focused:
            return True
        ov = self.overlay
        typing = ov and (ov.get("mode") == "search" or ov.get("type") == "input")
        if e.type == pygame.TEXTINPUT and typing:
            if ov["type"] == "input":
                ov["value"] += e.text
            else:
                ov["query"] += e.text
                ov["i"] = 0
            return True
        if e.type == pygame.KEYDOWN:
            k = e.key
            if typing and ov["type"] == "input":
                if k == pygame.K_v and e.mod & pygame.KMOD_CTRL:
                    ov["value"] += self.paste_text().strip()
                    return True
                if k == pygame.K_BACKSPACE:
                    ov["value"] = ov["value"][:-1]
                    return True
                if k == pygame.K_DELETE:
                    ov["value"] = ""
                    return True
            if typing and ov.get("mode") == "search" and k == pygame.K_BACKSPACE:
                ov["query"] = ov["query"][:-1]
                ov["i"] = 0
                return True
            if not typing and ((k == pygame.K_f and e.mod & pygame.KMOD_CTRL) or (k == pygame.K_SLASH and not ov)):
                self.open_menu("search")
                return True
            keymap = {
                pygame.K_LEFT: "left", pygame.K_RIGHT: "right", pygame.K_UP: "up", pygame.K_DOWN: "down",
                pygame.K_RETURN: "ok", pygame.K_KP_ENTER: "ok", pygame.K_ESCAPE: "back",
            }
            if not typing:
                keymap.update({pygame.K_a: "left", pygame.K_d: "right", pygame.K_w: "up", pygame.K_s: "down",
                               pygame.K_SPACE: "ok", pygame.K_q: "l1", pygame.K_e: "r1", pygame.K_BACKSPACE: "back"})
            if k == pygame.K_TAB:
                self.nav("l1" if e.mod & pygame.KMOD_SHIFT else "r1")
            elif k == pygame.K_F5:
                self.rescan()
                self.notify(_("{} game ditemukan").format(len(self.all_games)))
            elif k == pygame.K_F11:
                self.toggle_fullscreen()
            elif k in keymap:
                if keymap[k] == "back" and not ov and self.zone == "row" and k == pygame.K_ESCAPE:
                    self.open_menu("profile")  # Esc di beranda = menu profil (berisi Keluar)
                else:
                    self.nav(keymap[k])
                    if keymap[k] in ("left", "right", "up", "down"):
                        self.hold_start(("kb", k), keymap[k], 0.085)
        elif e.type == pygame.KEYUP:
            self.hold_stop(("kb", e.key))
        # ---- controller (pemetaan seragam PS/Xbox) ----
        elif e.type == pygame.CONTROLLERDEVICEADDED and sdl_controller:
            self.pad_added(e.device_index, silent=time.time() - self.started < 4)
        elif e.type == pygame.CONTROLLERDEVICEREMOVED:
            self.pad_removed(getattr(e, "instance_id", None))
        elif e.type == pygame.CONTROLLERBUTTONDOWN:
            m = {pygame.CONTROLLER_BUTTON_A: "ok", pygame.CONTROLLER_BUTTON_B: "back",
                 pygame.CONTROLLER_BUTTON_DPAD_LEFT: "left", pygame.CONTROLLER_BUTTON_DPAD_RIGHT: "right",
                 pygame.CONTROLLER_BUTTON_DPAD_UP: "up", pygame.CONTROLLER_BUTTON_DPAD_DOWN: "down",
                 pygame.CONTROLLER_BUTTON_LEFTSHOULDER: "l1", pygame.CONTROLLER_BUTTON_RIGHTSHOULDER: "r1"}
            if e.button in m:
                self.nav(m[e.button])
                if m[e.button] in ("left", "right", "up", "down"):
                    self.pad_down.add(e.button)
                    self.hold_start(("pad", e.button), m[e.button], 0.10)
            elif e.button == pygame.CONTROLLER_BUTTON_GUIDE:
                if ov and ov["type"] == "panel":
                    self.close_overlay()
                elif not ov:
                    self.open_menu("panel")
            elif e.button == pygame.CONTROLLER_BUTTON_START:
                self.open_menu("settings") if not ov else self.close_overlay()
            elif e.button == pygame.CONTROLLER_BUTTON_Y:
                self.open_menu("search")
            elif e.button == pygame.CONTROLLER_BUTTON_X and not ov and self.sel:
                self.open_menu("options")
        elif e.type == pygame.CONTROLLERAXISMOTION and e.axis in (pygame.CONTROLLER_AXIS_LEFTX, pygame.CONTROLLER_AXIS_LEFTY):
            v = e.value / 32767
            key = e.axis
            src = ("ax", key)
            if abs(v) < 0.35:
                self.axis_state[key] = False
                self.hold_stop(src)
            else:
                if key == pygame.CONTROLLER_AXIS_LEFTX:
                    d = "right" if v > 0 else "left"
                else:
                    d = "down" if v > 0 else "up"
                # makin jauh stik didorong, makin cepat pengulangannya (0.20 dtk -> 0.08 dtk)
                iv = 0.20 - 0.12 * min(1.0, max(0.0, (abs(v) - 0.7) / 0.3))
                h = self.holds.get(src)
                if abs(v) > 0.7 and (not self.axis_state.get(key) or (h and h["d"] != d)):
                    self.axis_state[key] = True
                    self.nav(d)
                    self.hold_start(src, d, iv)
                elif h and h["d"] == d:
                    h["iv"] = iv
        # ---- joystick generik (bila bukan game controller yang dikenal) ----
        elif e.type == pygame.JOYDEVICEADDED:
            j = pygame.joystick.Joystick(e.device_index)
            self.joys[j.get_instance_id()] = j
        elif e.type == pygame.JOYBUTTONDOWN and e.instance_id not in self.ctrl_joy_ids:
            self.nav({0: "ok", 1: "back", 4: "l1", 5: "r1"}.get(e.button, ""))
        elif e.type == pygame.JOYHATMOTION and e.instance_id not in self.ctrl_joy_ids:
            x, y = e.value
            self.hold_stop(("hat", 0))
            d = ("right" if x > 0 else "left") if x else (("up" if y > 0 else "down") if y else None)
            if d:
                self.nav(d)
                self.hold_start(("hat", 0), d, 0.10)
        # ---- mouse ----
        elif e.type == pygame.MOUSEWHEEL:
            if ov and ov["type"] == "grid":
                self.nav("down" if e.y < 0 else "up")
            elif ov:
                self.nav("down" if e.y < 0 else "up")
            else:
                self.nav("right" if (e.y < 0 or e.x > 0) else "left")
        elif e.type == pygame.MOUSEMOTION:
            self.hover(e.pos)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            self.click(e.pos)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 3:
            self.nav("back")
        return True

    def hover(self, pos):
        ov = self.overlay
        over = False
        if ov:
            for i, r in ov.get("rects", []):
                if r.collidepoint(pos):
                    over = True
                    if ov.get("i") != i and ov["type"] in ("menu", "avatars"):
                        ov["i"] = i
                    break
        else:
            self.hover_tile = None
            for kind, i, r in getattr(self, "hit", []):
                if r.collidepoint(pos):
                    over = True
                    if kind == "action" and (self.zone != "actions" or self.action_index != i):
                        self.zone, self.action_index = "actions", i
                    elif kind == "top" and (self.zone != "top" or self.top_index != i):
                        self.zone, self.top_index = "top", i
                    elif kind == "tile":
                        self.zone, self.hover_tile = "mouse", i
                    break
            else:
                self.zone = "mouse"          # kursor di latar: tidak ada yang tersorot
        want = "hand" if over else "arrow"
        if getattr(self, "_cursor", None) != want:
            self._cursor = want
            try:
                pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND if over else pygame.SYSTEM_CURSOR_ARROW)
            except Exception:
                pass

    def click(self, pos):
        ov = self.overlay
        if ov:
            for what, r in ov.get("chips", []):
                if r.collidepoint(pos):
                    self.cycle_grid(what)
                    return
            for i, r in ov.get("rects", []):
                if r.collidepoint(pos):
                    if ov["type"] == "menu":
                        ov["i"] = i
                    else:
                        ov["i"] = i
                    self.nav_overlay("ok")
                    return
            if not ov.get("panel") or not ov["panel"].collidepoint(pos):
                self.close_overlay()
            return
        for kind, i, r in getattr(self, "hit", []):
            if r.collidepoint(pos):
                if kind == "top":
                    self.zone = "row"                 # setelah klik, fokus kembali ke deretan game
                    if i < len(self.TABS):
                        self.switch_tab(i)
                    else:
                        self.open_menu(self.TOP_ICONS[i - len(self.TABS)])
                elif kind == "tile":
                    # klik cover hanya MEMILIH game; game dibuka lewat tombol Mainkan
                    if i >= len(self.games):          # tile Pustaka Game
                        self.zone, self.index = "row", i
                        self.open_menu("library")
                    elif i == self.index:             # klik lagi -> sorot tombol Mainkan
                        self.zone, self.action_index = "actions", 0
                        self.sounds.play("move")
                    else:
                        self.zone, self.index = "row", i
                        self.sounds.play("move")
                elif kind == "action":
                    self.zone, self.action_index = "actions", i
                    self.nav("ok")
                return

    # ---------------------------------------------------------------- render
    def default_bg(self):
        """Latar bawaan ala PS5: biru malam dalam, cahaya lembut (gaussian, tanpa cincin), pita gelombang halus & bokeh tipis."""
        key = ("bg", "__default__")
        if key in self.cache:
            return self.cache[key]
        W, H = self.bg_size()
        k = 6
        sw, sh = max(64, W // k), max(40, H // k)
        asp = W / H
        glows = [(0.80, 0.18, 0.34, (45, 115, 255), 0.95), (0.08, 0.95, 0.42, (105, 60, 225), 0.55),
                 (0.50, 0.80, 0.26, (0, 160, 255), 0.30), (1.0, 0.85, 0.30, (35, 80, 210), 0.45),
                 (0.30, 0.10, 0.30, (60, 90, 230), 0.22)]
        waves = [(0.055, 0.70, 0.0, 0.050, (110, 175, 255), 0.30), (0.045, 0.76, 1.3, 0.038, (150, 130, 255), 0.22),
                 (0.065, 0.83, 2.4, 0.060, (80, 150, 255), 0.18)]
        wy = []
        for amp, off, ph, th, col, st in waves:
            wy.append([off + amp * math.sin(x / sw * math.pi * 2 + ph) + 0.4 * amp * math.sin(x / sw * math.pi * 5 + ph * 2) for x in range(sw)])
        buf = bytearray(sw * sh * 3)
        i = 0
        for y in range(sh):
            fy = y / sh
            r0, g0, b0 = lerp(11, 3, fy), lerp(26, 6, fy), lerp(78, 20, fy)
            for x in range(sw):
                fx = x / sw
                r, g, b = r0, g0, b0
                for gx, gy, rad, col, st in glows:
                    d2 = ((fx - gx) * asp) ** 2 + (fy - gy) ** 2
                    v = math.exp(-d2 / (rad * rad * 0.55)) * st
                    r += col[0] * v * 0.80
                    g += col[1] * v * 0.80
                    b += col[2] * v * 0.80
                for (amp, off, ph, th, col, st), ys in zip(waves, wy):
                    d = (fy - ys[x]) / th
                    v = math.exp(-d * d) * st * (0.55 + 0.45 * math.sin(fx * math.pi * 1.6 + ph))
                    r += col[0] * v * 0.70
                    g += col[1] * v * 0.70
                    b += col[2] * v * 0.70
                buf[i] = min(255, int(r))
                buf[i + 1] = min(255, int(g))
                buf[i + 2] = min(255, int(b))
                i += 3
        small = pygame.image.frombuffer(bytes(buf), (sw, sh), "RGB")
        mid = pygame.transform.smoothscale(small, (sw * 3, sh * 3))          # dua tahap = interpolasi lebih halus
        img = pygame.transform.smoothscale(mid, (W, H)).convert()
        rnd = random.Random(7)                                                  # bokeh sangat tipis
        for _ in range(16):
            d = int(rnd.uniform(40, 150) * self.s)
            glow = radial_glow((d * 2, d * 2), (d, d), d * 0.9, (150, 190, 255), rnd.randint(10, 24))
            img.blit(glow, (rnd.randint(0, W) - d, rnd.randint(0, int(H * 0.8)) - d))
        dither(img)
        self.cache[key] = img
        return img

    def draw_background(self, g):
        gid = g["id"] if g else "__default__"
        if self.bg_for != gid and not getattr(self, "row_moving", False):
            nxt = (self.bg_img(g, block=self.bg_cur is None) if g else self.default_bg())
            if nxt is not None:                                # None = gambar baru belum siap -> tetap tampilkan yang lama (tanpa layar hitam)
                if self.bg_cur is None:
                    self.bg_prev, self.bg_fade = None, 1.0
                else:
                    if self.bg_fade < 1:                       # ganti di tengah crossfade: bekukan tampilan sekarang agar tidak 'kedip gelap'
                        if self.bg_snap is None or self.bg_snap.get_size() != self.bg_cur.get_size():
                            self.bg_snap = pygame.Surface(self.bg_cur.get_size()).convert()
                        snap = self.bg_snap
                        if self.bg_prev is not snap:
                            snap.fill(BG_DARK)
                            if self.bg_prev is not None:
                                snap.blit(self.bg_prev, (0, 0))
                        self.bg_cur.set_alpha(int(255 * self.fade_ease()))
                        snap.blit(self.bg_cur, (0, 0))
                        self.bg_cur.set_alpha(255)
                        self.bg_prev = snap
                    else:
                        self.bg_prev = self.bg_cur
                        self.bg_prev.set_alpha(255)
                    self.bg_fade = 0.0
                self.bg_cur = nxt
                self.bg_for = gid
        self.screen.fill(BG_DARK)
        self.bg_fade = min(1.0, self.bg_fade + self.dt / 0.30)
        x = int(math.sin((time.time() - self.t0) * 0.08) * 12 * self.s) - self.bg_pad
        if self.bg_prev is not None and self.bg_fade < 1:
            self.screen.blit(self.bg_prev, (x, 0))
        if self.bg_cur is not None:
            self.bg_cur.set_alpha(255 if self.bg_fade >= 1 else int(255 * self.fade_ease()))
            self.screen.blit(self.bg_cur, (x, 0))
        self.screen.blit(self.vignette, (0, 0))

    def fade_ease(self):
        t = min(1.0, max(0.0, self.bg_fade))
        return t * t * (3 - 2 * t)

    def warm_assets(self):
        """Siapkan aset game di sekitar pilihan (decode di thread latar, render maks. 1 per frame) agar menggeser tidak tersendat."""
        if not self.games or self.overlay or not self.focused:
            return
        n, s = len(self.games), self.s
        order = [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, 7, 8]
        for off in order:
            i = self.index + off
            if not 0 <= i < n:
                continue
            g = self.games[i]
            for kind in ("cover", "hero", "logo"):
                self.want(g.get(kind))
        for off in order:
            i = self.index + off
            if not 0 <= i < n:
                continue
            g = self.games[i]
            if ("tilebase", g["id"], self.tile_sel) not in self.cache and all(self.want(g.get(k)) for k in ("cover", "hero")):
                self.tile_base(g)
                return
            if abs(off) <= 3 and ("bg", g["id"]) not in self.cache and self.bg_img(g, block=False) is not None:
                return
            if abs(off) <= 2 and g.get("logo") and self.want(g["logo"]):
                lk = ("logo", g["id"], int(600 * s), int(220 * s))
                if lk not in self.cache:
                    self.logo_img(g, int(600 * s), int(220 * s))
                    return

    def focus_ring(self, rect, radius, width=3):
        pygame.draw.rect(self.screen, WHITE, rect, width=max(2, int(width * self.s)), border_radius=radius)

    def draw_topbar(self):
        s = self.s
        x, y = self.left, int(40 * s)
        for i, name in enumerate(self.TABS):
            active = i == self.tab
            t = self.text("tab" if active else "tab_dim", _(self.TAB_LABELS.get(name, name)), WHITE if active else DIM)
            r = pygame.Rect(x, y, t.get_width(), t.get_height())
            if self.zone == "top" and self.top_index == i and not self.overlay:
                self.focus_ring(r.inflate(int(30 * s), int(12 * s)), int(12 * s))
            self.screen.blit(t, r)
            self.hit.append(("top", i, r.inflate(int(20 * s), int(10 * s))))
            x += t.get_width() + int(46 * s)
        # kanan: cari, pengaturan, daya, profil, jam (semua berfungsi)
        clock = self.text("clock", datetime.now().strftime("%H:%M"))
        cx = self.W - int(80 * s) - clock.get_width()
        cy = y + clock.get_height() // 2
        self.screen.blit(clock, (cx, y))
        size = int(38 * s)
        slots = []
        px = cx - int(88 * s)
        nt = len(self.TABS)
        for k in reversed(range(len(self.TOP_ICONS))):
            slots.append((nt + k, px))
            px -= int(86 * s)
        for idx, center_x in slots:
            r = pygame.Rect(0, 0, int(64 * s), int(64 * s))
            r.center = (center_x, cy)
            focused = self.zone == "top" and self.top_index == idx and not self.overlay
            if focused:
                pygame.draw.circle(self.screen, WHITE, r.center, r.w // 2)
            col = (20, 22, 30) if focused else WHITE
            name = self.TOP_ICONS[idx - nt]
            if name == "profile":
                av = self.avatar_img(r.w - int(8 * s))
                self.screen.blit(av, av.get_rect(center=r.center))
                pygame.draw.circle(self.screen, (40, 200, 90), (r.right - int(12 * s), r.bottom - int(12 * s)), int(7 * s))
                pygame.draw.circle(self.screen, BG_DARK, (r.right - int(12 * s), r.bottom - int(12 * s)), int(7 * s), max(1, int(2 * s)))
            else:
                ic = icon({"search": "search", "settings": "gear", "power": "power", "panel": "padps"}[name], size, col)
                self.screen.blit(ic, ic.get_rect(center=r.center))
                if name == "panel" and self.pads:      # titik hijau = ada controller terhubung
                    pygame.draw.circle(self.screen, (40, 200, 90), (r.right - int(14 * s), r.top + int(14 * s)), int(6 * s))
                    pygame.draw.circle(self.screen, BG_DARK, (r.right - int(14 * s), r.top + int(14 * s)), int(6 * s), max(1, int(2 * s)))
            self.hit.append(("top", idx, r))
        # indikator unduh artwork
        if self.fetcher.busy:
            ang = (time.time() * 360) % 360
            c = (px + int(40 * s), cy)
            rr = int(13 * s)
            pygame.draw.arc(self.screen, SOFT, (c[0] - rr, c[1] - rr, rr * 2, rr * 2), math.radians(ang), math.radians(ang + 270), max(2, int(3 * s)))
            done = self.fetcher.total - self.fetcher.busy
            t = self.text("small", _("Artwork {}/{}").format(done, self.fetcher.total), DIM)
            self.screen.blit(t, (c[0] - rr - int(14 * s) - t.get_width(), cy - t.get_height() // 2))

    def badge(self, label):
        t = self.f["badge"].render(label, True, (15, 15, 20))
        pad = int(10 * self.s)
        b = pygame.Surface((t.get_width() + pad * 2, t.get_height() + int(6 * self.s)), pygame.SRCALPHA)
        pygame.draw.rect(b, WHITE, b.get_rect(), border_radius=int(4 * self.s))
        b.blit(t, (pad, int(3 * self.s)))
        return b

    def library_tile(self, px, focused):
        key = ("libtile", "lib", px, focused)
        if key not in self.cache:
            ph = int(px * self.TILE_AR)
            surf = pygame.Surface((px, ph), pygame.SRCALPHA)
            pygame.draw.rect(surf, (36, 38, 48, 240), surf.get_rect(), border_radius=int(px * 0.12))
            ic = icon("library", int(px * 0.5))
            surf.blit(ic, ic.get_rect(center=(px // 2, ph // 2)))
            self.cache[key] = surf
        return self.cache[key]

    def draw_row(self):
        s = self.s
        step = self.tile + self.gap
        self._tile_budget = 2                                  # maks. render tile BARU per frame -> scroll cepat tetap mulus
        big = self.tile_sel - self.tile
        anchor = self.left + int(70 * s)
        tgt = self.index * step
        self.scroll = lerp(self.scroll, tgt, self.damp(15))
        self.row_moving = abs(self.scroll - tgt) > step * 0.8  # masih meluncur cepat?
        if abs(self.scroll - tgt) < 0.4:
            self.scroll = tgt
        x0 = anchor - self.scroll
        sel_rect = None
        n = len(self.games)
        for i in range(n + 1):
            cur = self.scales.get(i, 1.0)
            want_k = self.tile_sel / self.tile if i == self.index else 1.0
            cur = lerp(cur, want_k, self.damp(20))
            if abs(cur - want_k) < 0.002:
                cur = want_k
            self.scales[i] = cur
            x = x0 + i * step + (big if i > self.index else 0)
            px = int(self.tile * cur)
            if x > self.W + 50 or x + px < -60:
                continue
            r = pygame.Rect(int(x), self.row_y, px, int(px * self.TILE_AR))
            if i == n:
                img = self.library_tile(px, i == self.index)
            else:
                g_i = self.games[i]
                built = ("tilebase", g_i["id"], self.tile_sel) in self.cache
                if built or self._tile_budget > 0:
                    if not built:
                        self._tile_budget -= 1
                    img = self.tile_img(g_i, px)
                else:
                    img = self.tile_ph(px)                     # render nanti saat warm_assets sempat
            self.screen.blit(img, r)
            if i < n and self.games[i]["id"] in self.cfg.get("favorites", []):
                st = icon("star", int(22 * s), (255, 210, 80))
                bg = pygame.Rect(0, 0, int(30 * s), int(30 * s))
                bg.topleft = (r.x + int(6 * s), r.y + int(6 * s))
                pygame.draw.circle(self.screen, (10, 12, 18), bg.center, bg.w // 2)
                self.screen.blit(st, st.get_rect(center=bg.center))
            if i < n and self.games[i]["id"] in self.tracker.running:
                dot = (r.right - int(14 * s), r.top + int(14 * s))
                pygame.draw.circle(self.screen, BG_DARK, dot, int(10 * s))
                pygame.draw.circle(self.screen, (40, 210, 100), dot, int(7 * s))
            if i == self.index:
                sel_rect = r
            ring = (self.zone == "row" and i == self.index) or \
                   (self.zone == "mouse" and i == getattr(self, "hover_tile", None))
            if ring and not self.overlay:
                self.focus_ring(r.inflate(int(10 * s), int(10 * s)), int(px * 0.15), 4 if i == self.index else 3)
            self.hit.append(("tile", i, r))
        if sel_rect:
            ly = sel_rect.bottom - int(52 * s)
            lx = sel_rect.right + int(20 * s)
            if self.index == n:
                self.shadow_text("sel", _("Pustaka Game"), (lx, ly), off=2)
            else:
                g = self.sel
                b = self.badge({"Steam": "STEAM", "Epic": "EPIC", "Xbox": "XBOX"}.get(g["source"], "PC"))
                t = self.text("sel", g["display"])
                self.screen.blit(b, (lx, ly + (t.get_height() - b.get_height()) // 2))
                tx = lx + b.get_width() + int(14 * s)
                self.shadow_text("sel", g["display"], (tx, ly), off=2)

    def pill(self, label, ic):
        s = self.s
        t = self.text("pill", label)
        h = int(54 * s)
        w = t.get_width() + int(78 * s)
        p = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.rect(p, (10, 12, 18, 220) if ic != "running" else (22, 120, 64, 235), p.get_rect(), border_radius=int(12 * s))
        i = icon(ic if ic != "running" else "play", int(26 * s))
        p.blit(i, (int(20 * s), (h - i.get_height()) // 2))
        p.blit(t, (int(56 * s), (h - t.get_height()) // 2))
        return p

    def round_button(self, rect, focused, label=None, ic=None):
        s = self.s
        b = pygame.Surface(rect.size, pygame.SRCALPHA)
        r = rect.h // 2
        if focused:
            pygame.draw.rect(b, (255, 255, 255, 255), b.get_rect(), border_radius=r)
            col = (18, 18, 24)
        else:
            pygame.draw.rect(b, (110, 116, 132, 120), b.get_rect(), border_radius=r)
            col = WHITE
        if label:
            t = self.text("btn", label, col)
            b.blit(t, t.get_rect(center=(rect.w // 2, rect.h // 2)))
        if ic:
            i = icon(ic, int(38 * s), col)
            b.blit(i, i.get_rect(center=(rect.w // 2, rect.h // 2)))
        self.screen.blit(b, rect)
        if focused:
            self.focus_ring(rect.inflate(int(12 * s), int(12 * s)), r + int(6 * s), 2)

    def draw_hero(self):
        s = self.s
        g = self.sel
        x = self.left + int(30 * s)
        base = self.hero_base()
        logo = self.logo_img(g, int(600 * s), int(220 * s))
        if logo:
            sh = logo.copy()
            sh.fill((0, 0, 0, 120), special_flags=pygame.BLEND_RGBA_MULT)
            self.screen.blit(sh, (x + 4, base - logo.get_height() + 4))
            self.screen.blit(logo, (x, base - logo.get_height()))
        else:
            clean = re.sub(r"[®™©]", "", g["display"]).strip()
            parts = re.split(r"\s*[:\-–—]\s+", clean, maxsplit=1)
            main = parts[0].upper()
            second = parts[1].upper() if len(parts) > 1 else ""
            lines = Launcher.wrap(main, self.f["title"], int(self.W * 0.5))
            if len(lines) > 2:                       # sisa judul pindah ke subjudul, tidak hilang
                second = (" ".join(lines[1:]) + (" " + second if second else "")).strip()
                lines = lines[:1]
            lh = self.f["title"].get_linesize()
            sub_h = self.f["subtitle"].get_linesize() if second else 0
            y = base - len(lines) * lh - sub_h
            for ln in lines:
                self.shadow_text("title", ln, (x, y), off=4)
                y += lh
            if second:
                self.shadow_text("subtitle", second, (x + int(4 * s), y - int(4 * s)), SOFT, 140, 3)
        sub_parts = [p for p in (g.get("genre"), g.get("developer")) if p]
        sub = "  ·  ".join(sub_parts) if sub_parts else (_("Lanjutkan petualanganmu") if g["last"] else _("Siap dimainkan"))
        self.shadow_text("sub", sub, (x, base + int(36 * s)), SOFT, 110, 2)
        y = base + int(110 * s)
        bh = int(72 * s)
        play = pygame.Rect(x, y, int(340 * s), bh)
        more = pygame.Rect(play.right + int(20 * s), y, bh, bh)
        in_actions = self.zone == "actions" and not self.overlay
        is_running = g["id"] in self.tracker.running
        self.round_button(play, in_actions and self.action_index == 0, label=_("Kembali ke game") if is_running else (_("Lanjutkan") if g["last"] else _("Mainkan")))
        self.round_button(more, in_actions and self.action_index == 1, ic="dots")
        self.hit += [("action", 0, play), ("action", 1, more)]
        # pil info kanan
        pills = [(human_time(g["playtime"]), "clock")] if g["playtime"] else [(_("Belum dimainkan"), "clock")]
        size = human_size(g.get("size"))
        if size:
            pills.insert(0, (size, "disk"))
        ach = self.trophies(g)
        if ach and ach["total"]:
            pills.insert(0, (f"{ach['unlocked'] * 100 // ach['total']}%", "trophy"))
        if is_running:
            pills = [p for p in pills if p[0] != _("Belum dimainkan")]
            pills.insert(0, (_("Sedang berjalan"), "running"))
        px = self.W - int(150 * s)
        for label, ic in reversed(pills):
            p = self.pill(label, ic)
            px -= p.get_width()
            self.screen.blit(p, (px, y + (bh - p.get_height()) // 2))
            px -= int(24 * s)

    def hero_base(self):
        """Garis dasar judul/tombol; dinaikkan seperlunya agar kartu di bawahnya tampil utuh."""
        s = self.s
        return min(int(self.H * 0.64), self.H - int(226 * s) - int(16 * s) - int(182 * s) - int(16 * s))

    def draw_cards(self):
        s = self.s
        g = self.sel
        cw, ch = int(520 * s), int(226 * s)
        # kartu tampil utuh (tidak terpotong tepi layar), tapi tetap di bawah tombol aksi
        y = self.hero_base() + int(182 * s) + int(16 * s)
        x = self.left + int(30 * s)
        cards = [
            ("trophy", _("Trofi"), None),
            ("clock", _("Aktivitas"), [(_("Terakhir dimainkan"), human_ago(g["last"])), (_("Waktu bermain"), human_time(g["playtime"]))]),
        ]
        for ic, head, rows in cards:
            if x > self.W:
                break
            card = pygame.Surface((cw, ch), pygame.SRCALPHA)
            pygame.draw.rect(card, (*PANEL, 238), card.get_rect(), border_radius=int(14 * s))
            card.blit(icon(ic, int(26 * s), SOFT), (int(24 * s), int(22 * s)))
            card.blit(self.text("card_h", head, SOFT), (int(62 * s), int(20 * s)))
            cx = int(62 * s)
            if rows is None:
                self.draw_trophy_card(card, g, cw, ch)
                self.screen.blit(card, (x, y))
                x += cw + int(28 * s)
                continue
            for label, val in rows[:2]:
                t = self.ellip("card", val, int(cw * 0.42) if len(rows) > 1 else cw - cx - int(24 * s))
                l = self.text("small", label, DIM)
                if len(rows) == 1:
                    card.blit(l, (int(24 * s), int(62 * s)))
                    is_path = head == _("Lokasi")
                    vt = (self.ellip_path if is_path else self.ellip)("card", val, cw - int(48 * s))
                    card.blit(vt, (int(24 * s), int(88 * s)))
                else:
                    card.blit(l, (int(24 * s) + (cx - int(62 * s)), int(62 * s)))
                    card.blit(t, (int(24 * s) + (cx - int(62 * s)), int(88 * s)))
                    cx += int(240 * s)
            if head == _("Aktivitas"):
                self.draw_activity_extra(card, g, cw, ch)
            self.screen.blit(card, (x, y))
            x += cw + int(28 * s)

    def draw_activity_extra(self, card, g, cw, ch):
        """Sesi terpanjang (kanan atas) + grafik batang 7 hari terakhir."""
        s = self.s
        px = int(24 * s)
        best = best_of(g["id"])
        if best:
            bt = self.text("small", _("Sesi terpanjang") + " " + human_time(best), DIM)
            card.blit(bt, (cw - px - bt.get_width(), int(26 * s)))
        series = days_series(7, g["id"])
        mx = max((v for _d, v in series), default=0)
        n = len(series)
        gap = int(10 * s)
        bw = (cw - px * 2 - gap * (n - 1)) // n
        base = ch - int(44 * s)
        top_h = int(46 * s)
        for i, (d, v) in enumerate(series):
            bx = px + i * (bw + gap)
            h = max(int(4 * s), int(top_h * v / mx)) if mx and v else int(4 * s)
            col = (110, 170, 255) if v else (60, 66, 86)
            if i == n - 1 and v:
                col = (150, 205, 255)
            pygame.draw.rect(card, col, (bx, base - h, bw, h), border_radius=max(2, int(4 * s)))
            lab = self.text("small", "SSRKJSM"[d.weekday()] if LANG["code"] == "id" else "MTWTFSS"[d.weekday()],
                            WHITE if i == n - 1 else DIM)
            card.blit(lab, (bx + (bw - lab.get_width()) // 2, base + int(8 * s)))
        if not mx:
            t = self.text("small", _("Belum ada riwayat 7 hari"), DIM)
            card.blit(t, (px, base - int(52 * s)))

    def draw_trophy_card(self, card, g, cw, ch):
        s = self.s
        ach = self.trophies(g)
        px = int(24 * s)
        if not ach:
            if g["source"] in STORE_SOURCES:
                card.blit(self.text("small", _("Trofi {} tidak tersedia di sini").format(g["source"]), DIM), (px, int(62 * s)))
                card.blit(self.ellip("small", _("Lihat pencapaian di aplikasi {}").format("Epic Games" if g["source"] == "Epic" else "Xbox"),
                                     cw - px * 2, DIM), (px, int(88 * s)))
                return
            card.blit(self.text("small", _("Belum ada data trofi"), DIM), (px, int(62 * s)))
            card.blit(self.ellip("small", _("Buka game ini lewat Steam sekali agar tersinkron"), cw - px * 2, DIM),
                      (px, int(88 * s)))
            return
        u, tot = ach["unlocked"], ach["total"]
        gold = (255, 205, 70)
        # kanan atas: terbuka / total
        head = f"{u} / {tot}" if tot else _("Terbuka {}").format(u)
        cnt = self.text("card_h", head, WHITE)
        card.blit(cnt, (cw - px - cnt.get_width(), int(20 * s)))
        # baris tingkat ala PS5 (jumlah terbuka per tingkat kelangkaan)
        if ach.get("tiers"):
            colw = (cw - px * 2) // 4
            for i, (nm, col) in enumerate(TIERS):
                cx = px + colw * i
                card.blit(icon("trophy", int(30 * s), col), (cx, int(60 * s)))
                v = self.text("card_h", str(ach["tiers"][i]), WHITE)
                card.blit(v, (cx + int(40 * s), int(60 * s) + (int(30 * s) - v.get_height()) // 2))
            by = int(108 * s)
        else:
            by = int(66 * s)
        if tot:
            bw, bh = cw - px * 2, int(12 * s)
            pygame.draw.rect(card, (70, 76, 96, 255), (px, by, bw, bh), border_radius=bh // 2)
            fw = int(bw * u / tot)
            if fw > 0:
                fw = max(fw, bh)
                seg = pygame.Surface((fw, bh), pygame.SRCALPHA)
                for xx in range(fw):
                    k = xx / max(1, fw)
                    pygame.draw.line(seg, (255, int(215 - 50 * k), int(80 - 30 * k)), (xx, 0), (xx, bh))
                mask = pygame.Surface((fw, bh), pygame.SRCALPHA)
                pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, fw, bh), border_radius=bh // 2)
                seg.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
                card.blit(seg, (px, by))
            ty = by + bh + int(10 * s)
            if u >= tot:
                card.blit(icon("check", int(20 * s), gold), (px, ty))
                card.blit(self.text("small", _("Selesai 100%"), gold), (px + int(28 * s), ty))
            else:
                if not ach.get("tiers"):
                    card.blit(self.text("small", _("Terbuka {}").format(u) + "   ·   " + _("Terkunci {}").format(tot - u), DIM), (px, ty))
                pc = self.text("small", f"{u * 100 // tot}%", SOFT)
                card.blit(pc, (cw - px - pc.get_width(), ty))
        got = sorted((i for i in ach["items"] if i["got"] and i["time"] > 1), key=lambda i: -i["time"])
        if got:
            yy = by + int(54 * s)
            card.blit(self.text("small", _("Terbaru"), DIM), (px, yy))
            nm = self.ellip("card", ach_text(got[0]["name"]), cw - px * 2, WHITE)
            card.blit(nm, (px, yy + int(26 * s)))

    def shot_thumb(self, path, w, h):
        key = ("shot", str(path), w, h)
        if key not in self.cache:
            try:
                img = pygame.image.load(str(path)).convert()
                self.cache[key] = self.rounded(self.fill_crop(img, (w, h)), int(8 * self.s))
            except Exception:
                self.cache[key] = None
        return self.cache[key]

    def avatar_tile(self, opt, d):
        kind, val = opt
        if kind == "file":
            key = ("avatar", "filetile", d)
            if key not in self.cache:
                t = pygame.Surface((d, d), pygame.SRCALPHA)
                _orig_circle(t, (48, 54, 74), (d // 2, d // 2), d // 2)
                ic = icon("image", int(d * 0.42), SOFT)
                t.blit(ic, ic.get_rect(center=(d // 2, d // 2)))
                self.cache[key] = t
            return self.cache[key]
        return self.avatar_img(d, (kind, val))

    def draw_avatars(self, ov):
        s = self.s
        e = self.ov_ease(ov)
        self.dim(200 * e)
        opts, cols = ov["opts"], ov.get("cols", 6)
        rows = (len(opts) + cols - 1) // cols
        d, gap = int(112 * s), int(34 * s)
        pad = int(48 * s)
        w = pad * 2 + cols * d + (cols - 1) * gap
        h = int(130 * s) + rows * (d + gap) + int(70 * s)
        panel = pygame.Rect((self.W - w) // 2, (self.H - h) // 2 + int((1 - e) * 28 * s), w, h)
        ov["panel"] = panel
        surf = pygame.Surface(panel.size, pygame.SRCALPHA)
        pygame.draw.rect(surf, (*PANEL, 250), surf.get_rect(), border_radius=int(22 * s))
        pygame.draw.rect(surf, (255, 255, 255, 26), surf.get_rect(), width=1, border_radius=int(22 * s))
        surf.blit(icon("image", int(36 * s), SOFT), (pad, int(38 * s)))
        surf.blit(self.text("menu_h", _("Pilih foto profil")), (pad + int(54 * s), int(32 * s)))
        hint = self.text("small", _("Enter pilih    Esc kembali"), DIM)
        surf.blit(hint, (w - pad - hint.get_width(), int(46 * s)))
        ov["rects"] = []
        top = int(124 * s)
        for i, opt in enumerate(opts):
            r_, c_ = divmod(i, cols)
            cx = pad + c_ * (d + gap) + d // 2
            cy = top + r_ * (d + gap) + d // 2
            focused = i == ov["i"]
            size = int(d * (1.08 if focused else 0.92))
            tile = self.avatar_tile(opt, d)
            if size != d:
                tile = pygame.transform.smoothscale(tile, (size, size))
            if focused:
                pygame.draw.circle(surf, WHITE, (cx, cy), size // 2 + int(6 * s), width=max(2, int(4 * s)))
            surf.blit(tile, tile.get_rect(center=(cx, cy)))
            if i == ov.get("cur"):
                b = int(30 * s)
                bx, by = cx + int(size * 0.33), cy + int(size * 0.33)
                pygame.draw.circle(surf, (52, 199, 89), (bx, by), b // 2)
                ck = icon("check", int(b * 0.7), WHITE)
                surf.blit(ck, ck.get_rect(center=(bx, by)))
            ov["rects"].append((i, pygame.Rect(panel.x + cx - d // 2, panel.y + cy - d // 2, d, d)))
        kind, val = opts[ov["i"]]
        if kind == "preset":
            label = _("Avatar {}").format(int(val) + 1)
        else:
            label = {"steam": _("Foto profil Steam"), "initial": _("Inisial nama"), "file": _("Pilih dari file…")}.get(kind, "")
        lt = self.text("card_h", label, WHITE)
        surf.blit(lt, lt.get_rect(center=(w // 2, h - int(42 * s))))
        self.screen.blit(surf, panel)

    def draw_stats(self, ov):
        s = self.s
        self.dim(235)
        e = 1 - (1 - min(1.0, (time.time() - ov["t0"]) / 0.35)) ** 3
        w, h = int(1280 * s), int(800 * s)
        panel = pygame.Rect((self.W - w) // 2, (self.H - h) // 2 + int((1 - e) * 30 * s), w, h)
        ov["panel"] = panel
        surf = pygame.Surface(panel.size, pygame.SRCALPHA)
        pygame.draw.rect(surf, (*PANEL, 250), surf.get_rect(), border_radius=int(22 * s))
        pygame.draw.rect(surf, (255, 255, 255, 26), surf.get_rect(), width=1, border_radius=int(22 * s))
        pad = int(44 * s)
        surf.blit(icon("clock", int(38 * s), SOFT), (pad, int(36 * s)))
        surf.blit(self.text("menu_h", _("Statistik bermain")), (pad + int(56 * s), int(34 * s)))
        games = self.all_games
        week = days_series(7)
        two = days_series(14)
        wk_total = sum(v for _d, v in week)
        active = sum(1 for _d, v in week if v)
        best_g = max(games, key=lambda x: best_of(x["id"]), default=None)
        # --- tiga kartu ringkas
        kpis = [(_("7 hari terakhir"), human_time(wk_total) if wk_total else "—"),
                (_("Rata-rata per hari"), human_time(wk_total / 7) if wk_total else "—"),
                (_("Sesi terpanjang"), human_time(best_of(best_g["id"])) if best_g and best_of(best_g["id"]) else "—")]
        kw = (w - pad * 2 - int(24 * s) * 2) // 3
        ky = int(110 * s)
        for i, (lab, val) in enumerate(kpis):
            r = pygame.Rect(pad + i * (kw + int(24 * s)), ky, kw, int(136 * s))
            pygame.draw.rect(surf, (36, 40, 58), r, border_radius=int(14 * s))
            surf.blit(self.text("small", lab, DIM), (r.x + int(22 * s), r.y + int(14 * s)))
            surf.blit(self.text("card_big", val, WHITE), (r.x + int(22 * s), r.y + int(40 * s)))
            if i == 2 and best_g and best_of(best_g["id"]):
                surf.blit(self.ellip("small", best_g["display"], kw - int(44 * s), DIM), (r.x + int(22 * s), r.bottom - int(34 * s)))
            if i == 0:
                surf.blit(self.text("small", _("{} hari aktif").format(active), DIM), (r.x + int(22 * s), r.bottom - int(34 * s)))
        # --- grafik 14 hari (semua game)
        cy0 = ky + int(136 * s) + int(30 * s)
        surf.blit(self.text("card_h", _("14 hari terakhir"), SOFT), (pad, cy0))
        chart = pygame.Rect(pad, cy0 + int(44 * s), w - pad * 2, int(190 * s))
        mx = max((v for _d, v in two), default=0)
        n = len(two)
        gap = int(14 * s)
        bw = (chart.w - gap * (n - 1)) // n
        for i, (d, v) in enumerate(two):
            bx = chart.x + i * (bw + gap)
            hh = max(int(5 * s), int(chart.h * 0.82 * v / mx)) if mx and v else int(5 * s)
            today = i == n - 1
            col = (150, 205, 255) if today and v else ((110, 170, 255) if v else (60, 66, 86))
            pygame.draw.rect(surf, col, (bx, chart.bottom - int(30 * s) - hh, bw, hh), border_radius=max(2, int(5 * s)))
            if v and (today or v == mx):
                vt = self.text("small", human_time(v), WHITE)
                surf.blit(vt, (bx + (bw - vt.get_width()) // 2, chart.bottom - int(30 * s) - hh - int(26 * s)))
            lt = self.text("small", str(d.day), WHITE if today else DIM)
            surf.blit(lt, (bx + (bw - lt.get_width()) // 2, chart.bottom - int(22 * s)))
        if not mx:
            t = self.text("small", _("Riwayat harian mulai tercatat dari sekarang"), DIM)
            surf.blit(t, (chart.x, chart.y + int(40 * s)))
        # --- top 5 sepanjang waktu
        ty = chart.bottom + int(30 * s)
        surf.blit(self.text("card_h", _("Paling sering dimainkan"), SOFT), (pad, ty))
        top = sorted((x for x in games if x["playtime"]), key=lambda x: -x["playtime"])[:5]
        pmax = top[0]["playtime"] if top else 1
        row_h = int(40 * s)
        for i, gm in enumerate(top):
            yy = ty + int(44 * s) + i * row_h
            surf.blit(self.ellip("small", gm["display"], int(300 * s), WHITE), (pad, yy))
            bx = pad + int(320 * s)
            bwid = w - pad * 2 - int(320 * s) - int(110 * s)
            pygame.draw.rect(surf, (70, 76, 96), (bx, yy + int(7 * s), bwid, int(12 * s)), border_radius=int(6 * s))
            fw = max(int(12 * s), int(bwid * gm["playtime"] / pmax))
            pygame.draw.rect(surf, (110, 170, 255), (bx, yy + int(7 * s), fw, int(12 * s)), border_radius=int(6 * s))
            vt = self.text("small", human_time(gm["playtime"]), SOFT)
            surf.blit(vt, (w - pad - vt.get_width(), yy))
        if not top:
            surf.blit(self.text("small", _("Belum ada game yang dimainkan"), DIM), (pad, ty + int(48 * s)))
        surf.set_alpha(int(255 * e))
        self.screen.blit(surf, panel)
        self.draw_hints([("Esc / B", _("Kembali"))], right=panel.right - int(10 * s), y=panel.bottom + int(18 * s))

    def draw_toast(self):
        if not self.toast:
            return
        el = time.time() - self.toast[1]
        if el >= 3.6:
            return
        s = self.s
        ic_name = self.toast[2] if len(self.toast) > 2 else None
        col = self.toast[3] if len(self.toast) > 3 else WHITE
        t = self.text("toast", self.toast[0])
        icw = int(40 * s) if ic_name else 0
        box = pygame.Rect(0, 0, t.get_width() + int(56 * s) + icw, max(t.get_height(), icw) + int(30 * s))
        k_in = 1 - (1 - min(1.0, el / 0.3)) ** 3
        k_out = min(1.0, max(0.0, (3.6 - el) / 0.35))
        box.midtop = (self.W // 2, int(112 * s) - int((1 - k_in) * 40 * s))
        surf = pygame.Surface(box.size, pygame.SRCALPHA)
        pygame.draw.rect(surf, (*PANEL, 240), surf.get_rect(), border_radius=int(box.h // 2 if ic_name else 14 * s))
        pygame.draw.rect(surf, (255, 255, 255, 30), surf.get_rect(), width=1, border_radius=int(box.h // 2 if ic_name else 14 * s))
        x0 = int(28 * s)
        if ic_name:
            ic = icon(ic_name, int(30 * s), col)
            surf.blit(ic, ic.get_rect(midleft=(x0, box.h // 2)))
            x0 += icw
        surf.blit(t, (x0, (box.h - t.get_height()) // 2))
        surf.set_alpha(int(255 * k_in * k_out))
        self.screen.blit(surf, box)

    # ---------- overlay ----------
    def dim(self, a=170):
        d = getattr(self, "_dim_surf", None)
        if d is None or d.get_size() != (self.W, self.H):
            d = self._dim_surf = pygame.Surface((self.W, self.H)).convert()
            d.fill((0, 0, 0))
        d.set_alpha(max(0, min(255, int(a))))
        self.screen.blit(d, (0, 0))

    def ov_ease(self, ov, dur=0.24):
        """Animasi buka overlay: 0->1 dengan ease-out kubik (dihitung dari saat overlay pertama digambar)."""
        t0 = ov.setdefault("t0", time.time())
        return 1 - (1 - max(0.0, min(1.0, (time.time() - t0) / dur))) ** 3

    def draw_menu(self, ov):
        s = self.s
        e = self.ov_ease(ov)
        self.dim(150 * e)
        w = int(720 * s)
        row_h = int(76 * s)
        head_h = int(110 * s)
        items = ov["items"]
        max_h = self.H - int(220 * s)
        fit = max(1, min(len(items), (max_h - head_h - int(30 * s)) // row_h))
        start = ov.get("start", 0)
        if ov["i"] < start:
            start = ov["i"]
        elif ov["i"] >= start + fit:
            start = ov["i"] - fit + 1
        start = max(0, min(start, len(items) - fit))
        ov["start"] = start
        h = head_h + row_h * fit + int(30 * s)
        panel = pygame.Rect(self.W - w - int(60 * s), int(120 * s), w, h)
        ov["panel"] = panel
        surf = pygame.Surface(panel.size, pygame.SRCALPHA)
        pygame.draw.rect(surf, (*PANEL, 248), surf.get_rect(), border_radius=int(20 * s))
        pygame.draw.rect(surf, (255, 255, 255, 26), surf.get_rect(), width=1, border_radius=int(20 * s))
        if ov["icon"] == "avatar":
            surf.blit(self.avatar_img(int(48 * s)), (int(26 * s), int(28 * s)))
        else:
            surf.blit(icon(ov["icon"], int(36 * s), SOFT), (int(32 * s), int(36 * s)))
        surf.blit(self.ellip("menu_h", ov["title"], w - int(170 * s)), (int(84 * s), int(30 * s)))
        if len(items) > fit:
            pos = self.text("small", f"{ov['i'] + 1}/{len(items)}", DIM)
            surf.blit(pos, (w - pos.get_width() - int(30 * s), int(42 * s)))
        pygame.draw.line(surf, (255, 255, 255, 30), (int(28 * s), head_h - int(12 * s)), (w - int(28 * s), head_h - int(12 * s)))
        if ov.get("note"):
            surf.blit(self.ellip("small", ov["note"], w - int(120 * s), (255, 190, 120)), (int(84 * s), int(74 * s)))
        ov["rects"] = []
        y = head_h
        for i in range(start, start + fit):
            ic, label, value, action = items[i]
            r = pygame.Rect(int(16 * s), y, w - int(32 * s), row_h - int(6 * s))
            focused = i == ov["i"]
            if focused:
                pygame.draw.rect(surf, (255, 255, 255, 255), r, border_radius=int(12 * s))
            col = (18, 18, 24) if focused else (WHITE if action else SOFT)
            surf.blit(icon(ic, int(30 * s), col), (r.x + int(20 * s), r.centery - int(15 * s)))
            vt = None
            if value:
                vt = self.ellip("menu_v", value(), int(w * 0.36), (70, 72, 84) if focused else DIM)
                surf.blit(vt, (r.right - vt.get_width() - int(24 * s), r.centery - vt.get_height() // 2))
            max_l = r.w - int(94 * s) - (vt.get_width() + int(30 * s) if vt else 0)
            lt = self.ellip("menu", label, max_l, col)
            surf.blit(lt, (r.x + int(70 * s), r.centery - lt.get_height() // 2))
            ov["rects"].append((i, r.move(panel.x, panel.y)))
            y += row_h
        # panah scroll
        if start > 0:
            pygame.draw.polygon(surf, DIM, [(w // 2 - int(10 * s), head_h - int(2 * s)), (w // 2 + int(10 * s), head_h - int(2 * s)), (w // 2, head_h - int(12 * s))])
        if start + fit < len(items):
            by = h - int(18 * s)
            pygame.draw.polygon(surf, DIM, [(w // 2 - int(10 * s), by), (w // 2 + int(10 * s), by), (w // 2, by + int(10 * s))])
        surf.set_alpha(int(255 * e))
        self.screen.blit(surf, (panel.x, panel.y + int((1 - e) * 28 * s)))
        self.draw_hints([("Enter / A", _("Pilih")), ("Esc / B", _("Kembali"))], right=panel.right - int(10 * s), y=panel.bottom + int(18 * s))

    def draw_input(self, ov):
        s = self.s
        self.dim(200)
        w, h = int(980 * s), int(360 * s)
        panel = pygame.Rect((self.W - w) // 2, (self.H - h) // 2, w, h)
        ov["panel"] = panel
        surf = pygame.Surface(panel.size, pygame.SRCALPHA)
        pygame.draw.rect(surf, (*PANEL, 250), surf.get_rect(), border_radius=int(20 * s))
        pygame.draw.rect(surf, (255, 255, 255, 26), surf.get_rect(), width=1, border_radius=int(20 * s))
        surf.blit(icon(ov["icon"], int(36 * s), SOFT), (int(36 * s), int(38 * s)))
        surf.blit(self.text("menu_h", ov["title"]), (int(88 * s), int(32 * s)))
        is_name = ov.get("kind") == "name"
        if not is_name:
            surf.blit(self.text("small", _("Gratis: steamgriddb.com → Preferences → API → Generate API Key"), DIM), (int(88 * s), int(84 * s)))
        field = pygame.Rect(int(36 * s), int(140 * s), w - int(72 * s), int(84 * s))
        pygame.draw.rect(surf, (34, 38, 52), field, border_radius=int(14 * s))
        pygame.draw.rect(surf, WHITE, field, width=max(2, int(2 * s)), border_radius=int(14 * s))
        v = ov["value"]
        shown = v if (is_name or len(v) <= 12) else v[:6] + "•" * min(20, len(v) - 10) + v[-4:]
        caret = "|" if int(time.time() * 2) % 2 == 0 else ""
        if v:
            t = self.fit(self.text("search", shown + caret), field.w - int(48 * s))
        else:
            t = self.text("search", ov.get("placeholder") or _("Tempel API key di sini…"), DIM)
        surf.blit(t, (field.x + int(24 * s), field.centery - t.get_height() // 2))
        hint = self.text("small", ov.get("keys") or _("Ctrl+V tempel    Enter simpan    Delete hapus    Esc batal"), DIM)
        surf.blit(hint, (int(36 * s), h - int(70 * s)))
        self.screen.blit(surf, panel)

    def grid_cols(self):
        return max(3, int((self.W - int(240 * self.s)) / (int(200 * self.s) + int(28 * self.s))))

    def draw_grid(self, ov):
        s = self.s
        self.dim(252)
        games = self.grid_games()
        x0 = int(120 * s)
        y = int(60 * s)
        title = _("Cari") if ov["mode"] == "search" else _("Pustaka Game")
        self.screen.blit(icon("search" if ov["mode"] == "search" else "library", int(40 * s)), (x0, y + int(6 * s)))
        self.screen.blit(self.text("tab", title), (x0 + int(60 * s), y))
        self.screen.blit(self.text("small", _("{} game").format(len(games)), DIM), (x0 + int(60 * s), y + int(56 * s)))
        # chip urutan & filter (klik / L1 R1 / Shift+Tab Tab)
        ov["chips"] = []
        cx_ = self.W - x0
        for what, lab, val in (("filter", _("Filter"), _(self.FILTERS[ov["filt"] % len(self.FILTERS)])),
                               ("sort", _("Urut"), _(self.SORTS[ov["sort"]]))):
            t = self.text("small", f"{lab}: {val}", WHITE)
            chip = pygame.Rect(0, 0, t.get_width() + int(48 * s), int(44 * s))
            chip.topright = (cx_, y + int(8 * s))
            pygame.draw.rect(self.screen, (40, 46, 66), chip, border_radius=chip.h // 2)
            pygame.draw.rect(self.screen, (74, 82, 110), chip, width=1, border_radius=chip.h // 2)
            self.screen.blit(t, t.get_rect(center=chip.center))
            ov["chips"].append((what, chip))
            cx_ = chip.left - int(16 * s)
        top = y + int(110 * s)
        if ov["mode"] == "search":
            field = pygame.Rect(x0, top, self.W - x0 * 2, int(84 * s))
            pygame.draw.rect(self.screen, (34, 38, 52), field, border_radius=int(16 * s))
            pygame.draw.rect(self.screen, WHITE, field, width=max(2, int(2 * s)), border_radius=int(16 * s))
            q = ov["query"]
            caret = "|" if int(time.time() * 2) % 2 == 0 else " "
            t = self.text("search", (q + caret) if q else caret, WHITE)
            if not q:
                ph = self.text("search", _("Ketik nama game…"), DIM)
                self.screen.blit(ph, (field.x + int(36 * s), field.centery - ph.get_height() // 2))
            self.screen.blit(t, (field.x + int(36 * s) + (0 if q else -int(8 * s)), field.centery - t.get_height() // 2))
            top = field.bottom + int(40 * s)
        cols = self.grid_cols()
        cw = int(200 * s)
        chh = int(300 * s)
        gap = int(28 * s)
        row_h = chh + int(70 * s)
        sel_row = ov["i"] // cols
        vis_rows = max(1, (self.H - top - int(80 * s)) // row_h)
        target = max(0, sel_row - vis_rows + 1) * row_h
        ov["scroll"] = lerp(ov.get("scroll", 0.0), target, self.damp(17))
        ov["rects"] = []
        clip = pygame.Rect(0, top - int(16 * s), self.W, self.H - top)
        self.screen.set_clip(clip)
        for i, g in enumerate(games):
            r_, c_ = divmod(i, cols)
            rect = pygame.Rect(x0 + c_ * (cw + gap), top + r_ * row_h - int(ov["scroll"]), cw, chh)
            if rect.bottom < clip.top or rect.top > self.H:
                continue
            self.screen.blit(self.cover_img(g, cw, chh), rect)
            if g["hidden"]:
                self.screen.blit(icon("eye_off", int(28 * s)), (rect.right - int(40 * s), rect.y + int(10 * s)))
            if i == ov["i"]:
                self.focus_ring(rect.inflate(int(12 * s), int(12 * s)), int(14 * s), 4)
            name = self.ellip("grid", g["display"], cw, WHITE if i == ov["i"] else SOFT)
            self.screen.blit(name, (rect.x, rect.bottom + int(12 * s)))
            ov["rects"].append((i, rect))
        self.screen.set_clip(None)
        if not games:
            t = self.text("menu", _("Tidak ada game yang cocok"), DIM)
            self.screen.blit(t, (x0, top + int(20 * s)))
        self.draw_hints([("L1 / Shift+Tab", _("Urut")), ("R1 / Tab", _("Filter")),
                         ("Enter / A", _("Pilih")), ("Esc / B", _("Kembali"))])

    def draw_hints(self, hints, right=None, y=None):
        s = self.s
        x = right if right is not None else self.W - int(80 * s)
        y = y if y is not None else self.H - int(64 * s)
        for k, v in reversed(hints):
            vt = self.text("small", v, DIM)
            kt = self.text("small", k, WHITE)
            x -= vt.get_width()
            self.screen.blit(vt, (x, y))
            x -= kt.get_width() + int(10 * s)
            self.screen.blit(kt, (x, y))
            x -= int(36 * s)

    @staticmethod
    def wrap(text, f, width):
        lines, cur = [], ""
        for w in str(text).split():
            test = (cur + " " + w).strip()
            if f.size(test)[0] <= width or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines

    def draw(self):
        self.hit = []
        g = self.sel if self.index < len(self.games) else None
        self.draw_background(g)
        self.draw_topbar()
        if not self.games:
            if self.all_games:
                t = self.text("menu", _("Belum ada game di koleksi ini"), SOFT)
                tip = {"Favorit": "Tandai favorit lewat tombol ··· pada game",
                       "Dimainkan": "Game yang dimainkan 3 minggu terakhir muncul di sini",
                       "Tamat": "Tandai status Tamat lewat tombol ··· pada game"}.get(self.TABS[self.tab], "")
                t2 = self.text("small", _(tip), DIM)
                self.screen.blit(icon({"Favorit": "star", "Tamat": "flag"}.get(self.TABS[self.tab], "padps"), int(56 * self.s), SOFT),
                                 icon("star", int(56 * self.s)).get_rect(center=(self.W // 2, self.H // 2 - int(70 * self.s))))
                self.screen.blit(t, t.get_rect(center=(self.W // 2, self.H // 2)))
                self.screen.blit(t2, t2.get_rect(center=(self.W // 2, self.H // 2 + int(50 * self.s))))
            else:
                t = self.text("menu", _("Belum ada game. Atur folder game di Pengaturan → Edit config.json, lalu F5."), SOFT)
                self.screen.blit(t, t.get_rect(center=(self.W // 2, self.H // 2)))
        else:
            self.draw_row()
            if self.index < len(self.games):
                self.draw_hero()
                self.draw_cards()
        if self.overlay:
            {"menu": self.draw_menu, "grid": self.draw_grid, "input": self.draw_input, "panel": self.draw_panel,
             "stats": self.draw_stats, "avatars": self.draw_avatars}[self.overlay["type"]](self.overlay)
        if time.time() - self.t0 < 7 and not self.overlay:
            a = int(255 * min(1, (7 - (time.time() - self.t0)) / 1.5))
            t = self.text("small", _("← → pilih    ↑ ↓ pindah area    Enter mainkan    Ctrl+F cari    Esc menu"), DIM)
            t.set_alpha(a)
            self.screen.blit(t, t.get_rect(topright=(self.W - int(80 * self.s), self.row_y + int(self.tile * self.TILE_AR) + int(20 * self.s))))
        self.draw_toast()

    def run(self):
        self.running = True
        while self.running:
            for e in pygame.event.get():
                if not self.handle(e):
                    self.running = False
            try:
                while True:
                    self.refresh_game(self.fetcher.done.get_nowait())
            except queue.Empty:
                pass
            try:
                while True:
                    gid = self.tracker.stopped.get_nowait()
                    gs = next((x for x in self.all_games if x["id"] == gid), None)
                    if gs and gs.get("appid"):
                        try:
                            self.check_trophies(gs)         # pemeriksaan terakhir setelah game ditutup
                        except Exception as e:
                            print("trofi:", e)
                    self.apply_tab(keep=self.sel["id"] if self.sel else None)
                    if self.cfg.get("console_mode") and not self.focused:
                        self.summon()
            except queue.Empty:
                pass
            self.dt = max(0.001, min(0.05, self.clock.get_time() / 1000.0)) if self.clock.get_time() else self.dt
            self.poll_pads()
            self.pump_holds()
            self.warm_assets()
            self.poll_trophies()
            self.apply_auto_scan()
            self.pump_toasts()
            if pygame.display.get_active() or self.focused:
                self.draw()
                pygame.display.flip()
                self.clock.tick(self.fps_cap)
            else:
                self.clock.tick(15)   # sedang main game: launcher hemat CPU, tetap dengar tombol panggil
        pygame.quit()


def cli_fetch():
    """python ps_launcher.py --fetch-art : unduh artwork tanpa membuka UI."""
    cfg = load_config()
    games, _ = scan_all(cfg)
    f = ArtFetcher(cfg)
    f.submit(games, force="--force" in sys.argv)
    while f.busy:
        time.sleep(0.5)
    for g in scan_all(cfg)[0]:
        print(f"[{g['source']:6}] {g['display']:<40} appid={g.get('appid')}  cover={'v' if g['cover'] else '-'} "
              f"hero={'v' if g['hero'] else '-'} logo={'v' if g['logo'] else '-'}  {g.get('genre') or ''} / {g.get('developer') or ''}")


if __name__ == "__main__":
    if "--scan" in sys.argv:
        for g in scan_all(load_config())[0]:
            print(f"[{g['source']:6}] {g['display']}  ->  {g['launch']}")
        sys.exit(0)
    if "--fetch-art" in sys.argv:
        cli_fetch()
        sys.exit(0)
    try:
        Launcher(load_config()).run()
    except Exception:
        import traceback
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            traceback.print_exc(file=fh)
        raise
