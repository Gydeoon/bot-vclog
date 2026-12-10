# Discord Voice Logger

Bot Python sederhana untuk mencatat **siapa masuk voice channel, jam masuk, jam keluar, dan durasi**. Log dikirim sebagai embed ke satu text channel Discord dan riwayat sesi disimpan di SQLite.

## Perilaku

- Join voice: buat sesi dan kirim log masuk.
- Leave voice: tutup sesi dan kirim jam masuk, keluar, serta durasi.
- Pindah channel: tutup sesi lama, lalu buat sesi baru pada waktu yang sama.
- Mute, deafen, streaming, dan perubahan status dalam channel yang sama diabaikan.
- Akun bot diabaikan; voice channel biasa dan Stage Channel didukung.
- Hanya server tempat text channel log berada yang dipantau.
- Log memakai **WIB (UTC+7)**. Timestamp database berupa Unix seconds UTC.
- Tidak merekam audio, tidak masuk voice, dan tidak membaca isi pesan.

Contoh isi log keluar:

```text
Keluar voice
Gydeoon (ID: ...)
Channel: General (ID: ...)

Masuk: 10-12-2026 20:15:03 WIB
Keluar: 10-12-2026 21:02:18 WIB
Durasi: 0 jam 47 menit 15 detik
```

## 1. Buat bot di Discord

1. Buka https://discord.com/developers/applications.
2. Klik **New Application**, beri nama, lalu buka bagian **Bot**.
3. Buat/reset **bot token** dan simpan sementara secara pribadi. Token ini berbeda dari Application ID, public key, dan client secret.
4. Di **OAuth2 → URL Generator**, pilih scope **bot**.
5. Pilih permissions **View Channels**, **Send Messages**, dan **Embed Links**. Bot tidak memerlukan Administrator, Connect, Speak, atau Message Content Intent.
6. Buka URL undangan dan pilih server kamu. Akun yang mengundang perlu izin mengelola server.

Intents yang dipakai kode hanya `guilds` dan `voice_states`; keduanya bukan privileged intents. **Server Members Intent, Presence Intent, dan Message Content Intent tidak perlu dinyalakan.**

## 2. Buat text channel log

1. Buat text channel biasa, misalnya `voice-log` (bukan thread/forum).
2. Pastikan role bot punya **View Channel**, **Send Messages**, dan **Embed Links** di channel tersebut. Periksa juga permission overrides pada kategori/channel.
3. Pastikan bot bisa melihat voice channel yang ingin dipantau.
4. Aktifkan **User Settings → Advanced → Developer Mode** di Discord.
5. Klik kanan text channel `voice-log` → **Copy Channel ID**.

Sebaiknya batasi siapa yang boleh membaca channel log karena isinya memuat aktivitas anggota server. Bot menonaktifkan mentions agar nama user/channel tidak memicu ping.

## 3. Instalasi Windows

Memerlukan **Python 3.11+** dan internet. Proyek ini diuji dengan Python 3.12.6.

Di PowerShell:

