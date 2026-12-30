# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# Three transactions before one reboot (MicroOS): one with a new
# kernel, one that continues it, and one that starts again from the
# running snapshot.  The last one boots.  The other two go after
# "transactional-update cleanup", with their entries

from enroll import first_boot
from kernel import entry, snapshot
from tu_rollback import booted, tu
from vm import Failure, check_boot, check_state, log


def exists(vm, n):
    return vm.ssh(f"snapper --csvout --no-headers list --columns number | grep -qx {n}", check=False).returncode == 0


def run(vm):
    first_boot(vm)
    if not vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro"):
        raise Failure("the tu_twice scenario needs a transactional image")

    log("transaction 1: install kernel-longterm")
    tu(vm, "pkg in --no-recommends kernel-longterm")
    first = snapshot(vm)
    longterm = vm.ssh(f"ls /.snapshots/{first}/snapshot/usr/lib/modules | grep -- -longterm$").stdout.strip()
    if not entry(vm, longterm):
        raise Failure(f"no entry for {longterm} in snapshot {first}")

    log("transaction 2: --continue, a new initrd")
    tu(vm, "--continue initrd")
    second = snapshot(vm)
    if second == first:
        raise Failure("no new default snapshot")
    if not entry(vm, longterm):
        raise Failure(f"no entry for {longterm} in snapshot {second}")

    log("transaction 3: from the running snapshot, a new initrd")
    tu(vm, "initrd")
    last = snapshot(vm)
    if last in (first, second):
        raise Failure("no new default snapshot")
    if entry(vm, longterm):
        raise Failure(f"an entry for {longterm} in snapshot {last}, that has not the kernel")
    check_state(vm)

    # A failed run left the marker.  Wait for the run of transaction 3
    log("transaction 4: fails, the pending predictions stay")
    vm.ssh("for i in $(seq 60); do systemctl -q is-active sdbootutil-update-predictions.timer"
           " sdbootutil-update-predictions.service || break; sleep 5; done")
    vm.ssh("touch /run/sdbootutil/update-predictions")
    since = vm.ssh("date +%s").stdout.strip()
    if vm.ssh("transactional-update -n run false > /root/t-u.log 2>&1", check=False).returncode == 0:
        raise Failure("transactional-update run false did not fail")
    if snapshot(vm) != last:
        raise Failure(f"the default snapshot is not {last} after the failed transaction")

    log(f"reboot: snapshot {last}")
    check_boot(vm, vm.reboot())
    # The boot before.  Any line counts: the journal can stop at shutdown
    if not vm.ssh(f"journalctl -b -1 --since @{since} -o cat"
                  " _SYSTEMD_UNIT=sdbootutil-update-predictions.service"
                  " + _SYSTEMD_UNIT=sdbootutil-update-predictions-shutdown.service | head -1",
                  check=False).stdout.strip():
        raise Failure("no unit updated the predictions after the failed transaction")
    if not booted(vm, last):
        raise Failure(f"the root is not snapshot {last}")

    log("transactional-update cleanup")
    tu(vm, "cleanup")
    check_state(vm)
    # cleanup gives them a cleanup algorithm, snapper deletes them later
    left = [n for n in (first, second) if exists(vm, n)]
    if left:
        log(f"snapper delete {' '.join(left)}")
        vm.ssh(f"snapper delete {' '.join(left)}")
        check_state(vm)
    log("reboot: after the cleanup")
    check_boot(vm, vm.reboot())
