# 1. Sandbox network and firewall

This creates an isolated network for the sandbox VMs on the Proxmox host. The sandboxes can reach the internet (NAT, for package installs) but not your LAN, the Proxmox host, the OpenWebUI container or each other. Only the OpenWebUI container can SSH in.

| Address | What |
| --- | --- |
| 10.99.0.0/24 | Sandbox network (SDN simple zone `sbx`, vnet `sbxnet`) |
| 10.99.0.1 | Gateway on the Proxmox host (NAT out) |
| 10.99.0.10 | OpenWebUI container, second interface |
| 10.99.0.200–204 | Sandbox VMs 200–204 |

Values to substitute throughout:

- `<owui_ctid>`: the ID of the LXC container running OpenWebUI

If 10.99.0.0/24 is already used on your network, pick another private /24 and change it everywhere, including `proxmox/cluster.fw`.

## Step 1: Check the host (Proxmox host)

```bash
grep -n 'interfaces.d' /etc/network/interfaces
sysctl net.ipv4.ip_forward
ls -la /etc/pve/firewall/
cat /etc/pve/firewall/cluster.fw 2>/dev/null || echo "no cluster.fw"
```

What to look for:

- **`grep`:** it must print `source /etc/network/interfaces.d/*`, which SDN needs. If it prints nothing, add the line:

  ```bash
  echo 'source /etc/network/interfaces.d/*' >> /etc/network/interfaces
  ```
- **`cluster.fw`:** if it prints `no cluster.fw`, carry on. If you already have one, don't overwrite it in Step 4; merge the `[group sandbox]` section from `proxmox/cluster.fw` into it by hand.

## Step 2: Turn on IP forwarding (Proxmox host)

```bash
echo 'net.ipv4.ip_forward = 1' > /etc/sysctl.d/99-sandbox-forward.conf
sysctl --system | grep ip_forward
sysctl net.ipv4.ip_forward
```

The last line should print `net.ipv4.ip_forward = 1`.

## Step 3: Create the SDN zone, vnet and subnet (Proxmox host)

```bash
pvesh create /cluster/sdn/zones --type simple --zone sbx
pvesh create /cluster/sdn/vnets --vnet sbxnet --zone sbx --alias "LLM sandbox VMs"
pvesh create /cluster/sdn/vnets/sbxnet/subnets --type subnet --subnet 10.99.0.0/24 --gateway 10.99.0.1 --snat 1
pvesh set /cluster/sdn
sleep 5
ip -br addr show sbxnet
iptables -t nat -S | grep 10.99.0.0
```

`sbxnet` should be UP with `10.99.0.1/24`, and there should be a MASQUERADE rule for `10.99.0.0/24`.

## Step 4: Create the firewall rules (Proxmox host)

Only if Step 1 printed `no cluster.fw`:

```bash
cat > /etc/pve/firewall/cluster.fw <<'EOF'
[OPTIONS]
enable: 1
policy_in: ACCEPT
policy_out: ACCEPT

[group sandbox]
IN ACCEPT -source 10.99.0.10 -p tcp -dport 22 -log nolog
IN ACCEPT -source 10.99.0.10 -p icmp -log nolog
OUT DROP -dest 10.99.0.1 -log nolog
OUT DROP -dest 10.0.0.0/8 -log nolog
OUT DROP -dest 172.16.0.0/12 -log nolog
OUT DROP -dest 192.168.0.0/16 -log nolog
OUT DROP -dest 169.254.0.0/16 -log nolog
OUT DROP -dest fe80::/10 -log nolog
OUT DROP -dest fc00::/7 -log nolog
EOF
pve-firewall compile >/dev/null && echo "compile OK"
pve-firewall restart
pve-firewall status
```

How it works:

