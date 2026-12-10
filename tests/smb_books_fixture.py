"""An owned, loopback-only Samba 3 service; never edits system shares or users."""
import os
from pathlib import Path
import pwd
import secrets
import shutil
import signal
import socket
import subprocess
import tempfile
import time


class SmbBooksServer:
    def __init__(self, root, *, smb2_only=False, follow_links=True):
        self.root = Path(root)
        self.share = self.root / "share"
        self.process = self.log = None
        self.runtime = None
        self.port = None
        self.smb2_only = smb2_only
        self.follow_links = follow_links

    def __enter__(self):
        from spnego._ntlm_raw.crypto import md4
        binary = os.environ.get("WR_SAMBA_BINARY") or shutil.which("samba-dot-org-smbd") or shutil.which("smbd")
        if binary is None or not Path(binary).is_file() or Path(binary) == Path("/usr/sbin/smbd"):
            raise RuntimeError("A separate Samba binary is required; macOS system sharing is not used")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.share.mkdir(exist_ok=True)
        # Unix RPC socket paths have a small platform limit. Keep runtime paths
        # short even when pytest's fixture directory has a long test name.
        self.runtime = tempfile.TemporaryDirectory(prefix="wn4-smb-", dir="/tmp")
        runtime = Path(self.runtime.name)
        for name in ("private", "state", "lock", "cache", "pid", "rpc"):
            (runtime / name).mkdir()
        self.user = pwd.getpwuid(os.getuid()).pw_name
        self.password = secrets.token_urlsafe(24)
        passwd = runtime / "private" / "smbpasswd"
        passwd.write_text(f"{self.user}:{os.getuid()}:XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX:"
                          f"{md4(self.password.encode('utf-16-le')).hex().upper()}:"
                          f"[U          ]:LCT-{int(time.time()):08X}:\n")
        passwd.chmod(0o600)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        # Exercise both namespaces: Samba can hide local symlinks by resolving
        # them itself, or deny them in share policy. Clients cannot distinguish
        # the former from an ordinary server-provided file.
        config = f"""[global]
server role = standalone server
workgroup = WORKGROUP
netbios name = WN4SMBQA
interfaces = 127.0.0.1
bind interfaces only = yes
smb ports = {self.port}
server min protocol = {'SMB2_02' if self.smb2_only else 'SMB3_00'}
server max protocol = {'SMB2_10' if self.smb2_only else 'SMB3_11'}
server smb encrypt = {'off' if self.smb2_only else 'required'}
server signing = mandatory
passdb backend = smbpasswd:{passwd}
private dir = {runtime}/private
lock directory = {runtime}/lock
state directory = {runtime}/state
cache directory = {runtime}/cache
pid directory = {runtime}/pid
ncalrpc dir = {runtime}/rpc
log file = {self.root}/log.smbd
load printers = no
disable spoolss = yes
printing = bsd
unix extensions = no
allow insecure wide links = {'yes' if self.follow_links else 'no'}
[books]
path = {self.share}
read only = yes
valid users = {self.user}
follow symlinks = {'yes' if self.follow_links else 'no'}
wide links = {'yes' if self.follow_links else 'no'}
"""
        conf = self.root / "smb.conf"
        conf.write_text(config)
        self.log = (self.root / "process.log").open("wb")
        self.process = subprocess.Popen([binary, "--foreground", "--no-process-group", "--debug-stdout",
                                         "--configfile", str(conf)], stdout=self.log, stderr=self.log,
                                        start_new_session=True)
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    details = (self.root / "log.smbd").read_text() if (self.root / "log.smbd").is_file() else ""
                    raise RuntimeError("Owned Samba exited: " + (self.root / "process.log").read_text() + details[-2000:])
                try:
                    with socket.create_connection(("127.0.0.1", self.port), timeout=.2):
                        return self
                except OSError:
                    time.sleep(.05)
            raise RuntimeError("Owned Samba did not open its loopback port")
        except BaseException:
            self.close()
            raise

    def connection(self, path=""):
        return {"kind": "smb", "name": "海岸共享", "url": f"smb://127.0.0.1:{self.port}/books/" + path,
                "username": self.user, "password": self.password}

    def close(self):
        if self.process is not None:
            # All descendants belong to this dedicated process group.
            for sig in (signal.SIGCONT, signal.SIGTERM):
                try:
                    os.killpg(self.process.pid, sig)
                except ProcessLookupError:
                    pass
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait(timeout=5)
            self.process = None
        if self.log is not None:
            self.log.close()
        if self.runtime is not None:
            self.runtime.cleanup()

    def __exit__(self, *exc):
        self.close()
