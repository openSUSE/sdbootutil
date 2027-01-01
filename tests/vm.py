# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A throwaway VM for the integration tests: qemu with KVM, OVMF and a
# swtpm on the host.  The host talks to it over vsock: systemd sends
# its boot messages there, and ssh goes through socat.  The serial
# console is read to see a passphrase prompt, and written to answer it.

import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import tempfile
import threading
import time

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASSWORD = "linux"
# The LUKS2 device of the root, as a quoted word for the guest shell
ROOT = '"$(cryptsetup status "$(findmnt -nvo SOURCE /)" | sed -n "s/^ *device: *//p")"'

APPLIANCES = "https://download.opensuse.org/tumbleweed/appliances/"
IMAGES = {
    "tw-sdboot": APPLIANCES + "openSUSE-Tumbleweed-Minimal-VM.x86_64-kvm-and-xen-sdboot.qcow2",
    "tw-grub-bls": APPLIANCES + "openSUSE-Tumbleweed-Minimal-VM.x86_64-kvm-and-xen-grub-bls.qcow2",
    "microos-sdboot": APPLIANCES + "openSUSE-MicroOS.x86_64-kvm-and-xen-sdboot.qcow2",
    "microos-grub-bls": APPLIANCES + "openSUSE-MicroOS.x86_64-kvm-and-xen-grub-bls.qcow2",
}

CONTAINER = "registry.opensuse.org/opensuse/tumbleweed"

# OVMF code, vars and SMM, of openSUSE or of Debian and Ubuntu.  The
# Secure Boot vars have the keys of Microsoft
FIRMWARE = {
    False: [("/usr/share/qemu/ovmf-x86_64-4m-code.bin", "/usr/share/qemu/ovmf-x86_64-4m-vars.bin", "off"),
            ("/usr/share/OVMF/OVMF_CODE_4M.secboot.fd", "/usr/share/OVMF/OVMF_VARS_4M.fd", "on")],
    True: [("/usr/share/qemu/ovmf-x86_64-smm-ms-code.bin", "/usr/share/qemu/ovmf-x86_64-smm-ms-vars.bin", "on"),
           ("/usr/share/OVMF/OVMF_CODE_4M.secboot.fd", "/usr/share/OVMF/OVMF_VARS_4M.ms.fd", "on")],
}

# An XBOOTLDR partition in the space added at the end of the disk, with
# the kernels and the entries of the ESP.  It stops combustion on error:
# else the rest writes the entries to the ESP.  Not a subshell: set -e
# does nothing on the left of ||
XBOOTLDR = r"""# TEST ONLY: XBOOTLDR on /boot, the ESP on /boot/efi
bash -ec "$(cat <<'XBOOTLDR'
token="$(cat /etc/kernel/entry-token)"
disk="/dev/$(lsblk -no PKNAME "$(findmnt -nvo SOURCE /)")"
sfdisk --relocate gpt-bak-std "$disk"
mkdir -p /run/xbootldr.d
cat > /run/xbootldr.d/50-xbootldr.conf <<EOF
[Partition]
Type=xbootldr
Label=p.xbootldr
Format=vfat
SizeMinBytes=512M
SizeMaxBytes=512M
MountPoint=/boot
MakeDirectories=/efi
CopyFiles=/boot/efi/$token:/$token
CopyFiles=/boot/efi/loader/entries:/loader/entries
EOF
systemd-repart --dry-run=no --definitions=/run/xbootldr.d --append-fstab=auto --generate-fstab=/etc/fstab "$disk"
# The by-uuid link for the fstab line.  In the chroot of combustion,
# udevadm settle does nothing
uuid="$(findmnt --fstab -no SOURCE /boot)"
for _ in $(seq 100); do [ -e "/dev/disk/by-uuid/${uuid#UUID=}" ] && break; sleep 0.1; done
rm -rf "/boot/efi/$token" /boot/efi/loader/entries
umount /boot/efi
mount /boot
mount /boot/efi
XBOOTLDR
)" || exit 1
"""

# A LUKS2 disk with the password of the root.  No x-initrd.attach: it
# opens after the initrd.  sdbootutil-enroll enrolls it with the root
DATA_DISK = r"""# TEST ONLY: a data disk, opened after the initrd
data=
for d in /sys/block/vd*; do [ "$(cat "$d/serial" 2> /dev/null)" != data ] || data="/dev/${d##*/}"; done
[ -n "$data" ] || exit 1
printf '%s' "$PASSWORD" | cryptsetup luksFormat -q --pbkdf pbkdf2 --pbkdf-force-iterations 1000 "$data" - || exit 1
echo "data UUID=$(cryptsetup luksUUID "$data") none" >> /etc/crypttab
"""

