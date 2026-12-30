#!/bin/sh
set -e
echo "--"
echo "-- Podman"
echo "--"

apt-get -yq update
apt-get -yq -o Dpkg::Options::=--force-confold install podman podman-docker

for line in 'unqualified-search-registries = ["docker.io"]' 'short-name-mode = "enforcing"'; do
	grep -qxF "$line" /etc/containers/registries.conf || echo "$line" >>/etc/containers/registries.conf
done

{
	crontab -l 2>/dev/null | sed '/podman.*prune/d'
	echo '0 0 * * * podman system prune -a -f --filter "until=48h" --volumes'
} | crontab -
