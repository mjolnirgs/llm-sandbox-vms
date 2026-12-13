"""
title: Sandbox VMs
author: mjolnirgs
author_url: https://github.com/mjolnirgs/llm-sandbox-vms
license: MIT
version: 1.0.0
description: Run commands and write files in isolated test VMs (Rocky Linux 8, Rocky Linux 10, Ubuntu 24.04, Debian 13, Proxmox VE 9), and reset a VM to its clean snapshot.
"""

import asyncio
import json
import re
import shlex
import ssl
import time
from typing import Awaitable, Callable, Optional
from urllib.parse import quote

import aiohttp
from pydantic import BaseModel, Field

SANDBOXES = {
    "rocky8": {"vmid": 200, "ip": "10.99.0.200", "os": "Rocky Linux 8.10 (dnf 4, python 3.6 system)"},
    "rocky10": {"vmid": 201, "ip": "10.99.0.201", "os": "Rocky Linux 10 (dnf 4, python 3.12 system)"},
    "ubuntu2404": {"vmid": 202, "ip": "10.99.0.202", "os": "Ubuntu 24.04 LTS (apt)"},
    "debian13": {"vmid": 203, "ip": "10.99.0.203", "os": "Debian 13 trixie (apt)"},
    "pve": {"vmid": 204, "ip": "10.99.0.204", "os": "Proxmox VE 9 on Debian 13 (nested virtualisation; use sudo for qm, pct, pvesh, pveum)"},
}

ALIASES = {
    "rocky-8": "rocky8", "rocky 8": "rocky8", "rhel8": "rocky8", "el8": "rocky8",
    "rocky-10": "rocky10", "rocky 10": "rocky10", "rhel10": "rocky10", "el10": "rocky10",
    "ubuntu": "ubuntu2404", "ubuntu24": "ubuntu2404", "ubuntu-24.04": "ubuntu2404", "noble": "ubuntu2404",
    "debian": "debian13", "debian-13": "debian13", "trixie": "debian13",
    "proxmox": "pve", "pve9": "pve", "proxmox9": "pve", "sbx-pve": "pve",
}


def _resolve(name: str) -> str:
    key = (name or "").strip().lower()
    key = ALIASES.get(key, key)
    if key not in SANDBOXES:
        raise ValueError(
            f"unknown sandbox '{name}'. Valid names: {', '.join(SANDBOXES)}"
        )
    return key