# Ext4 file systems below /var and /home, in the fstab.  The chroot of a
# new snapshot binds them separately (issue 597).  Combustion may not
# mount /var
NESTED = r"""# TEST ONLY: mounts below other mounts
umount_var=
mountpoint -q /var || { mount /var && umount_var=1; }
for img in /var/lib/integration-nested.img /var/lib/integration-nested-home.img; do
	truncate -s 16M "$img" && mkfs.ext4 -q "$img" || exit 1
done
[ -z "$umount_var" ] || umount /var
echo "/var/lib/integration-nested.img /var/lib/integration-nested ext4 loop 0 0" >> /etc/fstab
echo "/var/lib/integration-nested-home.img /home/integration-nested ext4 loop 0 0" >> /etc/fstab
"""

# zypp sends every download to the geoip mirror, even a very slow one.
# Without it, download.opensuse.org picks a mirror for each file, and a
# transfer slower than 100 KB/s for 60 s fails
ZYPP = r"""mkdir -p /etc/zypp/zypp.conf.d
printf '[main]\ndownload.use_geoip_mirror = false\ndownload.min_download_speed = 102400\n' \
	> /etc/zypp/zypp.conf.d/90-integration.conf
"""

OBS = "https://download.opensuse.org/repositories/home:/aplanas:/branches:/Base:/System"

# The first boot to reuse (tests/integration-vm --cache), or None
CACHE = None


def uki_stack(uki, select=True):
    """The shell for combustion that installs what UKI="yes" or "local"
    needs, and selects it.  Change it when systemd 263 and the UKI
    packages are in Factory: until then they come from OBS."""
    # sdbootutil signs the addons in both modes, and shim needs mokutil
    pkgs = ("systemd systemd-boot systemd-ukify udev libsystemd0 libudev1"
            " suse-module-tools suse-module-tools-scriptlets libzypp binutils openssl mokutil")
    repos = f"zypper -n ar -p 90 {OBS}/openSUSE_Tumbleweed/ obs-base\n"
    if uki == "yes":
        repos += f"zypper -n ar -p 90 {OBS}:/uki/openSUSE_Tumbleweed/ obs-uki\n"
        pkgs += " kernel-default-uki-virt tpm2-pcr-public-key"
    return f'# TEST ONLY: UKI="{uki}", with the packages of OBS\n{repos}' + install(pkgs) + \
        (select_uki(uki) if select else "")


def install(pkgs):
    """The shell for combustion that installs PKGS.  first_boot reads
    the failure."""
    return f"""zypper -n --gpg-auto-import-keys in --no-recommends --allow-vendor-change {pkgs} \\
	>> /etc/integration-packages.log 2>&1 || cp /etc/integration-packages.log /etc/integration-packages.failed
"""


def select_uki(uki):
    return f"""sed -i '/^UKI=/d' /etc/sysconfig/bootloader
echo 'UKI="{uki}"' >> /etc/sysconfig/bootloader
"""


# Builds the RPMs of the working tree, with the version in $VERSION
BUILD = r"""
set -e
""" + ZYPP + r"""zypper -n --gpg-auto-import-keys in --no-recommends rpm-build tar > /dev/null
d="sdbootutil-$VERSION"
mkdir -p /root/rpmbuild/SOURCES "/root/$d"
tar -C /src --exclude=./.git --exclude='./id_detc*' -c . | tar -C "/root/$d" -x
sed -i "s/^Version:.*/Version:        $VERSION/" "/root/$d/sdbootutil.spec"
tar -C /root -cf "/root/rpmbuild/SOURCES/$d.tar" "$d"
mapfile -t deps < <(rpmspec -q --buildrequires "/root/$d/sdbootutil.spec")
zypper -n in --no-recommends "${deps[@]}" > /dev/null
rpmbuild -bb --nocheck --define "_topdir /root/rpmbuild" "/root/$d/sdbootutil.spec" > /out/rpmbuild.log 2>&1
cp /root/rpmbuild/RPMS/noarch/*.rpm /out/
# The owner of the host directory, also for a rootless podman
chown -R --reference=/out /out
"""


def build_rpms(out):
    """Build the RPMs of the working tree into out.  Returns the version."""
    engine = shutil.which("podman") or shutil.which("docker")
    version = time.strftime("9999.%Y%m%d%H%M%S")
    os.makedirs(out, exist_ok=True)
    subprocess.run([engine, "run", "--rm", "--security-opt", "label=disable",
                    "-v", f"{TOP}:/src:ro", "-v", f"{out}:/out",
                    "-e", f"VERSION={version}",
                    CONTAINER, "bash", "-c", BUILD], check=True)
    return version


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Failure(Exception):
    pass


class Infra(Failure):
    """A failure of the test setup, not of the code under test."""


