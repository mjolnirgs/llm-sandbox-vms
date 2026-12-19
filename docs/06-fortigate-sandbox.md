# 6. FortiGate sandbox (VM 205) and a client behind it (VM 206)

> **Status:** these steps are new and not yet confirmed end to end. Step 8 checks the one uncertain part, how FortiOS takes batched CLI commands over SSH, and the tool has a setting for either answer.

A licensed FortiGate-VM the model can configure through the FortiOS CLI, with a small Debian client behind it, so firewall policies, NAT, routing and the like can be tested with real traffic.

| VMID | Name | Interfaces |
| --- | --- | --- |
| 205 | sbx-fgt | port1 on `sbxnet` 10.99.0.205/24 (WAN, gateway 10.99.0.1); port2 on `sbxlan` 10.99.1.1/24 (test LAN) |
| 206 | sbx-fgtclient | eth0 on `sbxnet` 10.99.0.206/24 (management only, no gateway); eth1 on `sbxlan` 10.99.1.10/24, default route via the FortiGate |

`sbxlan` is a new SDN vnet with no subnet: a plain bridge with no address on the Proxmox host, so the only way off it is through the FortiGate. The client's management interface lets the OpenWebUI tool reach it even when a test has broken the FortiGate's policies, and the sandbox firewall group stops that interface from going anywhere else.

You'll need:

- A FortiGate-VM licence (a licence file, or a FortiFlex token)
- The FortiGate-VM **KVM** image from the Fortinet support site, for the FortiOS version you want: `FGT_VM64_KVM-v7.x.x...-FORTINET.out.kvm.zip`, which contains `fortios.qcow2`

Values to substitute:

- `<storage>`: storage for VM disks
- `<owui_ctid>`: the OpenWebUI container's ID
- `<pve-host>`: the Proxmox host's name or address, as you SSH to it from your workstation
- `<fgt-zip>`: the KVM image file name

The FortiGate gets 2 vCPUs and 4 GB RAM. Size it to your licence: a VM01 licence allows only 1 vCPU and 2 GB.

## Step 1: Create the test LAN vnet (Proxmox host)

```bash
pvesh create /cluster/sdn/vnets --vnet sbxlan --zone sbx --alias "LLM sandbox test LAN behind the FortiGate"
pvesh set /cluster/sdn
sleep 5
ip -br link show sbxlan
ip -br addr show sbxlan
```

`sbxlan` should be UP with no IPv4 address. That's intended: the host isn't a router for this LAN.

## Step 2: Firewall files for VMs 205 and 206 (Proxmox host)

VM 205 also accepts HTTPS and SSH from the host's own sandbox address (10.99.0.1), so you can set it up and license it through an SSH tunnel. It still can't start connections to the host.

```bash
cat > /etc/pve/firewall/205.fw <<'EOF'
[OPTIONS]
enable: 1
policy_in: DROP
policy_out: ACCEPT

[RULES]
IN ACCEPT -source 10.99.0.1 -p tcp -dport 443 -log nolog
IN ACCEPT -source 10.99.0.1 -p tcp -dport 22 -log nolog
GROUP sandbox
EOF
cat > /etc/pve/firewall/206.fw <<'EOF'
[OPTIONS]
enable: 1
policy_in: DROP
policy_out: ACCEPT

[RULES]
GROUP sandbox
EOF
pve-firewall compile >/dev/null && echo "compile OK"
```

Only the `sbxnet` interfaces get `firewall=1` (Steps 4 and 10). The `sbxlan` interfaces stay unfiltered at the host, because that LAN is the FortiGate's to police.

## Step 3: Let the API token reset VMs 205 and 206 (Proxmox host)

```bash
pveum acl modify /vms/205 --users sandbox-ctl@pve --roles SandboxCtl
pveum acl modify /vms/205 --tokens 'sandbox-ctl@pve!owui' --roles SandboxCtl
pveum acl modify /vms/206 --users sandbox-ctl@pve --roles SandboxCtl
pveum acl modify /vms/206 --tokens 'sandbox-ctl@pve!owui' --roles SandboxCtl
pveum user token permissions sandbox-ctl@pve owui
```

## Step 4: Import the image and create VM 205 (workstation, then Proxmox host)

On your workstation:

```bash
scp ~/Downloads/<fgt-zip> root@<pve-host>:/root/
```

On the Proxmox host:

```bash
mkdir -p /root/fgt-image
cd /root/fgt-image
unzip -o /root/<fgt-zip>
ls -la /root/fgt-image/fortios.qcow2
qm create 205 --name sbx-fgt --ostype l26 --cpu host --cores 2 --memory 4096 --balloon 0 \
  --net0 virtio,bridge=sbxnet,firewall=1 \
  --net1 virtio,bridge=sbxlan,firewall=0 \
  --serial0 socket --onboot 1 \
  --description "LLM sandbox: FortiGate-VM. port1 sbxnet 10.99.0.205, port2 sbxlan 10.99.1.1. Reset with: qm rollback 205 clean"
qm set 205 --virtio0 <storage>:0,import-from=/root/fgt-image/fortios.qcow2
qm set 205 --virtio1 <storage>:32
qm set 205 --boot order=virtio0
qm config 205
```

