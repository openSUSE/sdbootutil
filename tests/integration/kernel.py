# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# Kernel updates on an enrolled system: a second kernel (with zypper),
# a boot of it, its removal, and a new initrd only.  The TPM2 opens the
# root at every boot

from enroll import first_boot
from vm import Failure, check_boot, log

ENTRIES = "/boot/efi/loader/entries"


def snapshot(vm):
    return vm.ssh("btrfs subvolume get-default / | grep -o '[0-9]*/snapshot$' | cut -d/ -f1").stdout.strip()


def entry(vm, version):
    """The entry of the kernel version in the default snapshot, or None."""
    name = f"opensuse-tumbleweed-{version}-{snapshot(vm)}.conf"
    return name if vm.ssh(f"test -e {ENTRIES}/{name}", check=False).returncode == 0 else None


def initrd(vm, version):
    return vm.ssh(f"grep -o 'initrd-[0-9a-f]*' {ENTRIES}/{entry(vm, version)}").stdout.strip()


def zypper(vm, args):
    r = vm.ssh(f"zypper -n --gpg-auto-import-keys {args} > /root/zypper.log 2>&1 || {{ tail -20 /root/zypper.log; exit 1; }}",
               check=False)
    if r.returncode != 0:
        raise Failure(f"zypper {args}: {r.stdout.strip()}")


def run(vm):
    first_boot(vm)
    default = vm.ssh("uname -r").stdout.strip()

    log("install kernel-longterm")
    zypper(vm, "in --no-recommends kernel-longterm")
    longterm = vm.ssh("ls /usr/lib/modules | grep -- -longterm$").stdout.strip()
    if not entry(vm, longterm):
        raise Failure(f"no entry for {longterm}")
    log("reboot: the default entry")
    check_boot(vm, vm.reboot())
    if vm.ssh("uname -r").stdout.strip() != default:
        raise Failure("the default entry is not the default kernel anymore")

    log(f"reboot: the entry of {longterm}, once")
    vm.ssh(f"bootctl set-oneshot {entry(vm, longterm)}")
    check_boot(vm, vm.reboot())
    if vm.ssh("uname -r").stdout.strip() != longterm:
        raise Failure(f"{longterm} did not boot")

    log("remove kernel-longterm")
    zypper(vm, "rm kernel-longterm")
    if entry(vm, longterm):
        raise Failure(f"the entry of {longterm} is still there")
    log("reboot: the default entry")
    check_boot(vm, vm.reboot())

    # dracut-fips adds a dracut module, and asks for a new initrd in %post
    log("a new initrd only: install dracut-fips")
    before = initrd(vm, default)
    zypper(vm, "in --no-recommends dracut-fips")
    after = initrd(vm, default)
    if after == before:
        raise Failure("the initrd did not change")
    log("reboot: the new initrd")
    check_boot(vm, vm.reboot())