class VM:
    def __init__(self, image, rpms=None, secure_boot=False, xbootldr=False, uki=None, fido2=False, pcr_banks=None):
        self.image = image
        self.rpms = rpms
        self.secure_boot = secure_boot
        self.xbootldr = xbootldr
        self.uki = uki
        self.fido2 = fido2
        self.pcr_banks = pcr_banks
        # False: the UKI packages are there, a scenario selects them later
        self.uki_first_boot = True
        # For a scenario: a LUKS2 disk that opens after the initrd
        self.data_disk = False
        # For a scenario: packages and shell for combustion, and files
        # next to its script
        self.packages = []
        self.snippet = ""
        self.files = {}
        # The one-shot entry of the last reboot
        self.oneshot = ""
        self.avc = 0
        # For the timing table (tests/timing-summary): the seconds of each
        # boot after first_boot, and when first_boot ended
        self.boots = []
        self.ready = None
        # The files of /run/issue.d after the first boot (the recovery
        # key), for a VM from the cache
        self.issue = {}
        # What the console types at a prompt
        self.password = PASSWORD
        self.work = tempfile.mkdtemp(prefix="integration.", dir="/var/tmp")
        self.cid = 3 + os.getpid() % 100000 * 10
        self.messages = []
        self.prompts = []
        self.console_bytes = 0
        self.slow = False
        self.boot_log = 0
        self.qemu = None
        self.serial = None
        self.serial_log = open(f"{self.work}/serial.log", "ab")
        self.lock = threading.Condition()

    # The combustion script, with the test part before its last line.
    # The image boots with console=tty0 last: a passphrase prompt would
    # only go to the VGA console.  The network is for the packages, and
    # for a new dependency of the built RPMs
    def combustion(self, script, version):
        script = script.replace("# combustion: prepare", "# combustion: prepare network", 1)
        lines = script.rstrip("\n").split("\n")
        block = (XBOOTLDR if self.xbootldr else "") + (DATA_DISK if self.data_disk else "") + NESTED + ZYPP + f"""# TEST ONLY: the package under test, ssh over vsock, the serial console
# The built subpackages that the image has
sel=()
for f in rpms/*.rpm; do
	n="$(rpm -qp --qf '%{{NAME}}' "$f")"
	if rpm -q --quiet "$n"; then
		sel+=("$f")
	else
		echo "TEST: not installed: $n"
	fi
done
# zypper when the image misses a dependency.  A mirror without the
# dependency is not a failure of the package
rpm -U "${{sel[@]}}" > /etc/integration-rpm.log 2>&1 ||
	zypper -n --gpg-auto-import-keys in --no-recommends --allow-unsigned-rpm "${{sel[@]}}" \\
		>> /etc/integration-rpm.log 2>&1 || {{
	failed=rpm
	! grep -q -e 'The requested URL returned error' -e 'Failed to retrieve new repository metadata' \\
		/etc/integration-rpm.log || failed=packages
	cp /etc/integration-rpm.log "/etc/integration-$failed.failed"
}}
# A renamed subpackage leaves an old one of the image
old="$(rpm -qa --qf '%{{NAME}} %{{VERSION}} %{{SOURCERPM}}\n' | while read -r n v s; do
	[[ "$s" != sdbootutil-[0-9]* || "$v" = {version} ]] || echo "$n-$v"; done)"
[ -z "$old" ] || [ "${{failed:-}}" = packages ] || \\
	echo "From the image, not from the tree (renamed?): $old" >> /etc/integration-rpm.failed
cat > /etc/systemd/system/sshd-vsock.socket <<'EOF'
[Socket]
ListenStream=vsock::22
Accept=yes
[Install]
WantedBy=sockets.target
EOF
cat > /etc/systemd/system/sshd-vsock@.service <<'EOF'
[Service]
ExecStartPre=/usr/bin/ssh-keygen -A
ExecStart=-/usr/sbin/sshd -i
StandardInput=socket
EOF
systemctl enable sshd-vsock.socket
sed -i -e 's/ *console=[^ ]*//g' -e 's/$/ console=tty0 console=ttyS0,115200/' /etc/kernel/cmdline
""" + (uki_stack(self.uki, self.uki_first_boot) if self.uki else "") + \
            (install(" ".join(self.packages)) if self.packages else "") + self.snippet + "restorecon -R /etc 2> /dev/null || :"
        return "\n".join(lines[:-1] + [block] + lines[-1:]) + "\n"

    def create(self, script):
        w = self.work
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", os.path.realpath(self.image),
                        "-F", "qcow2", f"{w}/disk.qcow2"], check=True)
        if self.xbootldr:
            subprocess.run(["qemu-img", "resize", "-q", f"{w}/disk.qcow2", "+1G"], check=True)
        if self.data_disk:
            subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", f"{w}/data.qcow2", "64M"], check=True)
        self.ovmf, vars_, self.smm = next(f for f in FIRMWARE[self.secure_boot] if os.path.exists(f[1]))
        shutil.copy(vars_, f"{w}/vars.fd")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", f"{w}/id"], check=True)

        conf = f"{w}/config/combustion"
        if self.rpms:
            shutil.copytree(self.rpms, f"{conf}/rpms")
            version = next(re.match(r"sdbootutil-(\d[^-]*)-", f).group(1)
                           for f in os.listdir(f"{conf}/rpms") if re.match(r"sdbootutil-\d", f))
        else:
            log("building the RPMs")
            version = build_rpms(f"{conf}/rpms")
        if os.path.exists(f"{conf}/rpms/rpmbuild.log"):
            os.remove(f"{conf}/rpms/rpmbuild.log")
        for name, content in self.files.items():
            with open(f"{conf}/{name}", "w") as f:
                f.write(content)
        with open(f"{conf}/script", "w") as f:
            f.write(self.combustion(script, version))
        os.chmod(f"{conf}/script", 0o755)
        mkiso = shutil.which("mkisofs") or shutil.which("genisoimage")
        # Without -R, "-" becomes "_" in the file names
        subprocess.run([mkiso, "-quiet", "-R", "-o", f"{w}/combustion.iso", "-V", "combustion", f"{w}/config"],
                       check=True)

    def recipe(self):
        """The name of the first boot in CACHE: the image, the options and
        the combustion files.  Of the RPMs only the names: they have the
        build time"""
        h = hashlib.sha256(repr((os.path.basename(self.image), os.path.getsize(self.image), self.secure_boot,
                                 self.xbootldr, self.data_disk, self.pcr_banks)).encode())
        for root, _, files in sorted(os.walk(f"{self.work}/config")):
            for n in sorted(files):
                h.update(n.encode())
                if not n.endswith(".rpm"):
                    h.update(open(os.path.join(root, n), "rb").read())
        return f"{CACHE}/{h.hexdigest()[:16]}"

    def save(self, path):
        """Copy the VM, powered off, into path.  Another VM can already
        have saved it"""
        tmp = tempfile.mkdtemp(prefix=".", dir=CACHE)
        for f in ("disk.qcow2", "data.qcow2", "vars.fd", "id", "id.pub", "combustion.iso"):
            if os.path.exists(f"{self.work}/{f}"):
                shutil.copy(f"{self.work}/{f}", tmp)
        shutil.copytree(f"{self.work}/tpm", f"{tmp}/tpm")
        with open(f"{tmp}/issue.json", "w") as f:
            json.dump(self.issue, f)
        try:
            os.rename(tmp, path)
        except OSError:
            shutil.rmtree(tmp)
        # tests/integration-vm starts the other scenarios on this line
        log(f"first boot: saved in {path}")

    def restore(self, path):
        """Start from the VM in path.  The disks are overlays of its disks"""
        w = self.work
        for f in ("disk.qcow2", "data.qcow2"):
            if os.path.exists(f"{path}/{f}"):
                os.remove(f"{w}/{f}")
                subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", f"{path}/{f}", "-F", "qcow2",
                                f"{w}/{f}"], check=True)
        for f in ("vars.fd", "id", "id.pub", "combustion.iso"):
            shutil.copy(f"{path}/{f}", w)
        shutil.copytree(f"{path}/tpm", f"{w}/tpm")
        with open(f"{path}/issue.json") as f:
            self.issue = json.load(f)
        self.swtpm()
        self.start()

    def new_tpm(self):
        """A TPM2 state never used: no keys, no NV index."""
        shutil.rmtree(f"{self.work}/tpm", ignore_errors=True)
        os.makedirs(f"{self.work}/tpm")
        if self.pcr_banks:
            subprocess.run(["swtpm_setup", "--tpm2", "--tpmstate", f"{self.work}/tpm", "--pcr-banks",
                            self.pcr_banks], check=True, capture_output=True)

    # --terminate: it ends with qemu
    def swtpm(self):
        subprocess.run(["swtpm", "socket", "--tpm2", "--tpmstate", f"dir={self.work}/tpm",
                        "--ctrl", f"type=unixio,path={self.work}/tpm.sock", "--terminate", "--daemon"], check=True)

    def _listen(self, s):
        while True:
            c, _ = s.accept()
            data = b""
            while chunk := c.recv(4096):
                data += chunk
            c.close()
            with self.lock:
                self.messages.append(data.decode(errors="replace"))
                self.lock.notify_all()

    # A passphrase prompt is answered, so the boot ends and the logs
    # can be collected.  It is counted: the caller decides if it is wrong
    def _console(self):
        # The socket file can exist before qemu listens on it
        while True:
            try:
                self.serial = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.serial.connect(f"{self.work}/serial.sock")
                break
            except OSError:
                if self.qemu.poll() is not None:
                    return
                time.sleep(0.1)
        tail = b""
        while data := self.serial.recv(4096):
            self.console_bytes += len(data)
            self.serial_log.write(data)
            self.serial_log.flush()
            tail = (tail + data)[-512:]
            # "Please enter passphrase for disk root:", "Please enter TPM2
            # PIN: (press TAB for no echo)"
            m = re.search(rb"Please enter [^\n:]*(passphrase|PIN|password)[^\n:]*:", tail)
            if m:
                prompt = m.group(0).decode(errors="replace").strip()
                with self.lock:
                    self.prompts.append(prompt)
                log(f"console: '{prompt}', typing it")
                self.serial.sendall(self.password.encode() + b"\r")
                tail = b""

    def _debugcon(self):
        while True:
            try:
                d = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                d.connect(f"{self.work}/debugcon.sock")
                break
            except OSError:
                if self.qemu.poll() is not None:
                    return
                time.sleep(0.05)
        with open(f"{self.work}/ovmf.log", "w") as f:
            for line in d.makefile("rb"):
                f.write(f"{time.monotonic() - self.started:8.2f} {line.decode(errors='replace')}")
                f.flush()

    def start(self):
        w = self.work
        s = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
        s.bind((socket.VMADDR_CID_ANY, socket.VMADDR_PORT_ANY))
        s.listen()
        port = s.getsockname()[1]
        threading.Thread(target=self._listen, args=(s,), daemon=True).start()
        key = base64.b64encode(open(f"{w}/id.pub", "rb").read()).decode()
        self.qemu = subprocess.Popen([
            "qemu-system-x86_64", "-machine", f"q35,smm={self.smm}",
            "-global", f"driver=cfi.pflash01,property=secure,value={self.smm}",
            "-accel", "kvm", "-cpu", "host", "-m", "4096", "-smp", "2",
            "-drive", f"if=pflash,format=raw,readonly=on,file={self.ovmf}",
            "-drive", f"if=pflash,format=raw,file={w}/vars.fd",
            # The disk boots first.  A boot from the CD (combustion, not
            # bootable) fails with read errors, and then OVMF can find the
            # TPM in "Device Error" and stop measuring the boot
            "-drive", f"if=none,id=disk,format=qcow2,file={w}/disk.qcow2",
            "-device", "virtio-blk-pci,drive=disk,bootindex=1",
            "-drive", f"media=cdrom,format=raw,readonly=on,file={w}/combustion.iso",
            "-chardev", f"socket,id=tpm,path={w}/tpm.sock", "-tpmdev", "emulator,id=tpm,chardev=tpm",
            "-device", "tpm-crb,tpmdev=tpm",
            "-device", f"vhost-vsock-pci,guest-cid={self.cid}",
            "-smbios", f"type=11,value=io.systemd.credential:vmm.notify_socket=vsock-stream:2:{port}",
            "-smbios", f"type=11,value=io.systemd.credential.binary:ssh.authorized_keys.root={key}",
            "-chardev", f"socket,id=ser,path={w}/serial.sock,server=on,wait=off", "-serial", "chardev:ser",
            "-monitor", f"unix:{w}/monitor.sock,server=on,wait=off",
            # The log of OVMF, with the time of each line (_debugcon).
            # wait=on: qemu starts the VM after the harness connects
            "-chardev", f"socket,id=dbg,path={w}/debugcon.sock,server=on,wait=on",
            "-device", "isa-debugcon,iobase=0x402,chardev=dbg",
            # Outgoing only, for zypper.  ssh goes over vsock
            "-nic", "user,model=virtio-net-pci", "-display", "none",
        ] + (["-device", "qemu-xhci", "-device", f"canokey,id=canokey,file={w}/canokey"] if self.fido2 else [])
          + (["-drive", f"if=none,id=data,format=qcow2,file={w}/data.qcow2",
              "-device", "virtio-blk-pci,drive=data,serial=data"] if self.data_disk else []),
            stdout=open(f"{w}/qemu.log", "w"), stderr=subprocess.STDOUT)
        self.started = time.monotonic()
        threading.Thread(target=self._console, daemon=True).start()
        threading.Thread(target=self._debugcon, daemon=True).start()

    def wait_message(self, text, timeout):
        """Wait for a message of PID 1 that contains text."""
        end = time.monotonic() + timeout
        with self.lock:
            while not any(text in m for m in self.messages):
                left = end - time.monotonic()
                if left <= 0 or self.qemu.poll() is not None:
                    raise Failure(f"No '{text}' from the VM in {timeout} s")
                if self.console_bytes == 0 and not self.slow and time.monotonic() - self.started > 120:
                    self.slow = True
                    self.monitor(f"screendump {self.work}/screen.ppm")
                    with open(f"{self.work}/registers.txt", "w") as f:
                        f.write(self.monitor("info registers -a"))
                    log("warning: nothing on the serial console in 120 s, see ovmf.log")
                self.lock.wait(min(left, 1))

    def monitor(self, cmd):
        """Run a command of the qemu monitor, and return its output."""
        m = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        m.settimeout(10)
        out = b""
        try:
            m.connect(f"{self.work}/monitor.sock")
            m.sendall(cmd.encode() + b"\n")
            time.sleep(2)
            while chunk := m.recv(65536):
                out += chunk
        except OSError:
            pass
        m.close()
        return out.decode(errors="replace")

    def ssh_args(self):
        """The ssh command, without the remote command.  The calls share
        one connection: a handshake costs more than most commands.  A
        reboot ends it, and the next call makes a new one"""
        return ["ssh", "-q", "-i", f"{self.work}/id", "-o", "UserKnownHostsFile=/dev/null",
                "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
                "-o", "ControlMaster=auto", "-o", f"ControlPath={self.work}/ssh.ctl", "-o", "ControlPersist=60",
                "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3",
                "-o", f"ProxyCommand=socat - VSOCK-CONNECT:{self.cid}:22",
                "-o", "ProxyUseFdpass=no", f"root@vsock/{self.cid}"]

    def ssh(self, cmd, check=True, timeout=600, input=None):
        r = subprocess.run(self.ssh_args() + [cmd], capture_output=True, text=True, timeout=timeout, input=input)
        if check and r.returncode != 0:
            raise Failure(f"'{cmd}' failed ({r.returncode}): {r.stderr.strip()}")
        return r

    def wait_boot(self, timeout=900):
        """Wait for the end of the boot, and for ssh.  Returns the prompts typed."""
        prompts = len(self.prompts)
        start = time.monotonic()
        self.wait_message("READY=1", timeout)
        # qemu can lose the reply of swtpm to a TPM command (seen with
        # qemu 11.1.3).  OVMF then disables the TPM, and the boot is not
        # measured
        with open(f"{self.work}/ovmf.log", errors="replace") as f:
            f.seek(self.boot_log)
            if "Disable TPM" in f.read():
                raise Infra("OVMF disabled the TPM in this boot (Device Error), see ovmf.log")
        end = time.monotonic() + 120
        while self.ssh("true", check=False, timeout=30).returncode != 0:
            if time.monotonic() > end:
                raise Failure("No ssh after the boot")
            time.sleep(2)
        self.boots.append(time.monotonic() - start)
        return self.prompts[prompts:]

    def firmware_ran(self):
        """OVMF wrote its log in the last boot: not a kexec."""
        return os.path.getsize(f"{self.work}/ovmf.log") > self.boot_log

    def reboot(self, verb="reboot"):
        """systemctl VERB: reboot, kexec or soft-reboot.  Returns the
        prompts typed."""
        with self.lock:
            self.messages.clear()
        self.boot_log = os.path.getsize(f"{self.work}/ovmf.log")
        self.oneshot = efivar(self, "LoaderEntryOneShot")
        self.ssh(f"systemctl {verb}", check=False)
        # A soft-reboot does not run systemd-shutdown, that sends it
        if verb != "soft-reboot":
            self.wait_message(f"X_SYSTEMD_SHUTDOWN={verb}", 120)
            with self.lock:
                self.messages.clear()
        return self.wait_boot()

    def power_cycle(self, reset_nvram=False, reset_tpm=False, vars_args=(), save=None):
        """Power off and on.  reset_nvram: the EFI variables of a new VM,
        with the same Secure Boot keys.  reset_tpm: a new TPM2.
        vars_args: a change of the EFI variables (virt-fw-vars).  save:
        where to copy the VM while it is off.  Returns the prompts typed."""
        self.oneshot = efivar(self, "LoaderEntryOneShot")
        self.ssh("systemctl poweroff", check=False)
        try:
            self.qemu.wait(120)
        except subprocess.TimeoutExpired:
            raise Failure("the VM did not power off in 120 s")
        if save:
            self.save(save)
        if reset_nvram:
            shutil.copy(next(f[1] for f in FIRMWARE[self.secure_boot] if f[0] == self.ovmf), f"{self.work}/vars.fd")
        if vars_args:
            subprocess.run(["virt-fw-vars", "-i", f"{self.work}/vars.fd", "-o", f"{self.work}/vars.fd",
                            *vars_args], check=True, capture_output=True)
        if reset_tpm:
            self.new_tpm()
        self.swtpm()
        with self.lock:
            self.messages.clear()
        # start() writes a new ovmf.log
        self.boot_log = 0
        self.start()
        return self.wait_boot()

    def collect(self, dest):
        """Copy the logs of the VM into dest.  Never fails."""
        os.makedirs(dest, exist_ok=True)
        for f in ("serial.log", "ovmf.log", "screen.ppm", "registers.txt"):
            if os.path.exists(f"{self.work}/{f}"):
                shutil.copy(f"{self.work}/{f}", dest)
        try:
            r = subprocess.run(
                self.ssh_args() +
                ["d=$(mktemp -d); journalctl -b -o short-monotonic > $d/journal.txt 2>&1;"
                 " journalctl -o short-monotonic > $d/journal-all.txt 2>&1;"
                 " sdbootutil status > $d/status.txt 2>&1; systemctl --failed > $d/failed.txt 2>&1;"
                 " bootctl status > $d/bootctl.txt 2>&1; efibootmgr -v > $d/efibootmgr.txt 2>&1;"
                 " /usr/lib/systemd/systemd-pcrlock log > $d/pcrlock-log.txt 2>&1;"
                 " ls -lR /var/lib/pcrlock.d > $d/pcrlock.d.txt 2>&1;"
                 " cp /sys/kernel/security/tpm0/binary_bios_measurements $d/ 2> /dev/null;"
                 " cp -a /var/log/audit/audit.log /var/lib/systemd/pcrlock.json /etc/crypttab"
                 " /etc/kernel/cmdline $d/ 2> /dev/null;"
                 " tar -C $d -c . ; rm -rf $d"],
                capture_output=True, timeout=300)
            subprocess.run(["tar", "-C", dest, "-x"], input=r.stdout)
        except (subprocess.TimeoutExpired, OSError) as e:
            log("collect:", e)

    def save_avc(self, dest):
        """Copy the AVC denials of the VM into dest/avc.log.  Never fails."""
        os.makedirs(dest, exist_ok=True)
        try:
            r = subprocess.run(self.ssh_args() + ["grep denied /var/log/audit/audit.log || :"],
                               capture_output=True, text=True, timeout=60)
            with open(f"{dest}/avc.log", "w") as f:
                f.write(r.stdout)
        except (subprocess.TimeoutExpired, OSError) as e:
            log("save_avc:", e)

    def stop(self):
        if self.qemu and self.qemu.poll() is None:
            self.qemu.terminate()
            try:
                self.qemu.wait(30)
            except subprocess.TimeoutExpired:
                self.qemu.kill()

    def hold(self):
        """Leave the VM running, for a look after a failure."""
        with open(f"{self.work}/ssh", "w") as f:
            f.write(f'#!/bin/sh\nexec {shlex.join(self.ssh_args())} "$@"\n')
        os.chmod(f"{self.work}/ssh", 0o755)
        log(f"the VM runs (qemu pid {self.qemu.pid}): {self.work}/ssh; stop it with kill {self.qemu.pid}")

    def remove(self):
        shutil.rmtree(self.work, ignore_errors=True)