`virtio1` is the 32 GB log disk. FortiOS formats it on first boot.

## Step 5: First boot and minimal network config (Proxmox console)

```bash
qm start 205
```

Open **VM 205 → Console** in the Proxmox web UI. When the login prompt appears, log in as `admin` with an empty password. Set a new admin password when asked, and save it in your password manager. Then type:

```text
config system interface
edit port1
set mode static
set ip 10.99.0.205/24
set allowaccess ping https ssh
next
end
config router static
edit 1
set gateway 10.99.0.1
set device port1
next
end
config system dns
set primary 1.1.1.1
set secondary 9.9.9.9
end
execute ping 1.1.1.1
```

The ping should get replies. That's all the typing needed; the rest goes over SSH.

## Step 6: License it (workstation)

Open a tunnel through the Proxmox host from your workstation:

```bash
ssh -L 8443:10.99.0.205:443 root@<pve-host>
```

Leave it open and browse to https://localhost:8443. Log in as `admin`, then upload the licence file under **System → FortiGuard → License**. (With a FortiFlex token instead, run `execute vm-license <token>` on the console.) The FortiGate validates with FortiGuard over the sandbox network's NAT, then reboots.

After it's back, check it on the Proxmox host:

```bash
ssh admin@10.99.0.205 'get system status'
```

Look for `License Status: Valid` and the serial number.

## Step 7: Baseline configuration and the model's admin (Proxmox host)

This creates the admin `llm` for the model: SSH key only, trusted only from the OpenWebUI container's sandbox address. It also sets up port2, a LAN-to-WAN policy with NAT for the client, and turns off the `--More--` pager, which would otherwise stall non-interactive output.

```bash
KEY=$(cat /root/sandbox_ed25519.pub)
LLMPW=$(openssl rand -base64 24)
ssh -T admin@10.99.0.205 <<EOF
config system global
set hostname sbx-fgt
end
config system console
set output standard
end
config system interface
edit port2
set mode static
set ip 10.99.1.1/24
set allowaccess ping
set role lan
next
edit port1
set role wan
next
end
config firewall policy
edit 1
set name "test-lan-to-internet"
set srcintf "port2"
set dstintf "port1"
set srcaddr "all"
set dstaddr "all"
set action accept
set schedule "always"
set service "ALL"
set nat enable
next
end
config system admin
edit "llm"
set accprofile "super_admin"
set vdom "root"
set password "$LLMPW"
set ssh-public-key1 "$KEY"
set trusthost1 10.99.0.10 255.255.255.255
next
end
EOF
unset LLMPW
ssh admin@10.99.0.205 'show system admin llm'
```

You'll be asked for the admin password once; the configuration itself is read from the heredoc. `show system admin llm` should list the key and the trusted host. The `llm` password is random and never shown; the account is meant for key login only.

If `show system admin llm` prints nothing, your FortiOS build ignored the piped commands. Paste the same block (with the key and a password typed in) into the GUI's CLI console instead: the **>_** icon at the top of the GUI, through the tunnel from Step 6. Then use `argument` for `fortios_input` in Step 13.

If FortiOS rejects the `ssh-public-key1` line, your version doesn't accept ed25519 admin keys. Make an RSA key for the FortiGate in the OpenWebUI container:

```bash
pct exec <owui_ctid> -- ssh-keygen -t rsa -b 4096 -N "" -C "openwebui-fortigate" -f /root/.ssh/sandbox_fgt_rsa
pct pull <owui_ctid> /root/.ssh/sandbox_fgt_rsa.pub /root/sandbox_fgt_rsa.pub
KEY=$(cat /root/sandbox_fgt_rsa.pub)
ssh -T admin@10.99.0.205 <<EOF
config system admin
edit "llm"
set ssh-public-key1 "$KEY"
next
end
EOF
```

and set the tool's `fortios_ssh_key` Valve to `/root/.ssh/sandbox_fgt_rsa` in Step 13.

## Step 8: Check how the CLI accepts batched commands (OpenWebUI container)

On the Proxmox host:

```bash
pct enter <owui_ctid>
```

Inside the OpenWebUI container, first with commands on standard input, which is the tool's default:

```bash
printf 'get system status\nget router info routing-table all\n' | ssh -T -i /root/.ssh/sandbox_ed25519 -o StrictHostKeyChecking=accept-new llm@10.99.0.205
```

Then with commands as a single argument:

```bash
ssh -i /root/.ssh/sandbox_ed25519 llm@10.99.0.205 'get system status
get router info routing-table all'
```

Note which one prints both the status and the routing table. You'll set the tool's `fortios_input` Valve to `stdin` or `argument` to match in Step 13. (Use `/root/.ssh/sandbox_fgt_rsa` instead if you made the RSA key in Step 7.)

```bash
exit
```

## Step 9: Create the client VM 206 (Proxmox host)

The client is the Debian 13 cloud image again, with two interfaces: management on `sbxnet` with no gateway, and the test LAN with its default route through the FortiGate.

