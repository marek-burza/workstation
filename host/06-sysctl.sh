#!/bin/sh
set -e
echo "--"
echo "-- Sysctl"
echo "--"

cat >/etc/sysctl.d/60-hardening.conf <<EOF
kernel.kptr_restrict=2
kernel.dmesg_restrict=1
kernel.yama.ptrace_scope=1
EOF
sysctl -p /etc/sysctl.d/60-hardening.conf