def check_rpms(vm):
    """The guard of the package under test, after the first boot."""
    r = vm.ssh("cat /etc/integration-rpm.failed", check=False)
    if r.returncode == 0:
        raise Failure(f"the package under test is not installed: {r.stdout.strip()}")
    # rpm goes on after a failed scriptlet, and bash after most errors
    r = vm.ssh("grep -E 'scriptlet failed|invalid numeric value|: line [0-9]+: '"
               " /etc/integration-rpm.log", check=False)
    if r.returncode == 0:
        raise Failure(f"errors in the scriptlets: {r.stdout.strip()}")
    # Other packages come from mirrors and OBS, that can fail
    r = vm.ssh("tail -20 /etc/integration-packages.failed", check=False)
    if r.returncode == 0:
        raise Infra(f"the packages of the scenario: {r.stdout.strip()}")


DOMAINS = "sdbootutil_t|snapper_sdbootutil_plugin_t|systemd_pcrlock_t"
PLUGIN_FAILED = "failed, the boot entries may be incomplete"


def efivar(vm, name):
    """The string of a systemd EFI variable, or empty."""
    f = f"/sys/firmware/efi/efivars/{name}-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"
    return vm.ssh(f"[ ! -e {f} ] || tail -c +5 {f} | tr -d '\\0'", check=False).stdout.strip()