class Tools:
    class Valves(BaseModel):
        pve_url: str = Field(
            default="https://pve.example.lan:8006",
            description="Proxmox API base URL (must match the certificate name)",
        )
        pve_node: str = Field(default="pve", description="Proxmox node name of the host running the sandboxes")
        pve_token_id: str = Field(
            default="sandbox-ctl@pve!owui", description="API token ID"
        )
        pve_token_secret: str = Field(default="", description="API token secret")
        pve_ca_file: str = Field(
            default="/root/.ssh/pve-root-ca.pem",
            description="CA certificate used to verify the Proxmox API",
        )
        ssh_key: str = Field(default="/root/.ssh/sandbox_ed25519")
        ssh_user: str = Field(default="sandbox")
        snapshot_name: str = Field(default="clean")
        default_timeout: int = Field(default=300, description="seconds")
        max_timeout: int = Field(default=1800, description="seconds")
        max_output_chars: int = Field(default=12000)

    def __init__(self):
        self.valves = self.Valves()

    # ---------- helpers ----------

    async def _emit(self, emitter, text: str, done: bool = False):
        if emitter:
            await emitter(
                {"type": "status", "data": {"description": text, "done": done}}
            )

    def _trim(self, text: str) -> str:
        limit = self.valves.max_output_chars
        if len(text) <= limit:
            return text
        half = limit // 2
        cut = len(text) - limit
        return text[:half] + f"\n... [{cut} characters cut] ...\n" + text[-half:]

    async def _ssh(self, ip: str, remote_cmd: str, stdin_data: bytes, timeout: int):
        args = [
            "ssh",
            "-i", self.valves.ssh_key,
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=15",
            f"{self.valves.ssh_user}@{ip}",
            remote_cmd,
        ]
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(stdin_data), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return None, "", f"timed out after {timeout} s (the SSH session was closed)"
        return (
            proc.returncode,
            out.decode(errors="replace"),
            err.decode(errors="replace"),
        )

    def _session(self) -> aiohttp.ClientSession:
        ctx = ssl.create_default_context(cafile=self.valves.pve_ca_file)
        headers = {
            "Authorization": f"PVEAPIToken={self.valves.pve_token_id}={self.valves.pve_token_secret}"
        }
        return aiohttp.ClientSession(
            headers=headers,
            connector=aiohttp.TCPConnector(ssl=ctx),
            timeout=aiohttp.ClientTimeout(total=30),
        )

    async def _api(self, session, method: str, path: str, data: Optional[dict] = None):
        url = f"{self.valves.pve_url.rstrip('/')}/api2/json{path}"
        async with session.request(method, url, data=data) as r:
            body = await r.text()
            if r.status >= 400:
                raise RuntimeError(f"Proxmox API {method} {path} returned {r.status}: {body[:300]}")
            return json.loads(body).get("data")

    async def _wait_task(self, session, upid: str, timeout: int = 300):
        node = self.valves.pve_node
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            st = await self._api(
                session, "GET", f"/nodes/{node}/tasks/{quote(upid, safe='')}/status"
            )
            if st.get("status") == "stopped":
                if st.get("exitstatus") != "OK":
                    raise RuntimeError(f"Proxmox task failed: {st.get('exitstatus')}")
                return
            await asyncio.sleep(2)
        raise RuntimeError(f"Proxmox task did not finish within {timeout} s")

    # ---------- tools ----------

    async def list_sandboxes(
        self, __event_emitter__: Callable[[dict], Awaitable[None]] = None
    ) -> str:
        """
        List the available sandbox VMs, their operating systems and whether they are running.
        Use this to choose the sandbox that matches the OS a script or command is meant for.
        """
        lines = []
        statuses = {}
        try:
            async with self._session() as s:
                for name, sb in SANDBOXES.items():
                    st = await self._api(
                        s, "GET", f"/nodes/{self.valves.pve_node}/qemu/{sb['vmid']}/status/current"
                    )
                    statuses[name] = st.get("status", "unknown")
        except Exception as e:
            lines.append(f"(could not read VM status from Proxmox: {e})")
        for name, sb in SANDBOXES.items():
            lines.append(f"{name}: {sb['os']}, status {statuses.get(name, 'unknown')}")
        lines.append(
            "Commands run as user 'sandbox' with passwordless sudo. The sandboxes have internet "
            "access for package installs but cannot reach the local network or each other. "
            "Use reset_sandbox to return a VM to its clean state."
        )
        return "\n".join(lines)

    async def run_in_sandbox(
        self,
        sandbox: str,
        command: str,
        timeout_seconds: int = 300,
        __event_emitter__: Callable[[dict], Awaitable[None]] = None,
    ) -> str:
        """
        Run a shell command or a multi-line bash script in a sandbox VM and return its exit code, stdout and stderr.
        Use this to test scripts, check command options, read man pages (man -P cat <page>) or inspect the real behaviour of a tool on a specific OS before recommending it.
        Commands run as the unprivileged user 'sandbox'; prefix with sudo for anything that needs root (package installs, systemd, files under /etc or /root).
        The script is fed to 'bash -s', so heredocs, pipes and multiple lines work without extra quoting.
        Nothing here affects real systems. If a test leaves the VM broken, call reset_sandbox.
        :param sandbox: one of rocky8, rocky10, ubuntu2404, debian13, pve
        :param command: the command or bash script to run
        :param timeout_seconds: maximum run time in seconds (default 300, maximum 1800)
        """
        try:
            name = _resolve(sandbox)
        except ValueError as e:
            return str(e)
        sb = SANDBOXES[name]
        timeout = max(5, min(int(timeout_seconds or self.valves.default_timeout), self.valves.max_timeout))
        await self._emit(__event_emitter__, f"Running in {name}...")
        rc, out, err = await self._ssh(sb["ip"], "bash -s", command.encode(), timeout)
        await self._emit(__event_emitter__, f"Finished in {name} (exit {rc})", done=True)
        return (
            f"sandbox: {name} ({sb['os']})\n"
            f"exit_code: {rc if rc is not None else 'timeout'}\n"
            f"--- stdout ---\n{self._trim(out)}\n"
            f"--- stderr ---\n{self._trim(err)}"
        )

    async def write_file_in_sandbox(
        self,
        sandbox: str,
        path: str,
        content: str,
        mode: str = "0644",
        as_root: bool = False,
        __event_emitter__: Callable[[dict], Awaitable[None]] = None,
    ) -> str:
        """
        Write a file into a sandbox VM exactly as given (no shell quoting problems), creating parent directories.
        Use this to place a script or config file, then run_in_sandbox to execute or test it (for example bash -n, shellcheck, systemd-analyze verify).
        :param sandbox: one of rocky8, rocky10, ubuntu2404, debian13, pve
        :param path: absolute path of the file in the VM, for example /home/sandbox/update.sh or /etc/systemd/system/update.service
        :param content: the full file content
        :param mode: octal permissions, for example 0644 or 0755
        :param as_root: true to write as root (needed for /etc, /usr, /root and similar)
        """
        try:
            name = _resolve(sandbox)
        except ValueError as e:
            return str(e)
        if not path.startswith("/"):
            return "path must be absolute"
        if not re.fullmatch(r"[0-7]{3,4}", mode or ""):
            return "mode must be octal, for example 0644 or 0755"
        sb = SANDBOXES[name]
        p = shlex.quote(path)
        d = shlex.quote(path.rsplit("/", 1)[0] or "/")
        sudo = "sudo " if as_root else ""
        remote = (
            f"{sudo}mkdir -p {d} && {sudo}tee {p} >/dev/null && "
            f"{sudo}chmod {mode} {p} && ls -l {p} && sha256sum {p}"
        )
        if as_root:
            remote = (
                f"{sudo}mkdir -p {d} && {sudo}tee {p} >/dev/null && "
                f"{sudo}chmod {mode} {p} && sudo ls -l {p} && sudo sha256sum {p}"
            )
        await self._emit(__event_emitter__, f"Writing {path} in {name}...")
        rc, out, err = await self._ssh(sb["ip"], remote, content.encode(), 60)
        await self._emit(__event_emitter__, f"Wrote {path} in {name}", done=True)
        return f"sandbox: {name}\nexit_code: {rc}\n{out}{err}"

    async def reset_sandbox(
        self,
        sandbox: str,
        __event_emitter__: Callable[[dict], Awaitable[None]] = None,
    ) -> str:
        """
        Roll a sandbox VM back to its clean snapshot and start it again. Everything changed since the snapshot is lost.
        Use this before a test that needs a fresh system, or after a test broke the VM. Takes about a minute.
        :param sandbox: one of rocky8, rocky10, ubuntu2404, debian13, pve
        """
        try:
            name = _resolve(sandbox)
        except ValueError as e:
            return str(e)
        sb = SANDBOXES[name]
        node = self.valves.pve_node
        base = f"/nodes/{node}/qemu/{sb['vmid']}"
        try:
            async with self._session() as s:
                st = await self._api(s, "GET", f"{base}/status/current")
                if st.get("status") == "running":
                    await self._emit(__event_emitter__, f"Stopping {name}...")
                    await self._wait_task(s, await self._api(s, "POST", f"{base}/status/stop"))
                await self._emit(__event_emitter__, f"Rolling {name} back to '{self.valves.snapshot_name}'...")
                await self._wait_task(
                    s, await self._api(s, "POST", f"{base}/snapshot/{self.valves.snapshot_name}/rollback")
                )
                await self._emit(__event_emitter__, f"Starting {name}...")
                await self._wait_task(s, await self._api(s, "POST", f"{base}/status/start"))
        except Exception as e:
            await self._emit(__event_emitter__, f"Reset of {name} failed", done=True)
            return f"reset of {name} failed: {e}"
        await self._emit(__event_emitter__, f"Waiting for {name} to accept SSH...")
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            rc, _, _ = await self._ssh(sb["ip"], "true", b"", 15)
            if rc == 0:
                await self._emit(__event_emitter__, f"{name} is clean and ready", done=True)
                return f"{name} was rolled back to snapshot '{self.valves.snapshot_name}' and is ready."
            await asyncio.sleep(5)
        await self._emit(__event_emitter__, f"{name} did not come back", done=True)
        return f"{name} was rolled back and started, but SSH did not answer within 180 s."
