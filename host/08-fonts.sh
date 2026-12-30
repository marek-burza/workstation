#!/bin/sh
set -e
echo "--"
echo "-- Fonts"
echo "--"

latest_release_url() {
	curl -fsSL "https://api.github.com/repos/$1/releases/latest" | grep -oP "\"browser_download_url\": *\"\K[^\"]+/$2-[\d.]+\.zip(?=\")"
}

archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
mkdir -p /usr/local/share/fonts/jetbrains_mono /usr/local/share/fonts/dejavu

url=$(latest_release_url JetBrains/JetBrainsMono JetBrainsMono)
curl -fsSL -o "$archive" "$url"
unzip -joq "$archive" 'fonts/ttf/*' -d /usr/local/share/fonts/jetbrains_mono

url=$(latest_release_url dejavu-fonts/dejavu-fonts dejavu-fonts-ttf)
curl -fsSL -o "$archive" "$url"
unzip -joq "$archive" '*/DejaVuSans-Oblique.ttf' '*/DejaVuSans-BoldOblique.ttf' -d /usr/local/share/fonts/dejavu

fc-cache -f
