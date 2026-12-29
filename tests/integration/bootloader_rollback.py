# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A boot loader update between a pre and a post snapshot, then a
# rollback to the pre snapshot (Tumbleweed).  The ESP follows the
# default snapshot, and the TPM2 opens the root at every boot

import shlex

from enroll import first_boot
from kernel import snapshot
from vm import Failure, check_boot, log

# The update is faked: the first digit of the version becomes a 9 in
# the binary of /usr.  The size stays, and the firmware and pcrlock
# hash it the same way
BINARY = {
    "systemd-boot": ("/usr/lib/systemd/boot/efi/systemd-bootx64.efi", r"#### LoaderInfo: systemd-boot \K[0-8]"),
    "grub2-bls": ("/usr/share/grub2/x86_64-efi/grubbls.efi", r"GNU GRUB  version %s\x00+\K[0-8]"),
}


def sha256(vm, path):
    return vm.ssh(f"sha256sum {path}").stdout.split()[0]


def pcr4(vm):
    return vm.ssh("cat /sys/class/tpm/tpm0/pcr-sha256/4").stdout.strip()


def in_esp(vm, digest):
    return digest in vm.ssh('find "$(bootctl -x)/EFI" -type f -exec sha256sum {} +').stdout


def run(vm):
    first_boot(vm)
    if vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro"):
        raise Failure("the bootloader_rollback scenario needs a read-write root")
    binary, version = BINARY[vm.ssh("sdbootutil bootloader").stdout.strip()]
    old, first = sha256(vm, binary), pcr4(vm)
    if not in_esp(vm, old):
        raise Failure(f"the ESP has not the {binary} of the image")

    log("update the boot loader, between a pre and a post snapshot")
    pre = vm.ssh("snapper create -t pre -p -d 'boot loader update'").stdout.strip()
    vm.ssh(f"off=$(grep -aboP {shlex.quote(version)} {binary} | head -1 | cut -d: -f1)"
           f' && [ -n "$off" ] && printf 9 | dd of={binary} bs=1 seek="$off" conv=notrunc status=none')
    new = sha256(vm, binary)
    if new == old:
        raise Failure(f"the version of {binary} did not change")
    # As the trigger of the package
    vm.ssh("p=; [ ! -e /run/sdbootutil/update-predictions ] || p=--disable-predictions; sdbootutil update $p")
    vm.ssh(f"snapper create -t post --pre-number {pre} -d 'boot loader update'")
    if not in_esp(vm, new):
        raise Failure("the ESP has not the new boot loader")
    log("reboot: the new boot loader")
    check_boot(vm, vm.reboot())
    # PCR 4 measures the boot loader: the firmware ran the new one
    if pcr4(vm) == first:
        raise Failure("PCR 4 did not change with the new boot loader")

    log(f"rollback to snapshot {pre}")
    vm.ssh(f"snapper rollback {pre}")
    default = snapshot(vm)
    if not in_esp(vm, old) or in_esp(vm, new):
        raise Failure(f"the ESP has not the boot loader of snapshot {default}")
    log(f"reboot: snapshot {default}, the old boot loader")
    check_boot(vm, vm.reboot())
    if f"subvol=/@/.snapshots/{default}/snapshot" not in vm.ssh("findmnt -no OPTIONS /").stdout:
        raise Failure(f"the root is not snapshot {default}")
    if pcr4(vm) != first:
        raise Failure("PCR 4 is not the one of the old boot loader")
