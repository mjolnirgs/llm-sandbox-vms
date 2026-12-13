# 2. Linux sandboxes (VMs 200–203)

Four VMs from the distributions' official cloud images, configured by Proxmox's built-in cloud-init: a `sandbox` user with key-only SSH and passwordless sudo, a static address on the sandbox network, and public DNS resolvers (your internal DNS is on the blocked side of the firewall).

| VMID | Name | OS | IP |
| --- | --- | --- | --- |
| 200 | sbx-rocky8 | Rocky Linux 8 | 10.99.0.200 |
| 201 | sbx-rocky10 | Rocky Linux 10 | 10.99.0.201 |
| 202 | sbx-ubuntu2404 | Ubuntu 24.04 | 10.99.0.202 |
| 203 | sbx-debian13 | Debian 13 | 10.99.0.203 |

Each VM gets 2 vCPUs, 4 GB RAM and a 32 GB disk. Values to substitute:

- `<storage>`: the Proxmox storage for VM disks (for example `local-zfs`)
- `<owui_ctid>`: the OpenWebUI container's ID

Optional: if you run GPU inference containers pinned to specific cores, add `--affinity <cpu-list>` to each `qm create` to keep the sandboxes on the remaining cores.

## Step 1: Download and verify the cloud images (Proxmox host)

```bash
mkdir -p /root/cloud-images
cd /root/cloud-images
wget https://dl.rockylinux.org/pub/rocky/8/images/x86_64/Rocky-8-GenericCloud-Base.latest.x86_64.qcow2
wget https://dl.rockylinux.org/pub/rocky/8/images/x86_64/Rocky-8-GenericCloud-Base.latest.x86_64.qcow2.CHECKSUM
wget https://dl.rockylinux.org/pub/rocky/10/images/x86_64/Rocky-10-GenericCloud-Base.latest.x86_64.qcow2
wget https://dl.rockylinux.org/pub/rocky/10/images/x86_64/Rocky-10-GenericCloud-Base.latest.x86_64.qcow2.CHECKSUM
wget https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img
wget https://cloud-images.ubuntu.com/noble/current/SHA256SUMS -O ubuntu-noble-SHA256SUMS
wget https://cloud.debian.org/images/cloud/trixie/latest/debian-13-genericcloud-amd64.qcow2
wget https://cloud.debian.org/images/cloud/trixie/latest/SHA512SUMS -O debian-trixie-SHA512SUMS
sha256sum -c Rocky-8-GenericCloud-Base.latest.x86_64.qcow2.CHECKSUM 2>&1 | grep -v 'no properly formatted'
sha256sum -c Rocky-10-GenericCloud-Base.latest.x86_64.qcow2.CHECKSUM 2>&1 | grep -v 'no properly formatted'
grep -E '[ *]noble-server-cloudimg-amd64\.img$' ubuntu-noble-SHA256SUMS | sha256sum -c -
grep ' debian-13-genericcloud-amd64.qcow2$' debian-trixie-SHA512SUMS | sha512sum -c -
```

All four checks should end in `OK`.

Rocky 10 needs an x86-64-v3 CPU (Haswell or newer). The VMs use `--cpu host`, so they see what the host has.

## Step 2: Create VM 200, Rocky Linux 8 (Proxmox host)

```bash
qm create 200 --name sbx-rocky8 --ostype l26 --cpu host --cores 2 --memory 4096 --balloon 0 \
  --scsihw virtio-scsi-single --net0 virtio,bridge=sbxnet,firewall=1 \
  --serial0 socket --vga serial0 --onboot 1 \
  --description "LLM sandbox: Rocky Linux 8. Reset with: qm rollback 200 clean"
qm set 200 --scsi0 <storage>:0,import-from=/root/cloud-images/Rocky-8-GenericCloud-Base.latest.x86_64.qcow2,iothread=1,discard=on
qm disk resize 200 scsi0 32G
qm set 200 --ide2 <storage>:cloudinit --boot order=scsi0
qm set 200 --ciuser sandbox --sshkeys /root/sandbox_ed25519.pub \
  --ipconfig0 ip=10.99.0.200/24,gw=10.99.0.1 \
  --nameserver "1.1.1.1 9.9.9.9" --searchdomain sandbox.internal
```

## Step 3: Create VM 201, Rocky Linux 10 (Proxmox host)

```bash
qm create 201 --name sbx-rocky10 --ostype l26 --cpu host --cores 2 --memory 4096 --balloon 0 \
  --scsihw virtio-scsi-single --net0 virtio,bridge=sbxnet,firewall=1 \
  --serial0 socket --vga serial0 --onboot 1 \
  --description "LLM sandbox: Rocky Linux 10. Reset with: qm rollback 201 clean"
qm set 201 --scsi0 <storage>:0,import-from=/root/cloud-images/Rocky-10-GenericCloud-Base.latest.x86_64.qcow2,iothread=1,discard=on
qm disk resize 201 scsi0 32G
qm set 201 --ide2 <storage>:cloudinit --boot order=scsi0
qm set 201 --ciuser sandbox --sshkeys /root/sandbox_ed25519.pub \
  --ipconfig0 ip=10.99.0.201/24,gw=10.99.0.1 \
  --nameserver "1.1.1.1 9.9.9.9" --searchdomain sandbox.internal
```

