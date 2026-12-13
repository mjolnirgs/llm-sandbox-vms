# 3. Proxmox VE sandbox (VM 204)

A Proxmox VE 9 install inside a VM, done unattended from the official ISO with an answer file. It gets the same `sandbox` user and key as the Linux sandboxes, and nested virtualisation, so the model can test `qm`, `pct` and `pvesh` commands, including ones that create guests inside it.

VM 204 (`sbx-pve`, 10.99.0.204): 4 vCPUs, 8 GB RAM, 64 GB disk, ext4. ZFS inside a VM that already sits on ZFS doubles the overhead for nothing.

Values to substitute:

- `<storage>`: storage for the VM disk
- `<iso-storage>`: a storage that holds ISO images
- `<owui_ctid>`: the OpenWebUI container's ID

## Step 1: Check nested virtualisation and install the assistant (Proxmox host)

```bash
cat /sys/module/kvm_intel/parameters/nested
apt install -y proxmox-auto-install-assistant xorriso
proxmox-auto-install-assistant --version
```

`nested` must print `Y` (on AMD hosts, check `/sys/module/kvm_amd/parameters/nested` for `1`). Current Proxmox kernels enable it by default. If it's off, set it and reboot the host:

```bash
echo 'options kvm-intel nested=Y' > /etc/modprobe.d/kvm-intel-nested.conf
```

## Step 2: Download the Proxmox VE ISO (Proxmox host)

Find the newest 9.x ISO:

```bash
curl -s https://enterprise.proxmox.com/iso/ | grep -o 'proxmox-ve_9[^"]*\.iso' | sort -uV | tail -1
```

Replace `<iso>` below with that name (for example `proxmox-ve_9.3-1.iso`):

```bash
ISODIR=$(dirname "$(pvesm path <iso-storage>:iso/x.iso)")
cd "$ISODIR"
wget https://enterprise.proxmox.com/iso/<iso>
wget -O pve-SHA256SUMS https://enterprise.proxmox.com/iso/SHA256SUMS
grep ' <iso>$' pve-SHA256SUMS | sha256sum -c -
```

## Step 3: Write the answer file (Proxmox host)

This generates a random root password and prints it once, so save it in your password manager. The answer file gets only the hash, plus the OpenWebUI sandbox key for root.

```bash
mkdir -p /root/sbx-pve
cd /root/sbx-pve
PW=$(openssl rand -base64 18)
echo "sbx-pve root password (save it): $PW"
HASH=$(openssl passwd -6 "$PW")
KEY=$(cat /root/sandbox_ed25519.pub)
cat > /root/sbx-pve/answer.toml <<EOF
[global]
keyboard = "en-us"
country = "ca"
fqdn = "sbx-pve.sandbox.internal"
mailto = "root@localhost"
timezone = "UTC"
root-password-hashed = "$HASH"
root-ssh-keys = ["$KEY"]
reboot-on-error = false

[network]
source = "from-answer"
cidr = "10.99.0.204/24"
dns = "1.1.1.1"
gateway = "10.99.0.1"
filter.ID_NET_NAME_MAC = "*"

[disk-setup]
filesystem = "ext4"
disk-list = ["sda"]
EOF
unset PW HASH
proxmox-auto-install-assistant validate-answer /root/sbx-pve/answer.toml
```

## Step 4: Build the unattended ISO (Proxmox host)

```bash
ISODIR=$(dirname "$(pvesm path <iso-storage>:iso/x.iso)")
proxmox-auto-install-assistant prepare-iso "$ISODIR/<iso>" \
  --fetch-from iso --answer-file /root/sbx-pve/answer.toml \
  --output "$ISODIR/proxmox-ve-sbx-pve-auto.iso"
ls -la "$ISODIR/proxmox-ve-sbx-pve-auto.iso"
```

## Step 5: Create and install VM 204 (Proxmox host)

```bash
qm create 204 --name sbx-pve --ostype l26 --cpu host --cores 4 --memory 8192 --balloon 0 \
  --scsihw virtio-scsi-single --scsi0 <storage>:64,iothread=1,discard=on \
  --net0 virtio,bridge=sbxnet,firewall=1 \
  --cdrom <iso-storage>:iso/proxmox-ve-sbx-pve-auto.iso \
  --boot 'order=scsi0;ide2' --onboot 1 \
  --description "LLM sandbox: Proxmox VE 9 (nested). Reset with: qm rollback 204 clean"
cat /etc/pve/firewall/204.fw
qm start 204
```

