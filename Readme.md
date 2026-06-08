## Spotify Playlist Downloader using yt-dlp

**Step 1:** Export your playlist CSV from https://exportify.net
(Login with Spotify → click Export next to your playlist)

**Step 2:** Run this script:

```bash
python3 playlist_downloader.py --file your_playlist.csv
```

**Requirements:**

```bash
pip install yt-dlp
```

ffmpeg must be installed on your system:

**Arch/Manjaro:**

```bash
sudo pacman -S ffmpeg
```

**Ubuntu/Debian:**

```bash
sudo apt install ffmpeg
```
