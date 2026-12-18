# Sandbox

I like software that is: sovereign, minimalist, secure, air-gapped, and handsfree.

## Host Provisioning

### Introduction

This is a set of Ansible scripts to automate, e.g.:

- Installation of Podman
- Restrictive `ufw` firewall configuration. Based on [DigitalOcean's UFW instructions](https://www.digitalocean.com/community/tutorials/how-to-setup-a-firewall-with-ufw-on-an-ubuntu-and-debian-cloud-server).
- Installation of NVIDIA GPU support. Based on instructions for installing the [drivers](https://docs.nvidia.com/datacenter/tesla/driver-installation-guide/index.html) and [container toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html#installing-with-apt).
- Removal of insecure CUPS
- Disabling swap
- Kernel hardening (`sysctl`)

### Prerequisites

```shell
sudo apt-get -yq update
sudo apt-get -yq install ansible-core
install -m 0700 -d $HOME/.ansible/tmp
```

### Installation

```shell
sudo ansible-playbook -i "localhost," --connection=local playbook.yaml
```

## Learning

- [Tutorials on demand - `devenjarvis/lathe`](https://github.com/devenjarvis/lathe)
- [Socratic tutor - `janestreet/agent_skills` (`socratic-tutor`)](https://github.com/janestreet/agent_skills/blob/master/socratic-tutor/SKILL.md)

## Security

- [`cloudflare/security-audit-skill`](https://github.com/cloudflare/security-audit-skill)
- [`malware-scanning`](.claude/skills/malware-scanning/) - Caution: Put it at user level so it runs from the home directory, never from inside the repository it's checking - that way the repository's `.claude/`, `.mcp.json` and `CLAUDE.md` never get loaded.
- TODO: KeePassXC in air-gapped and encrypted VM