Watch it in **VM 204 → Console**. The boot menu picks the automated installation by itself, and the install takes 5–10 minutes before the VM reboots into Proxmox. With `reboot-on-error = false`, any installer error stays on screen.

## Step 6: Switch to the no-subscription repository and update (OpenWebUI container)

On the Proxmox host:

```bash
pct enter <owui_ctid>
```

Inside the OpenWebUI container:

```bash
ssh -i /root/.ssh/sandbox_ed25519 -o StrictHostKeyChecking=accept-new root@10.99.0.204 'pveversion; hostname -f; grep -c vmx /proc/cpuinfo'
```

You should see the version, `sbx-pve.sandbox.internal`, and a number above 0 (nested virtualisation is available).

```bash
ssh -i /root/.ssh/sandbox_ed25519 root@10.99.0.204 'bash -s' <<'EOF'
set -e
for f in /etc/apt/sources.list.d/pve-enterprise.sources /etc/apt/sources.list.d/ceph.sources; do
    [ -f "$f" ] && ! grep -q '^Enabled:' "$f" && echo 'Enabled: no' >> "$f"
done
cat > /etc/apt/sources.list.d/proxmox.sources <<'SRC'
Types: deb
URIs: http://download.proxmox.com/debian/pve
Suites: trixie
Components: pve-no-subscription
Signed-By: /usr/share/keyrings/proxmox-archive-keyring.gpg
SRC
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold dist-upgrade
DEBIAN_FRONTEND=noninteractive apt-get -y install sudo man-db
EOF
```

There should be no `401 Unauthorized` errors.

## Step 7: Create the sandbox user (OpenWebUI container)

```bash
ssh -i /root/.ssh/sandbox_ed25519 root@10.99.0.204 'bash -s' <<'EOF'
set -e
id sandbox >/dev/null 2>&1 || useradd -m -s /bin/bash sandbox
install -d -m 700 -o sandbox -g sandbox /home/sandbox/.ssh
install -m 600 -o sandbox -g sandbox /root/.ssh/authorized_keys /home/sandbox/.ssh/authorized_keys
echo 'sandbox ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-sandbox
chmod 440 /etc/sudoers.d/90-sandbox
visudo -cf /etc/sudoers.d/90-sandbox
EOF
ssh -i /root/.ssh/sandbox_ed25519 -o StrictHostKeyChecking=accept-new sandbox@10.99.0.204 'sudo -n true && echo SUDO-OK; sudo pveversion; man -w qm pct pvesh'
```

## Step 8: Check the isolation (OpenWebUI container)

```bash
ssh -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.204 'bash -s' <<'EOF'
curl -sS -m 10 -o /dev/null -w 'internet: %{http_code}\n' https://download.proxmox.com/
curl -sk -m 5 -o /dev/null https://10.99.0.1:8006/ && echo "FAIL: host API reachable" || echo "OK: host API blocked"
timeout 3 bash -c '</dev/tcp/10.99.0.203/22' && echo "FAIL: other sandbox reachable" || echo "OK: sandboxes isolated"
timeout 3 bash -c '</dev/tcp/10.99.0.10/22' && echo "FAIL: OpenWebUI reachable" || echo "OK: OpenWebUI blocked"
curl -sk -m 5 -o /dev/null -w 'own API: %{http_code}\n' https://localhost:8006/
EOF
exit
```

You should get `internet: 200`, three `OK` lines, and `own API: 200`, which means VM 204's own web UI and API work inside it.

## Step 9: Remove the ISO and snapshot (Proxmox host)

```bash
qm shutdown 204 --timeout 180
qm set 204 --ide2 none
qm set 204 --boot order=scsi0
qm snapshot 204 clean --description "Proxmox VE 9 auto-install, no-subscription repo, updated, sandbox user"
qm start 204
```

## Notes

- **Guests created inside VM 204 have no network by default.** The host firewall's MAC filter only passes VM 204's own MAC address. That's fine for testing `qm` and `pct` commands; nested guests that need internet access need a NAT bridge set up inside VM 204.
- **`pveam download` works**, because VM 204 itself has internet access, so the model can pull container templates.

Next: [4. API token and OpenWebUI tool](04-openwebui-tool.md)
