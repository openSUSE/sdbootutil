# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# The update of a user: zypper dup (MicroOS: transactional-update dup)
# from the image to today.  The kernel, systemd, the boot loader, shim
# and dracut can change at once.  The next boot opens with the TPM2

import subprocess

from enroll import first_boot
from vm import Failure, Infra, check_boot, log

KEY = ("kernel-default", "kernel-default-base", "systemd", "systemd-boot", "shim", "dracut",
       "grub2-x86_64-efi-bls")


def packages(vm):
    out = vm.ssh("rpm -qa --qf '%{NAME} %{VERSION}-%{RELEASE}\\n'").stdout
    return dict(line.split() for line in out.splitlines())


def run(vm):
    first_boot(vm)
    before = packages(vm)

    log("zypper dup, from the image to today")
    # dup replaces the packages under test: they are in no repo
    vm.ssh("zypper -n al 'sdbootutil*' > /dev/null")
    if vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro"):
        cmd = "transactional-update -n dup"
    else:
        cmd = "zypper -n --gpg-auto-import-keys dup --no-recommends"
    try:
        r = vm.ssh(f"{cmd} > /root/dup.log 2>&1 || {{ tail -20 /root/dup.log; exit 1; }}", check=False,
                   timeout=1800)
    except subprocess.TimeoutExpired:
        raise Infra(f"{cmd}: still running after 30 minutes")
    if r.returncode != 0:
        raise Failure(f"{cmd}: {r.stdout.strip()}")
    log("reboot: the updated system")
    check_boot(vm, vm.reboot())

    after = packages(vm)
    changed = [n for n in after if before.get(n) != after[n]]
    log(f"{len(changed)} packages changed: "
        + (", ".join(f"{n} {before.get(n)} -> {after[n]}" for n in KEY if n in changed) or "none of the key ones"))
    if vm.ssh("sdbootutil needs-update", check=False).returncode == 0:
        raise Failure("the ESP has an older boot loader than the system")

    log("reboot: once more")
    check_boot(vm, vm.reboot())
