# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A rollback with snapper: an update in a new snapshot, then a rollback
# to the snapshot before it, then snapper delete and cleanup.  The TPM2
# opens the root at every boot

from enroll import first_boot
from kernel import ENTRIES, snapshot, zypper
from vm import Failure, check_boot, check_state, log


def snapshots(vm, kind):
    out = vm.ssh("snapper --csvout --no-headers list --columns number,type").stdout
    return {int(n) for n, t in (line.split(",") for line in out.split()) if t == kind}


def run(vm):
    first_boot(vm)

    log("install kernel-longterm")
    before = snapshots(vm, "pre")
    zypper(vm, "in --no-recommends kernel-longterm")
    new = snapshots(vm, "pre") - before
    if len(new) != 1:
        raise Failure(f"zypper made {len(new)} pre snapshots")
    pre = new.pop()
    log("reboot: the update")
    check_boot(vm, vm.reboot())

    log(f"rollback to snapshot {pre}")
    old = snapshot(vm)
    vm.ssh(f"snapper rollback {pre}")
    default = snapshot(vm)
    if default == old:
        raise Failure("the default snapshot did not change")
    log(f"reboot: snapshot {default}")
    check_boot(vm, vm.reboot())
    if f"subvol=/@/.snapshots/{default}/snapshot" not in vm.ssh("findmnt -no OPTIONS /").stdout:
        raise Failure(f"the root is not snapshot {default}")
    if vm.ssh("rpm -q kernel-longterm", check=False).returncode == 0:
        raise Failure("kernel-longterm is still installed after the rollback")

    log(f"snapper delete {old}")
    vm.ssh(f"snapper delete {old}")
    left = vm.ssh(f"grep -l '/.snapshots/{old}/snapshot' {ENTRIES}/*.conf", check=False).stdout.split()
    if left:
        raise Failure(f"entries of the deleted snapshot {old} are left: {' '.join(left)}")
    check_state(vm)

    # Low limits, so the cleanup deletes the pre and post snapshots
    log("snapper cleanup number")
    vm.ssh("snapper set-config NUMBER_LIMIT=1 NUMBER_LIMIT_IMPORTANT=1 NUMBER_MIN_AGE=0"
           " && snapper cleanup number")
    check_state(vm)

    # The policy written in the rollback snapshot
    log("reboot: again")
    check_boot(vm, vm.reboot())
