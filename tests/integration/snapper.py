# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# Snapshots by hand, as the timeline makes them, then "snapper cleanup
# number": each snapshot has its entries, until snapper deletes it.
# "kernel-install remove" leaves every entry.  The TPM2 opens the root

from enroll import first_boot
from kernel import ENTRIES
from vm import Failure, check_boot, check_state, log


def entries(vm):
    return set(vm.ssh(f"ls {ENTRIES}").stdout.split())


def run(vm):
    first_boot(vm)
    if vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro"):
        raise Failure("the snapper scenario needs a read-write root")

    log("snapper create, 3 times")
    made = []
    for i in range(3):
        made.append(vm.ssh(f"snapper create -p -c number -d integration-{i}").stdout.strip())
        if not vm.ssh(f"sdbootutil list-entries {made[-1]}", check=False).stdout.strip():
            raise Failure(f"snapshot {made[-1]} has no entries")
    check_state(vm)

    log("snapper cleanup number, with a limit of 1")
    vm.ssh("snapper set-config NUMBER_LIMIT=1 NUMBER_LIMIT_IMPORTANT=0 NUMBER_MIN_AGE=0")
    vm.ssh("snapper cleanup number")
    gone = [n for n in made
            if vm.ssh(f"snapper --csvout --no-headers list --columns number | grep -qx {n}", check=False).returncode]
    if not gone:
        raise Failure("snapper cleanup number deleted no snapshot")
    log(f"snapper deleted {' '.join(gone)}")
    check_state(vm)

    # layout=other: else it removes the entries of every snapshot
    log("kernel-install remove of the running kernel")
    before = entries(vm)
    vm.ssh("kernel-install remove $(uname -r)")
    if entries(vm) != before:
        raise Failure(f"kernel-install removed {' '.join(sorted(before - entries(vm)))}")
    # Its 50-depmod.install removes the modules.* files: no vsock at boot
    vm.ssh("depmod -a $(uname -r)")
    check_state(vm)

    log("reboot: after the cleanup")
    check_boot(vm, vm.reboot())