def entry_id(name):
    """The entry name without .conf and the boot counter.  grub2-bls
    sets LoaderEntrySelected with neither cut."""
    return re.sub(r"(\+[0-9]+(-[0-9]+)?)?(\.conf)?$", "", name)


# The checks after each boot.  expect: a word of each prompt, in order
def check_boot(vm, prompts, expect=()):
    errors = []
    if len(prompts) != len(expect) or not all(e in p for e, p in zip(expect, prompts)):
        errors.append(f"prompts on the console: {prompts}, expected {list(expect)}")
    # Without a prompt, an open device was opened by a token.  Not the
    # journal: a device that opens while it flushes loses its lines
    closed = vm.ssh("awk '!/^#/ && NF {print $1}' /etc/crypttab"
                    " | while read -r n; do [ -e \"/dev/mapper/$n\" ] || echo \"$n\"; done").stdout.split()
    if not expect and closed:
        errors.append(f"not open: {' '.join(closed)}")
    # measure-pcr-boundary.service extends PCR 15 at the switch root
    if vm.ssh("grep -q tpm2-measure-pcr=yes /etc/crypttab", check=False).returncode == 0 and \
       vm.ssh("grep -q leave-initrd /run/log/systemd/tpm2-measure.log", check=False).returncode != 0:
        errors.append("no leave-initrd in the PCR 15 log")
    # The boot service can still be running: Type=exec is "active" then
    for _ in range(60):
        state = vm.ssh("systemctl show -P ActiveState sdbootutil-update-predictions.service").stdout.strip()
        if state not in ("activating", "active", "reloading"):
            break
        time.sleep(5)
    result = vm.ssh("systemctl show -P Result sdbootutil-update-predictions.service").stdout.strip()
    if state in ("activating", "active", "reloading") or result not in ("success", ""):
        errors.append(f"sdbootutil-update-predictions.service: {state} {result}")
    failed = vm.ssh("systemctl --failed --no-legend --plain").stdout.strip()
    if failed:
        errors.append(f"failed units: {failed}")
    avc = vm.ssh("grep denied /var/log/audit/audit.log 2> /dev/null | grep -c permissive=0 || :").stdout.strip()
    if int(avc or 0):
        errors.append(f"{avc} enforced AVC denials")
    # The permissive domains: denials that break once they enforce
    avc = int(vm.ssh("grep denied /var/log/audit/audit.log 2> /dev/null"
                     f" | grep -cE 'scontext=[^ ]*:({DOMAINS}):' || :").stdout.strip() or 0)
    if avc > vm.avc:
        log(f"WARNING: {avc - vm.avc} new AVC denials of {DOMAINS.replace('|', ', ')}")
    vm.avc = avc
    # The plugin never fails snapper, it only says so
    plugin = vm.ssh(f"journalctl -o cat -t sdbootutil-snapper | grep -F '{PLUGIN_FAILED}' || :").stdout.strip()
    if plugin:
        errors.append(f"the snapper plugin: {plugin}")
    # The booted entry: the one-shot of the reboot, else the default.
    # After a kexec, the variable is still the one of the boot before
    selected = efivar(vm, "LoaderEntrySelected") if vm.firmware_ran() else ""
    want = vm.oneshot or vm.ssh("sdbootutil get-default", check=False).stdout.strip()
    if want.lower() == "@saved" or any(c in want for c in "*?["):
        want = vm.ssh("bootctl list --json=short | jq -r 'first(.[] | select(.isDefault)) | .id // empty'",
                      check=False).stdout.strip()
    if selected and entry_id(selected) != entry_id(want):
        errors.append(f"booted {selected}, the default is {want}")
    sb = "enabled" in vm.ssh("bootctl status 2> /dev/null | grep 'Secure Boot:'", check=False).stdout
    if sb != vm.secure_boot:
        errors.append(f"Secure Boot is {'on' if sb else 'off'}")
    if vm.xbootldr:
        if vm.ssh("bootctl -x", check=False).stdout.strip() != "/boot":
            errors.append("no XBOOTLDR on /boot")
        esp = vm.ssh('ls "$(bootctl -p)/loader/entries" 2> /dev/null', check=False).stdout.split()
        if esp:
            errors.append(f"entries on the ESP, not on XBOOTLDR: {' '.join(esp)}")
    # The commands that only read
    for cmd in ("status", "is-installed", "is-bootable", "list-entries", "list-kernels", "get-default"):
        r = vm.ssh(f"sdbootutil {cmd} > /dev/null", check=False)
        if r.returncode != 0:
            errors.append(f"sdbootutil {cmd} exits {r.returncode}")
    errors += fde_state(vm)
    if errors:
        raise Failure("; ".join(errors))


