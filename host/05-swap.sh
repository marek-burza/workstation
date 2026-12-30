#!/bin/sh
set -e
echo "--"
echo "-- Swap"
echo "--"

swapoff -a
sed -i '/swap/d' /etc/fstab
