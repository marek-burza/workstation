#!/bin/sh
set -e
echo "--"
echo "-- NVIDIA"
echo "--"

apt-get -yq update
apt-get -yq -o Dpkg::Options::=--force-confold install \
	build-essential \
	ca-certificates \
	gnupg2 \
	"linux-headers-$(uname -r)"

driver_version=$(apt list 'nvidia-driver-*' 2>/dev/null | grep -oP '^nvidia-driver-\K\d+(?=-open/)' | sort -n | tail -1)
apt-get -yq -o Dpkg::Options::=--force-confold install "nvidia-driver-$driver_version-open"

curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey |
	gpg --batch --yes --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
echo "deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://nvidia.github.io/libnvidia-container/stable/deb/\$(ARCH) /" \
	>/etc/apt/sources.list.d/nvidia_github_io_libnvidia_container_stable_deb_ARCH.list

apt-get -yq update
apt-get -yq -o Dpkg::Options::=--force-confold dist-upgrade
apt-get -yq -o Dpkg::Options::=--force-confold install \
	libnvidia-container-tools \
	libnvidia-container1 \
	nvidia-container-toolkit \
	nvidia-container-toolkit-base

if nvidia-smi; then
	nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml
else
	echo "-- Reboot and re-run to configure the NVIDIA Container Toolkit with Podman"
fi