```powershell
cd C:\coding\log-discord
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Untuk folder kerja yang sudah disiapkan agent, virtual environment dan dependensi sudah tersedia. Kamu cukup membuat `.env` dari contoh, kemudian mengisinya. Jangan jalankan `Copy-Item` kembali setelah file asli sudah diisi karena dapat menimpa konfigurasi.

Isi `.env`:

```dotenv
DISCORD_TOKEN=TOKEN_BOT_KAMU
LOG_CHANNEL_ID=ID_TEXT_CHANNEL_LOG
```

Ganti nilainya, simpan, lalu tutup editor. **Jangan kirim token ke chat, screenshot, atau GitHub.** Jika bocor, reset token di Developer Portal lalu perbarui `.env`.

Environment variables dari sistem/hosting diprioritaskan dibanding `.env`. File `.env` dibaca dari folder proyek, sehingga bot dapat dijalankan dari direktori lain.

Dependensi langsung hanya `discord.py` dan `python-dotenv`; SQLite, waktu, logging, serta tes menggunakan library bawaan Python. Tidak perlu FFmpeg atau voice/audio dependencies.

## 4. Jalankan

```powershell
.\.venv\Scripts\python.exe bot.py
```

Saat berhasil, console menampilkan `Memantau server ...` dan bot mengirim pesan status ke channel log. Coba masuk, pindah, lalu keluar voice channel menggunakan akun manusia.

Untuk menghentikan bot, tekan **Ctrl+C**. Jalankan **satu proses bot saja** dengan database ini. Jangan membuka dua terminal yang menjalankan bot yang sama: kedua proses dapat mencatat event yang sama dan mengganggu sesi satu sama lain.

Bot harus tetap online untuk mencatat aktivitas. PC tidur, console ditutup, atau internet putus akan menghentikan pemantauan. Untuk berjalan 24 jam, jalankan proses ini pada mesin/hosting yang tetap aktif dengan disk persisten. Tidak ada web server atau port masuk yang harus dibuka.

## Restart, koneksi terputus, dan waktu yang tidak diketahui

Discord tidak menyediakan riwayat lengkap join/leave yang terlewat ketika bot offline.

- Jika bot mulai dan seseorang sudah berada di voice, sesi dibuat dengan **jam masuk tidak diketahui** dan waktu pertama terpantau disimpan.
- Sesi yang aktif saat shutdown, disconnect, server unavailable, atau restart ditandai **terputus**. `left_at` tetap kosong; waktu bot berhenti tidak diklaim sebagai waktu keluar user.
- Setelah reconnect, bot mengambil keadaan voice terbaru dan mulai sesi pengamatan baru. Bahkan jika Discord berhasil resume, durasi melintasi disconnect tidak diklaim sebagai durasi penuh.
- Saat user keluar dari sesi yang jam masuknya tidak diketahui, jam keluar tetap dicatat dan durasi ditampilkan **Tidak diketahui**.
- Ringkasan startup menunjukkan jumlah sesi terputus dan user yang sudah ada di voice; detailnya ada di SQLite.

Jam masuk/keluar adalah waktu komputer menerima event, dengan resolusi satu detik. Sinkronkan jam OS. Jika jam bergerak mundur, durasi ditandai tidak valid.

## Penyimpanan

Database dibuat otomatis di:

```text
data/voice.sqlite3
```

Setiap perpindahan sesi disimpan dalam transaksi sebelum pengiriman pesan Discord. Jika pesan gagal dikirim, bot menulis error ke console dan data tetap ada di SQLite. **Pesan gagal tidak dikirim ulang otomatis**; tidak ada antrean pengiriman persisten. Pesan dari event berbeda dapat menyusul ketika jaringan lambat; waktu di database adalah acuan.

Kolom tabel `sessions`:

| Kolom | Isi |
| --- | --- |
| `id` | Nomor sesi |
| `guild_id`, `user_id`, `channel_id` | ID server, user, dan voice channel |
| `user_name`, `channel_name` | Nama saat sesi dicatat |
| `observed_at` | Waktu pertama bot mengamati sesi |
| `joined_at` | Waktu join, kosong jika tidak diketahui |
| `left_at` | Waktu leave yang teramati, kosong untuk sesi terputus/aktif |
| `closed_at` | Waktu pencatatan sesi ditutup; bukan selalu waktu leave |
| `end_reason` | `leave`, `move`, `interrupted`, `connection_lost`, `restart_or_reconnect`, `guild_unavailable`, atau `shutdown` |

Contoh query dengan SQLite viewer:

```sql
SELECT user_name, channel_name,
       datetime(joined_at, 'unixepoch', '+7 hours') AS masuk_wib,
       datetime(left_at, 'unixepoch', '+7 hours') AS keluar_wib,
       CASE WHEN left_at >= joined_at THEN left_at - joined_at END AS durasi_detik,
       end_reason
FROM sessions
ORDER BY id DESC;
```

Backup dengan menghentikan bot lalu menyalin `data/voice.sqlite3`. Tidak ada penghapusan riwayat otomatis; ukuran database akan bertambah sesuai aktivitas. Simpan folder data di disk persisten. Jika SQLite gagal menulis (misalnya disk penuh), bot dihentikan agar tidak terus berjalan tanpa mencatat.

## Tes

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
```

Tes memakai database sementara dan Discord mocks, bukan token atau server sungguhan. Mencakup join/move/leave, user/server terpisah, event duplikat, sesi tidak diketahui, restart, rollback transaksi, disconnect/resume, validasi config, WIB, permissions, kegagalan kirim log, serta kegagalan SQLite.

## Troubleshooting

| Masalah | Langkah |
| --- | --- |
| `python` tidak ditemukan | Instal Python 3.11+ dengan opsi Add to PATH; buka terminal baru. `py -3.12` juga bisa dipakai untuk membuat venv. |
| `No module named discord` / `dotenv` | Gunakan Python dari `.venv` dan instal `requirements.txt`. Jangan beri nama file lokal `discord.py`. |
| DISCORD_TOKEN belum diisi / token tidak valid | Isi bot token di `.env`, bukan client secret. Periksa environment variables lama yang menimpa `.env`. |
| Channel tidak dapat diakses | Gunakan ID text channel log, undang bot ke server tersebut, dan periksa View Channel. |
| Error permissions | Berikan Send Messages dan Embed Links di text channel log; category overrides bisa memblokirnya. |
| Tidak ada log saat mute/deafen | Memang diabaikan. Uji dengan join, move, dan leave menggunakan akun manusia. |
| Log user di server lain tidak muncul | Bot hanya mencatat server tempat `LOG_CHANNEL_ID` berada. |
| Durasi tidak diketahui setelah restart | Ini disengaja; bot tidak dapat memastikan waktu selama offline. |
| Log Discord hilang tetapi SQLite ada | Periksa error HTTP/permissions di console. Pesan yang gagal tidak diulang otomatis. |
| `database is locked` | Hentikan proses bot kedua atau editor yang menahan transaksi database. |

## Struktur proyek

```text
bot.py              Discord events, konfigurasi, dan tampilan log
storage.py          Transaksi sesi SQLite
requirements.txt    Dependensi Python
.env.example        Contoh konfigurasi tanpa secret
AGENTS.md           Panduan singkat untuk agent coding
tests/              Tes unittest tanpa koneksi Discord
```

`.gitignore` mengecualikan `.env`, `.venv/`, cache Python, dan `data/`. Jika dipublikasikan ke GitHub, tetap tinjau file yang akan di-commit dan jangan tambahkan file pribadi dengan `git add -f`.
