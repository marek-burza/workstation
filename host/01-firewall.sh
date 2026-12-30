#!/bin/sh
set -e
echo "--"
echo "-- Firewall"
echo "--"

apt-get -yq update
apt-get -yq -o Dpkg::Options::=--force-confold install ufw

ufw default deny incoming
ufw logging low
ufw --force enable