- **The datacenter firewall is enabled with ACCEPT policies,** so the host and your existing guests behave exactly as before. Only guests whose own `.fw` file enables the firewall are filtered.
- **The `sandbox` group is the actual policy:** inbound SSH and ping from the OpenWebUI container only; outbound, everything except private, link-local and unique-local ranges and the host's gateway address. That blocks the LAN, the Proxmox API at 10.99.0.1, the OpenWebUI container and the other sandboxes.
- **The IPv6 rules are not optional.** The VMs get IPv6 link-local addresses automatically, and the Proxmox API listens on IPv6 too. Without the `fe80::/10` rule a sandbox could reach the host's web UI over link-local IPv6 even with every IPv4 range blocked.
- **SSH replies still get back** to the OpenWebUI container, because the Proxmox firewall accepts established connections before it checks any rules.

`pve-firewall status` should say `Status: enabled/running`.

## Step 5: Create the per-VM firewall files (Proxmox host)

```bash
cat > /etc/pve/firewall/200.fw <<'EOF'
[OPTIONS]
enable: 1
policy_in: DROP
policy_out: ACCEPT

[RULES]
GROUP sandbox
EOF
cat > /etc/pve/firewall/201.fw <<'EOF'
[OPTIONS]
enable: 1
policy_in: DROP
policy_out: ACCEPT

[RULES]
GROUP sandbox
EOF
cat > /etc/pve/firewall/202.fw <<'EOF'
[OPTIONS]
enable: 1
policy_in: DROP
policy_out: ACCEPT

[RULES]
GROUP sandbox
EOF
cat > /etc/pve/firewall/203.fw <<'EOF'
[OPTIONS]
enable: 1
policy_in: DROP
policy_out: ACCEPT

[RULES]
GROUP sandbox
EOF
cat > /etc/pve/firewall/204.fw <<'EOF'
[OPTIONS]
enable: 1
policy_in: DROP
policy_out: ACCEPT

[RULES]
GROUP sandbox
EOF
ls -la /etc/pve/firewall/
```

## Step 6: Connect the OpenWebUI container to the sandbox network (Proxmox host)

```bash
pct config <owui_ctid> | grep -E '^net'
pct set <owui_ctid> --net1 name=eth1,bridge=sbxnet,ip=10.99.0.10/24
pct config <owui_ctid> | grep -E '^net'
pct exec <owui_ctid> -- ip -br addr show eth1
```

`eth1` should be UP with `10.99.0.10/24`. Don't give it a gateway; the container's default route stays on your LAN.

## Step 7: Create the SSH key the model will use (OpenWebUI container)

These docs assume OpenWebUI runs directly in the container as root (for example a `uv` or `pip` install with a systemd service), not in Docker. Check with:

```bash
pct exec <owui_ctid> -- ps -eo user,args | grep -i [o]pen-webui
```

Then, on the Proxmox host:

```bash
pct enter <owui_ctid>
```

Inside the OpenWebUI container:

```bash
mkdir -p /root/.ssh
chmod 700 /root/.ssh
ssh-keygen -t ed25519 -N "" -C "openwebui-sandbox" -f /root/.ssh/sandbox_ed25519
cat /root/.ssh/sandbox_ed25519.pub
command -v ssh || apt install -y openssh-client
exit
```

Back on the Proxmox host, copy the public key out for cloud-init:

```bash
pct pull <owui_ctid> /root/.ssh/sandbox_ed25519.pub /root/sandbox_ed25519.pub
cat /root/sandbox_ed25519.pub
```

## Step 8: Keep the sandboxes out of your backups (Proxmox host)

If a backup job covers all guests, exclude the sandboxes. They're disposable and constantly changing:

```bash
cat /etc/pve/jobs.cfg
```

For a job with `all 1`, add 200–204 to its exclude list. `--exclude` replaces the existing list, so include any IDs already excluded:

```bash
pvesh set /cluster/backup/<job-id> --exclude 200,201,202,203,204
pvesh get /cluster/backup/<job-id>
```

Next: [2. Linux sandboxes](02-linux-sandboxes.md)
