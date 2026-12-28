# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A rollback with transactional-update (MicroOS): a new kernel in a
# transaction, then "transactional-update rollback" to the snapshot
# before it, then a new transaction on top.  The TPM2 opens the root
# at every boot

from enroll import first_boot
from kernel import entry, snapshot, zypper
from vm import Failure, check_boot, log


def booted(vm, n):
    return f"subvol=/@/.snapshots/{n}/snapshot" in vm.ssh("findmnt -no OPTIONS /").stdout


def tu(vm, args):
    vm.ssh(f"transactional-update -n {args} > /root/t-u.log 2>&1 || {{ tail -20 /root/t-u.log; exit 1; }}")


def run(vm):
    first_boot(vm)
    if not vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro"):
        raise Failure("the tu_rollback scenario needs a transactional image")
    old, kernel = snapshot(vm), vm.ssh("uname -r").stdout.strip()

    log("install kernel-longterm in a transaction")
    zypper(vm, "in --no-recommends kernel-longterm")
    new = snapshot(vm)
    if new == old:
        raise Failure("no new default snapshot")
    log(f"reboot: snapshot {new}")
    check_boot(vm, vm.reboot())
    if not booted(vm, new):
        raise Failure(f"the root is not snapshot {new}")

    log(f"transactional-update rollback {old}")
    tu(vm, f"rollback {old}")
    if snapshot(vm) != old:
        raise Failure(f"the default snapshot is {snapshot(vm)}, not {old}")
    if not entry(vm, kernel):
        raise Failure(f"no entry for {kernel} in snapshot {old}")
    log(f"reboot: snapshot {old}")
    check_boot(vm, vm.reboot())
    if not booted(vm, old):
        raise Failure(f"the root is not snapshot {old}")
    if vm.ssh("rpm -q kernel-longterm", check=False).returncode == 0:
        raise Failure("kernel-longterm is still installed after the rollback")

    # The next transaction starts from the snapshot of the rollback
    log("a new transaction after the rollback")
    tu(vm, "initrd")
    last = snapshot(vm)
    if last in (old, new):
        raise Failure(f"no new default snapshot: {last}")
    log(f"reboot: snapshot {last}")
    check_boot(vm, vm.reboot())
    if not booted(vm, last):
        raise Failure(f"the root is not snapshot {last}")
    if vm.ssh("rpm -q kernel-longterm", check=False).returncode == 0:
        raise Failure("kernel-longterm is in the transaction after the rollback")
