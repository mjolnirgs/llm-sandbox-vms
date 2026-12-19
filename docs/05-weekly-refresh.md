# 5. Weekly refresh of the clean snapshots

`scripts/sandbox-refresh` keeps the `clean` snapshots current. A systemd timer runs it every Sunday at 03:30. For each sandbox it:

1. Rolls the VM back to `clean`. Anything the model left there is discarded.
2. Counts the pending updates in that clean state and reads the snapshot's age.
3. Refreshes the VM if the snapshot is **14 days old or more**, or **20 or more updates** are pending: updates it, reboots it, checks that SSH, sudo and systemd come back, then replaces `clean`.

If any step fails (a mirror mid-sync, a failed upgrade, a VM that doesn't come back), the VM is rolled back and the **old snapshot is kept**. The run is marked failed and the next one tries again.

The script runs on the Proxmox host and reaches the VMs through `pct exec <owui_ctid> -- ssh ...`, because the OpenWebUI container is the only address the sandbox firewall lets in.

## Step 1: Check that pct exec passes input through (Proxmox host)

```bash
echo "stdin works" | pct exec <owui_ctid> -- cat
echo 'echo "via ssh: $(hostname)"' | pct exec <owui_ctid> -- ssh -i /root/.ssh/sandbox_ed25519 -o BatchMode=yes sandbox@10.99.0.203 'bash -s'
```

You should see `stdin works` and `via ssh: sbx-debian13`.

## Step 2: Install the script and its settings (Proxmox host)

Copy `scripts/sandbox-refresh` to `/usr/local/sbin/sandbox-refresh` on the host, then:

```bash
chmod 755 /usr/local/sbin/sandbox-refresh
cat > /etc/default/sandbox-refresh <<'EOF'
OWUI_CT=<owui_ctid>
MAX_AGE_DAYS=14
MIN_PENDING=20
EOF
/usr/local/sbin/sandbox-refresh --help
```

The node name defaults to `hostname -s`. If yours differs, add `NODE=<node>` to `/etc/default/sandbox-refresh`.

## Step 3: Check-only run on one VM (Proxmox host)

```bash
/usr/local/sbin/sandbox-refresh --check --vm 203
```

This still rolls VM 203 back to `clean`, because it measures the clean state. Expect output like `VM 203: 0 updates pending, snapshot 0 days old: fresh enough, no change`.

## Step 4: One forced refresh (Proxmox host)

```bash
/usr/local/sbin/sandbox-refresh --force --vm 203
qm config 203 --snapshot clean | grep description
```

It should log the update, the reboot, a line like `kernel 6.12..., system running`, and `new 'clean' snapshot taken`. `system degraded` after the reboot still passes; it means a unit failed at boot.

## Step 5: Service and timer (Proxmox host)

Copy `systemd/sandbox-refresh.service` and `systemd/sandbox-refresh.timer` to `/etc/systemd/system/`, then:

```bash
systemctl daemon-reload
systemctl enable --now sandbox-refresh.timer
systemctl list-timers sandbox-refresh.timer --no-pager
```

`Persistent=true` means a run missed while the host was off happens soon after the next boot. Right after you enable the timer, `LAST` shows the enable time even though nothing has run yet.

## Day to day

```bash
journalctl -u sandbox-refresh.service -n 60 --no-pager
cat /var/lib/sandbox-refresh/last-run
systemctl start sandbox-refresh.service
/usr/local/sbin/sandbox-refresh --force --vm 201
```

In order: the last run's log, its result, a run right now, and a forced refresh of one VM.

## Why only one snapshot

On ZFS-backed storage, Proxmox can only roll back to a VM's newest snapshot. Keeping a "previous" snapshot alongside `clean` would break `reset_sandbox`, so the script replaces `clean` in place, and only after the updated VM has passed its checks.

Next (optional): [6. FortiGate sandbox](06-fortigate-sandbox.md)
