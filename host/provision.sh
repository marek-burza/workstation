#!/bin/sh
set -e
export DEBIAN_FRONTEND=noninteractive

apt-get -yq update
apt-get -yq -o Dpkg::Options::=--force-confold install curl unzip

for script in "$(dirname "$0")"/[0-9]*.sh; do
	"$script"
done