## Step 4: Create VM 202, Ubuntu 24.04 (Proxmox host)

```bash
qm create 202 --name sbx-ubuntu2404 --ostype l26 --cpu host --cores 2 --memory 4096 --balloon 0 \
  --scsihw virtio-scsi-single --net0 virtio,bridge=sbxnet,firewall=1 \
  --serial0 socket --vga serial0 --onboot 1 \
  --description "LLM sandbox: Ubuntu 24.04. Reset with: qm rollback 202 clean"
qm set 202 --scsi0 <storage>:0,import-from=/root/cloud-images/noble-server-cloudimg-amd64.img,iothread=1,discard=on
qm disk resize 202 scsi0 32G
qm set 202 --ide2 <storage>:cloudinit --boot order=scsi0
qm set 202 --ciuser sandbox --sshkeys /root/sandbox_ed25519.pub \
  --ipconfig0 ip=10.99.0.202/24,gw=10.99.0.1 \
  --nameserver "1.1.1.1 9.9.9.9" --searchdomain sandbox.internal
```

## Step 5: Create VM 203, Debian 13 (Proxmox host)

```bash
qm create 203 --name sbx-debian13 --ostype l26 --cpu host --cores 2 --memory 4096 --balloon 0 \
  --scsihw virtio-scsi-single --net0 virtio,bridge=sbxnet,firewall=1 \
  --serial0 socket --vga serial0 --onboot 1 \
  --description "LLM sandbox: Debian 13. Reset with: qm rollback 203 clean"
qm set 203 --scsi0 <storage>:0,import-from=/root/cloud-images/debian-13-genericcloud-amd64.qcow2,iothread=1,discard=on
qm disk resize 203 scsi0 32G
qm set 203 --ide2 <storage>:cloudinit --boot order=scsi0
qm set 203 --ciuser sandbox --sshkeys /root/sandbox_ed25519.pub \
  --ipconfig0 ip=10.99.0.203/24,gw=10.99.0.1 \
  --nameserver "1.1.1.1 9.9.9.9" --searchdomain sandbox.internal
```

## Step 6: First boot (Proxmox host)

```bash
qm start 200
qm start 201
qm start 202
qm start 203
```

cloud-init creates the user, sets the address, grows the disk and installs pending updates. Allow a few minutes. To watch one, `qm terminal 201` (Ctrl-O to leave).

## Step 7: Check each VM (OpenWebUI container)

On the Proxmox host:

```bash
pct enter <owui_ctid>
```

Inside the OpenWebUI container, one command per VM. `cloud-init status` needs `sudo`: on Rocky 8, cloud-init 23.4 crashes reading `/run/cloud-init/cloud.cfg` as a normal user.

```bash
ssh -i /root/.ssh/sandbox_ed25519 -o StrictHostKeyChecking=accept-new sandbox@10.99.0.200 'head -2 /etc/os-release; sudo -n true && echo SUDO-OK; sudo cloud-init status'
```

```bash
ssh -i /root/.ssh/sandbox_ed25519 -o StrictHostKeyChecking=accept-new sandbox@10.99.0.201 'head -2 /etc/os-release; sudo -n true && echo SUDO-OK; sudo cloud-init status'
```

```bash
ssh -i /root/.ssh/sandbox_ed25519 -o StrictHostKeyChecking=accept-new sandbox@10.99.0.202 'head -2 /etc/os-release; sudo -n true && echo SUDO-OK; sudo cloud-init status'
```

```bash
ssh -i /root/.ssh/sandbox_ed25519 -o StrictHostKeyChecking=accept-new sandbox@10.99.0.203 'head -2 /etc/os-release; sudo -n true && echo SUDO-OK; sudo cloud-init status'
```

Each should print the OS, `SUDO-OK` and `status: done`.

