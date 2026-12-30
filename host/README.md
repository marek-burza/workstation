# Host Provisioning

## Introduction

This is a set of shell scripts to automate, e.g.:

- Installation of Podman
- Restrictive `ufw` firewall configuration. Based on [DigitalOcean's UFW instructions](https://www.digitalocean.com/community/tutorials/how-to-setup-a-firewall-with-ufw-on-an-ubuntu-and-debian-cloud-server).
- Installation of NVIDIA GPU support. Based on instructions for installing [CUDA](https://docs.nvidia.com/cuda/cuda-installation-guide-linux/index.html) and [container toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html#installing-with-apt). See also: [how to install CUDA on Ubuntu](https://linuxcapable.com/how-to-install-cuda-on-ubuntu-linux/).
- Removal of insecure CUPS
- Disabling swap
- Kernel hardening (`sysctl`)

## Installation

```shell
sudo ./host/provision.sh
```
