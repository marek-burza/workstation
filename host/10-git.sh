#!/bin/sh
set -e
echo "--"
echo "-- Git"
echo "--"

apt-get -yq update
apt-get -yq -o Dpkg::Options::=--force-confold install git git-lfs
