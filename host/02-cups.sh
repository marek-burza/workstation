#!/bin/sh
set -e
echo "--"
echo "-- CUPS"
echo "--"

apt-get -yq update
apt-get -yq purge --autoremove \
	cups \
	cups-browsed \
	cups-bsd \
	cups-client \
	cups-common \
	cups-daemon \
	cups-filters \
	cups-filters-core-drivers \
	cups-pk-helper \
	hplip \
	'printer-driver-*'

if snap list cups >/dev/null 2>&1; then
	snap remove cups
fi
