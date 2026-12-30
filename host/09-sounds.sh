#!/bin/sh
set -e
echo "--"
echo "-- Sound"
echo "--"

sound=/usr/share/sounds/freedesktop/stereo/screen-capture.oga
if [ -f "$sound" ]; then
	mv -f "$sound" "$sound.disabled"
fi
