# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# Kernel updates on an enrolled system: a second kernel, a boot of it,
# its removal, and a new initrd only.  The TPM2 opens the root at every
# boot.  On a read-only root (MicroOS), the change is in a new snapshot

import re
import subprocess

from enroll import first_boot
from vm import Failure, Infra, check_boot, log

# A shell expression: the entries are on XBOOTLDR, if there is one
ENTRIES = "$(bootctl -x)/loader/entries"


def snapshot(vm):
    return vm.ssh("btrfs subvolume get-default / | grep -o '[0-9]*/snapshot$' | cut -d/ -f1").stdout.strip()


def entry(vm, version):
    """The entry file of the kernel version in the default snapshot, or None."""
    # The name starts with the sort key (grub2-bls) or the entry token,
    # and can end with a boot counter
    end = re.compile(rf"-{re.escape(version)}-{snapshot(vm)}(\+[0-9-]+)?\.conf$")
    return next((n for n in vm.ssh(f"ls {ENTRIES}").stdout.split() if end.search(n)), None)


def initrd(vm, version):
    return vm.ssh(f"grep -o 'initrd-[0-9a-f]*' {ENTRIES}/{entry(vm, version)}").stdout.strip()


def zypper(vm, args):
    """zypper, or transactional-update on a read-only root: the change is
    then in the next boot."""
    ro = vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro")
    cmd = f"transactional-update -n pkg {args}" if ro else f"zypper -n --gpg-auto-import-keys {args}"
    try:
        r = vm.ssh(f"{cmd} > /root/zypper.log 2>&1 || {{ tail -20 /root/zypper.log; exit 1; }}", check=False)
    except subprocess.TimeoutExpired:
        # A slow mirror (seen at 110 KB/s)
        raise Infra(f"{cmd}: still running after 10 minutes")
    if r.returncode != 0:
        raise Failure(f"{cmd}: {r.stdout.strip()}")


def run(vm):
    first_boot(vm)
    default = vm.ssh("uname -r").stdout.strip()

    log("install kernel-longterm")
    zypper(vm, "in --no-recommends kernel-longterm")
    log("reboot: the default entry")
    check_boot(vm, vm.reboot())
    longterm = vm.ssh("ls /usr/lib/modules | grep -- -longterm$").stdout.strip()
    if not entry(vm, longterm):
        raise Failure(f"no entry for {longterm}")
    if vm.ssh("uname -r").stdout.strip() != default:
        raise Failure("the default entry is not the default kernel anymore")

    log(f"reboot: the entry of {longterm}, once")
    oneshot = re.sub(r"\+[0-9-]+\.conf$", ".conf", entry(vm, longterm))
    vm.ssh(f"bootctl set-oneshot {oneshot}")
    check_boot(vm, vm.reboot())
    if vm.ssh("uname -r").stdout.strip() != longterm:
        raise Failure(f"{longterm} did not boot")

    log("remove kernel-longterm")
    zypper(vm, "rm kernel-longterm")
    log("reboot: the default entry")
    check_boot(vm, vm.reboot())
    if entry(vm, longterm):
        raise Failure(f"the entry of {longterm} is still there")

    # dracut-fips adds a dracut module, and asks for a new initrd in %post
    log("a new initrd only: install dracut-fips")
    before = initrd(vm, default)
    zypper(vm, "in --no-recommends dracut-fips")
    log("reboot: the new initrd")
    check_boot(vm, vm.reboot())
    if initrd(vm, default) == before:
        raise Failure("the initrd did not change")