```bash
qm create 206 --name sbx-fgtclient --ostype l26 --cpu host --cores 1 --memory 2048 --balloon 0 \
  --scsihw virtio-scsi-single \
  --net0 virtio,bridge=sbxnet,firewall=1 \
  --net1 virtio,bridge=sbxlan,firewall=0 \
  --serial0 socket --vga serial0 --onboot 1 \
  --description "LLM sandbox: Debian 13 client behind the FortiGate. Reset with: qm rollback 206 clean"
qm set 206 --scsi0 <storage>:0,import-from=/root/cloud-images/debian-13-genericcloud-amd64.qcow2,iothread=1,discard=on
qm disk resize 206 scsi0 16G
qm set 206 --ide2 <storage>:cloudinit --boot order=scsi0
qm set 206 --ciuser sandbox --sshkeys /root/sandbox_ed25519.pub \
  --ipconfig0 ip=10.99.0.206/24 \
  --ipconfig1 ip=10.99.1.10/24,gw=10.99.1.1 \
  --nameserver "1.1.1.1 9.9.9.9" --searchdomain sandbox.internal
qm start 206
```

The first-boot package update goes through the FortiGate, so VM 205 must be up and configured first.

## Step 10: Check the client (OpenWebUI container)

On the Proxmox host:

```bash
pct enter <owui_ctid>
```

Inside the OpenWebUI container:

```bash
ssh -i /root/.ssh/sandbox_ed25519 -o StrictHostKeyChecking=accept-new sandbox@10.99.0.206 'bash -s' <<'EOF'
sudo cloud-init status
ip -br addr
ip route
curl -sS -m 10 -o /dev/null -w 'internet: %{http_code}\n' https://deb.debian.org/
ping -c 1 -W 2 192.168.0.1 >/dev/null && echo "FAIL: LAN reachable" || echo "OK: LAN blocked"
timeout 3 bash -c '</dev/tcp/10.99.0.200/22' && echo "FAIL: other sandbox reachable" || echo "OK: sandboxes isolated"
sudo apt-get install -y -qq traceroute >/dev/null && traceroute -n -m 3 1.1.1.1
EOF
```

What to look for:

- `status: done`
- The default route via `10.99.1.1`
- `internet: 200`
- Two `OK` lines (change `192.168.0.1` to your LAN gateway)
- A traceroute whose first hop is `10.99.1.1` and second is `10.99.0.1`: through the FortiGate, then out through the host's NAT

Then check that the FortiGate sees that traffic:

```bash
printf 'diagnose sys session filter src 10.99.1.10\ndiagnose sys session list\n' | ssh -T -i /root/.ssh/sandbox_ed25519 llm@10.99.0.205 | head -30
exit
```

## Step 11: Shut both down cleanly (Proxmox console, then Proxmox host)

Shut the FortiGate down from its console (**VM 205 → Console**), so FortiOS closes its disks properly:

```text
execute shutdown
```

Answer `y`. Then, on the Proxmox host:

```bash
qm shutdown 206 --timeout 120
qm status 205
qm status 206
```

Both should show `stopped`.

## Step 12: Take the clean snapshots (Proxmox host)

```bash
qm snapshot 205 clean --description "FortiGate-VM licensed, baseline: port1 WAN, port2 test LAN, NAT policy, admin llm"
qm snapshot 206 clean --description "Debian 13 client behind the FortiGate, cloud-init done, updated"
qm start 205
qm start 206
```

## Step 13: Update the tool and the system prompt (OpenWebUI, browser)

1. In **Workspace → Tools → Sandbox VMs**, replace the code with `openwebui/sandbox_tools.py` version 1.1.0 and save. Your Valves are kept.
2. In the tool's Valves:
   - `fortios_input`: `stdin` or `argument`, whichever worked in Step 8
   - `fortios_ssh_key`: only if you made the RSA key
3. Replace the sandbox section of the model's system prompt with the current `openwebui/system-prompt.txt`.

## Step 14: Test it from a chat

1. `List the sandboxes.`
2. `On the fortigate, show the firewall policies and the routing table.`
3. `Block ICMP from the test LAN to the internet on the fortigate, prove it with a ping from fgt-client, then put it back and prove ping works again.`
4. `Reset the fortigate and fgt-client.`

## Notes

- **Licence:** rolling back keeps the VM's UUID and the licence, so each reset is still the same licensed FortiGate. Don't clone VM 205; a clone is a second FortiGate as far as licensing is concerned.
- **FortiGuard:** after a reset, the FortiGate reconnects to FortiGuard as it boots, which takes a minute or two before it reports its licence as valid again.
- **Upgrades:** the weekly `sandbox-refresh` leaves VMs 205 and 206 alone. To move to a new FortiOS build, upgrade VM 205 yourself, check it, shut it down from the console, and replace its snapshot (`qm delsnapshot 205 clean`, then `qm snapshot 205 clean`). Refresh the client's snapshot the same way when you want its packages updated.
- **Recovering the FortiGate by hand:** if a test leaves the `llm` admin locked out, `reset_sandbox` still works, because it uses the Proxmox API, not the FortiGate.
