# 4. API token and the OpenWebUI tool

The model reaches the sandboxes through one OpenWebUI tool, `openwebui/sandbox_tools.py`:

| Function | What it does |
| --- | --- |
| `list_sandboxes` | Lists each sandbox, its OS and whether it's running |
| `run_in_sandbox` | Runs a command or multi-line bash script (sent to `bash -s`) as `sandbox`, and returns the exit code, stdout and stderr |
| `write_file_in_sandbox` | Writes a file exactly as given, optionally as root, and returns its mode and checksum |
| `reset_sandbox` | Stops the VM, rolls it back to `clean`, starts it and waits for SSH |

Commands go over SSH with the key from step 1. Resets go through a Proxmox API token that can only check status, power VMs on and off, and roll back VMs 200–204. The token is stored in the tool's Valves, where the model can't see it.

Values to substitute:

- `<node>`: the Proxmox node name (`hostname -s` on the host)
- `<pve-fqdn>`: the host's DNS name as it appears in its certificate
- `<owui_ctid>`: the OpenWebUI container's ID

## Step 1: Create the role, user and token (Proxmox host)

```bash
pveum role add SandboxCtl --privs "VM.Audit,VM.PowerMgmt,VM.Snapshot.Rollback"
pveum user add sandbox-ctl@pve --comment "OpenWebUI sandbox reset, no login"
pveum user token add sandbox-ctl@pve owui --privsep 1 --comment "OpenWebUI Sandbox VMs tool"
```

Copy the token `value` it prints. Proxmox shows it only once.

The user has no password, so it can't log in to the web UI. The token has privilege separation turned on, so it gets only what's granted to it directly.

## Step 2: Grant access to the sandbox VMs only (Proxmox host)

```bash
pveum acl modify /vms/200 --users sandbox-ctl@pve --roles SandboxCtl
pveum acl modify /vms/200 --tokens 'sandbox-ctl@pve!owui' --roles SandboxCtl
pveum acl modify /vms/201 --users sandbox-ctl@pve --roles SandboxCtl
pveum acl modify /vms/201 --tokens 'sandbox-ctl@pve!owui' --roles SandboxCtl
pveum acl modify /vms/202 --users sandbox-ctl@pve --roles SandboxCtl
pveum acl modify /vms/202 --tokens 'sandbox-ctl@pve!owui' --roles SandboxCtl
pveum acl modify /vms/203 --users sandbox-ctl@pve --roles SandboxCtl
pveum acl modify /vms/203 --tokens 'sandbox-ctl@pve!owui' --roles SandboxCtl
pveum acl modify /vms/204 --users sandbox-ctl@pve --roles SandboxCtl
pveum acl modify /vms/204 --tokens 'sandbox-ctl@pve!owui' --roles SandboxCtl
pveum user token permissions sandbox-ctl@pve owui
```

The output should list `/vms/200` to `/vms/204`, each with `VM.Audit`, `VM.PowerMgmt` and `VM.Snapshot.Rollback`, and nothing else.

## Step 3: Check the certificate name and copy the CA (Proxmox host)

```bash
openssl x509 -in /etc/pve/local/pve-ssl.pem -noout -ext subjectAltName
pct push <owui_ctid> /etc/pve/pve-root-ca.pem /root/.ssh/pve-root-ca.pem
```

Use one of the DNS names (or IP addresses) listed as `<pve-fqdn>`. The tool verifies the API certificate against Proxmox's own CA, so the URL has to match.

## Step 4: Test the token from the OpenWebUI container

On the Proxmox host:

```bash
pct enter <owui_ctid>
```

Inside the container (the leading space keeps the secret out of shell history). Use the ID of a guest that is *not* a sandbox in place of `<other-vmid>`:

```bash
 export PVE_TOKEN='sandbox-ctl@pve!owui=<token-secret>'
curl -sS --cacert /root/.ssh/pve-root-ca.pem -H "Authorization: PVEAPIToken=$PVE_TOKEN" https://<pve-fqdn>:8006/api2/json/nodes/<node>/qemu/203/status/current | head -c 200; echo
curl -sS --cacert /root/.ssh/pve-root-ca.pem -H "Authorization: PVEAPIToken=$PVE_TOKEN" https://<pve-fqdn>:8006/api2/json/nodes/<node>/lxc/<other-vmid>/status/current | head -c 200; echo
unset PVE_TOKEN
exit
```

The first should return JSON with `"status":"running"`, and the second `Permission check failed`.

## Step 5: Install the tool (OpenWebUI, browser)

1. **Workspace → Tools → +**. Replace the example with the whole of `openwebui/sandbox_tools.py`, name it `Sandbox VMs`, and save.
2. Click the tool's **gear icon (Valves)** and set:
   - `pve_url`: `https://<pve-fqdn>:8006`
   - `pve_node`: `<node>`
   - `pve_token_secret`: the secret only, without the `sandbox-ctl@pve!owui=` prefix
3. Save.

The other Valves default to the paths used in these docs: key `/root/.ssh/sandbox_ed25519`, CA `/root/.ssh/pve-root-ca.pem`, user `sandbox`, snapshot `clean`, timeouts 300 s default / 1800 s maximum, output trimmed to 12,000 characters.

## Step 6: Give the tool to your model (OpenWebUI, browser)

1. **Workspace → Models**, edit the model, and tick **Sandbox VMs** under Tools.
2. Under Advanced Params, set **Function Calling** to **Native**.
3. Append `openwebui/system-prompt.txt` to the model's system prompt and save.

## Step 7: Test it from a chat

1. `List the sandboxes.`
2. `On rocky10, what does dnf needs-restarting -r return when no reboot is needed, and what exit code? Check the man page and run it.`
3. `Write a script that prints the OS name and the number of pending updates, test it on rocky8 and debian13.`
4. `On the pve sandbox, create a small Debian 13 LXC container from the standard template, start it, show its status, then reset the sandbox.`

Afterwards, check on the Proxmox host that resets went through the token:

```bash
grep -h 'sandbox-ctl@pve!owui' /var/log/pve/tasks/index | tail -10
```

You should see `qmstop`, `qmrollback` and `qmstart` tasks owned by `sandbox-ctl@pve!owui`.

## Notes

- **Timeouts:** when a command times out, the tool closes the SSH session, but a background job in the VM can keep running. `reset_sandbox` clears it.
- **Rebuilt VMs:** if you rebuild a sandbox from scratch, its host key changes. In the OpenWebUI container, run `ssh-keygen -R 10.99.0.20x` and connect once by hand before the tool will use it again.
- **OpenWebUI in Docker:** the tool runs `ssh` and reads the key and CA from inside the OpenWebUI process's environment. Mount the key, the CA and a `known_hosts` file into the container, make sure `ssh` is installed in the image, and set the Valves paths to match.

Next: [5. Weekly refresh](05-weekly-refresh.md)