def fde_state(vm):
    """The failures of tests/fde-state check: the ESP matches the
    snapshots and the kernels, the TPM2 still opens the devices, and no
    mount is stacked on itself."""
    r = vm.ssh("bash -s check", input=open(f"{TOP}/tests/fde-state").read(), check=False)
    fails = [line.strip() for line in r.stdout.splitlines() if line.lstrip().startswith("FAIL")]
    if r.returncode != 0 and not fails:
        fails = [f"fde-state exits {r.returncode}: {r.stderr.strip()[-300:]}"]
    # Issue 597: a mount on a copy of itself.  transactional-update apply
    # mounts another snapshot on /etc, and mounts again what is below
    # its new /usr and /boot
    stacked = vm.ssh("findmnt -rno ID,PARENT,TARGET,SOURCE,FSROOT | awk '{m[$1] = $3 \" \" $4 \" \" $5; p[$1] = $2}"
                     " END {for (i in m) if (m[p[i]] == m[i]) {split(m[i], f, \" \"); print f[1]}}'").stdout.split()
    if stacked:
        fails.append(f"mounted on itself: {' '.join(sorted(stacked))}")
    return fails


def check_state(vm):
    """fde-state after an operation, without a reboot."""
    errors = fde_state(vm)
    if errors:
        raise Failure("; ".join(errors))
