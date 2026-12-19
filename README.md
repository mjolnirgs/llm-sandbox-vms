# llm-sandbox-vms

Disposable test VMs on Proxmox VE for a local LLM to try its own scripts and commands in, driven from [Open WebUI](https://github.com/open-webui/open-webui) tools.

The model gets seven sandboxes (Rocky Linux 8, Rocky Linux 10, Ubuntu 24.04, Debian 13, a nested Proxmox VE 9, and an optional licensed FortiGate-VM with a client behind it) and four functions: list them, run a command or script in one, write a file into one, and roll one back to a clean snapshot. It can check real man pages on the right OS, run its scripts, break things, and reset. None of that touches your network.

Background and a sample session: [Giving my local LLM its own sandbox VMs](https://www.tooleweb.ca/blog/llm-sandbox-vms/).

## How it fits together

```text
 Open WebUI container (LXC)                    Proxmox VE host
 ┌──────────────────────────────┐              ┌──────────────────────────────────────────┐
 │ open-webui + "Sandbox VMs"   │── HTTPS ────▶│ API (token: status/power/rollback on     │
 │ tool (sandbox_tools.py)      │   (LAN)      │      VMs 200-204 only)                    │
 │                              │              │                                          │
 │ eth1 10.99.0.10 ─────────────┼── SSH ──┐    │ sbxnet 10.99.0.1/24  (SDN simple zone,   │
 └──────────────────────────────┘         │    │        NAT to the internet)              │
                                          └───▶│   VM 200 rocky8      10.99.0.200          │
                                               │   VM 201 rocky10     10.99.0.201          │
                                               │   VM 202 ubuntu2404  10.99.0.202          │
                                               │   VM 203 debian13    10.99.0.203          │
                                               │   VM 204 pve         10.99.0.204 (nested) │
                                               │   VM 205 fortigate   10.99.0.205 port1    │
                                               │        port2 10.99.1.1 ── sbxlan (no host │
                                               │        address) ── VM 206 fgt-client      │
                                               │        10.99.1.10 (mgmt 10.99.0.206)      │
                                               └──────────────────────────────────────────┘
```

- **Network:** the sandboxes sit on their own SDN subnet with NAT out, so package installs work. The Proxmox firewall group in `proxmox/cluster.fw` blocks them from every private, link-local and unique-local range (IPv4 and IPv6). That includes your LAN, the host's API, the Open WebUI container and each other. Only the Open WebUI container can SSH in.
- **Inside the VMs:** a `sandbox` user with key-only SSH and passwordless sudo. The VMs are meant to be broken.
- **Resetting:** each VM has one snapshot, `clean`. The tool's `reset_sandbox` rolls back through a Proxmox API token that can only check status, power on and off, and roll back VMs 200–204.
- **Freshness:** `sandbox-refresh` runs weekly. When a snapshot is old or many updates are pending, it updates the VM, reboots and checks it, and only then replaces `clean`. On any failure it keeps the old snapshot.

## Requirements

- Proxmox VE 9 with SDN (`ifupdown2`) and a CPU with nested virtualisation (only for the Proxmox sandbox)
- Open WebUI installed directly in an LXC container (not Docker; see the notes in docs/04 if yours is), running as root
- A model with good native function calling. Developed with Qwen4-35B-A3B on llama.cpp and Strata.
- About 24 GB RAM and 200 GB disk for the five core VMs, plus 6 GB and 70 GB for the FortiGate pair
- For the FortiGate sandbox: a FortiGate-VM licence and the KVM image from the Fortinet support site

## Repository layout

| Path | What |
| --- | --- |
| `docs/01-network-and-firewall.md` | SDN network, firewall group, Open WebUI's second interface, SSH key |
| `docs/02-linux-sandboxes.md` | VMs 200–203 from cloud images, man pages, isolation tests, snapshots |
| `docs/03-proxmox-sandbox.md` | VM 204, unattended Proxmox VE install with an answer file |
| `docs/04-openwebui-tool.md` | Limited API token, installing the tool, system prompt, tests |
| `docs/05-weekly-refresh.md` | The refresh script and its systemd timer |
| `docs/06-fortigate-sandbox.md` | Optional: a licensed FortiGate-VM (VM 205) with a Debian client behind it (VM 206) |
| `openwebui/sandbox_tools.py` | The Open WebUI tool |
| `openwebui/system-prompt.txt` | System prompt section that tells the model how to use the sandboxes |
| `scripts/sandbox-refresh` | Weekly snapshot refresh, runs on the Proxmox host |
| `systemd/` | Service and timer for `sandbox-refresh` |
| `proxmox/` | Firewall files and an example answer file |

Follow the docs in order. Every step names the machine it runs on and gives the full commands.

## Limitations

- **One request at a time per sandbox.** Two chats testing in the same VM can interfere with each other.
- **A timed-out command can keep running in the VM** after the tool gives up. `reset_sandbox` clears it.
- **Guests inside the Proxmox sandbox have no network** unless you set up a NAT bridge inside VM 204.
- **The weekly refresh rolls every sandbox back,** so nothing the model leaves behind survives past Sunday. The system prompt tells it so.
- **The model's explanations still need reading critically.** The sandbox makes its tested behaviour trustworthy; it doesn't make its reasoning about why something failed correct.

## Licence

MIT. See [LICENSE](LICENSE).
