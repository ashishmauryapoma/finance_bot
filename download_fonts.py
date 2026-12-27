"""
Run once to download Poppins font files into the fonts/ directory.

Usage:
    python download_fonts.py

Poppins is under the Open Font License (OFL) — free to use and redistribute.
Commit the downloaded .ttf files to the repo so Render has them at deploy time.
"""

import os
import urllib.request

FONTS = {
    "Poppins-Regular.ttf": "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-Regular.ttf",
    "Poppins-Medium.ttf":  "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-Medium.ttf",
    "Poppins-Bold.ttf":    "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-Bold.ttf",
}

out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
os.makedirs(out_dir, exist_ok=True)

for name, url in FONTS.items():
    dest = os.path.join(out_dir, name)
    if os.path.exists(dest):
        print(f"  already exists: {name}")
        continue
    print(f"  downloading {name} ...", end=" ", flush=True)
    urllib.request.urlretrieve(url, dest)
    size = os.path.getsize(dest)
    print(f"{size // 1024} KB")

print("Done. Commit the fonts/ directory to your repo.")