- **`degraded done`** in `cloud-init status --long` comes from a deprecation notice (Proxmox's generated config still uses the old `user:` key). It's harmless.
- **`status: error` on Rocky** is usually the first-boot `dnf upgrade` hitting a mirror that's halfway through a sync ("nothing provides python3 = ..."). Check with `sudo cloud-init status --long`, then rerun the upgrade once the mirror has caught up:

  ```bash
  ssh -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.201 'sudo dnf clean all && sudo dnf -y upgrade --refresh'
  ```

  Don't use `--nobest` or `--skip-broken` here; you want the snapshot fully consistent. cloud-init keeps reporting the old error afterwards, which is cosmetic. Re-running cloud-init to clear it would regenerate the VM's SSH host keys.

## Step 8: Turn the man pages on (OpenWebUI container)

The Rocky cloud images set `tsflags=nodocs`, so they have no man pages, and checking real man pages is half the point of having the sandboxes. This turns docs back on and reinstalls every package to get them. `-t` shows the progress: it's several minutes of output, and without it the command looks hung.

```bash
ssh -t -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.200 'sudo sed -i "/^tsflags=nodocs/d" /etc/dnf/dnf.conf && sudo dnf -y install man-db man-pages && sudo dnf -y reinstall "*"; sudo mandb -q; man -w dnf systemctl'
```

```bash
ssh -t -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.201 'sudo sed -i "/^tsflags=nodocs/d" /etc/dnf/dnf.conf && sudo dnf -y install man-db man-pages && sudo dnf -y reinstall "*"; sudo mandb -q; man -w dnf systemctl'
```

The Ubuntu and Debian cloud images already include man pages. Check them:

```bash
ssh -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.202 'man -w apt systemctl; ls /etc/dpkg/dpkg.cfg.d/'
```

```bash
ssh -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.203 'man -w apt systemctl; ls /etc/dpkg/dpkg.cfg.d/'
```

Both should print man page paths, with no `excludes` file in `dpkg.cfg.d`.

## Step 9: Check the isolation (Proxmox host, then OpenWebUI container)

On the Proxmox host, note the IPv6 link-local addresses of the host's sandbox bridge and of the OpenWebUI container:

```bash
ip -6 -br addr show sbxnet
pct exec <owui_ctid> -- ip -6 -br addr show eth1
```

Inside the OpenWebUI container, check the interface name in VM 203:

```bash
ssh -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.203 'ip -br link | grep -v "^lo"'
```

Then run the tests in VM 203. Replace `<host-fe80>` and `<owui-fe80>` with the addresses above (without `/64`), and `eth0` with the interface name if it's different:

```bash
ssh -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.203 'bash -s' <<'EOF'
curl -sS -m 10 -o /dev/null -w 'internet: %{http_code}\n' https://deb.debian.org/
getent hosts deb.debian.org >/dev/null && echo "DNS OK"
curl -sk -m 5 -o /dev/null https://10.99.0.1:8006/ && echo "FAIL: host API (v4)" || echo "OK: host API blocked (v4)"
curl -gsk -m 5 -o /dev/null "https://[<host-fe80>%eth0]:8006/" && echo "FAIL: host API (v6)" || echo "OK: host API blocked (v6)"
ping -c 1 -W 2 192.168.0.1 >/dev/null && echo "FAIL: LAN reachable" || echo "OK: LAN blocked"
timeout 3 bash -c '</dev/tcp/10.99.0.200/22' && echo "FAIL: other sandbox" || echo "OK: sandboxes isolated"
timeout 3 bash -c '</dev/tcp/10.99.0.10/22' && echo "FAIL: OpenWebUI (v4)" || echo "OK: OpenWebUI blocked (v4)"
timeout 3 bash -c '</dev/tcp/<owui-fe80>%eth0/22' && echo "FAIL: OpenWebUI (v6)" || echo "OK: OpenWebUI blocked (v6)"
EOF
```

Change `192.168.0.1` to your own LAN gateway. You should see `internet: 200`, `DNS OK` and six `OK` lines.

## Step 10: Take the clean snapshots (Proxmox host)

```bash
qm shutdown 200 --timeout 120
qm shutdown 201 --timeout 120
qm shutdown 202 --timeout 120
qm shutdown 203 --timeout 120
qm list | grep sbx-
qm snapshot 200 clean --description "Cloud image, cloud-init done, updated, man pages on"
qm snapshot 201 clean --description "Cloud image, cloud-init done, updated, man pages on"
qm snapshot 202 clean --description "Cloud image, cloud-init done, updated, man pages on"
qm snapshot 203 clean --description "Cloud image, cloud-init done, updated, man pages on"
qm start 200
qm start 201
qm start 202
qm start 203
```

Keep only this one snapshot per VM. On ZFS storage, Proxmox can only roll back to a VM's newest snapshot, so a second snapshot breaks the reset.

## Step 11: Test a rollback by hand (Proxmox host)

```bash
pct exec <owui_ctid> -- ssh -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.203 'sudo touch /root/BROKEN && sudo ls -la /root/BROKEN'
qm stop 203
qm rollback 203 clean
qm start 203
sleep 30
pct exec <owui_ctid> -- ssh -i /root/.ssh/sandbox_ed25519 sandbox@10.99.0.203 'sudo ls -la /root/BROKEN || echo "rollback OK"'
```

The last line should print `rollback OK`. A rollback keeps each VM's SSH host key, so the OpenWebUI container's `known_hosts` entries stay valid and the tool can use strict host-key checking.

Next: [3. Proxmox sandbox](03-proxmox-sandbox.md)
