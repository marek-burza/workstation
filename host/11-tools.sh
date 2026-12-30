#!/bin/sh
set -e
echo "--"
echo "-- Tools"
echo "--"

curl -fsSL -o /etc/apt/keyrings/myna.asc "https://keyserver.ubuntu.com/pks/lookup?op=get&search=0x1B9E83E3BF3988D7A7C5208BC7F2E85DBE69CF3D"
echo "deb [signed-by=/etc/apt/keyrings/myna.asc] https://ppa.launchpadcontent.net/canonical-desktop-team/myna/ubuntu $(lsb_release -cs) main" \
	>/etc/apt/sources.list.d/myna.list

apt-get -yq update
apt-get -yq -o Dpkg::Options::=--force-confold install fzf myna-config

install -m 0755 "$(dirname "$0")/transcriptor.py" /usr/local/bin/
