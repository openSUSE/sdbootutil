# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A transaction with a failed dracut (MicroOS): the snapshot is dropped,
# and the boot files stay as they were.  Then a good transaction, and a
# boot into it

import shlex

from enroll import first_boot
from kernel import entry, snapshot
from rollback import snapshots
from vm import Failure, check_boot, log

# dracut stops on a module that does not exist.  The marker asks for a
# new initrd, as a package does
BROKEN = """echo 'add_dracutmodules+=" missing "' > /etc/dracut.conf.d/99-broken.conf
mkdir -p /run/regenerate-initrd && touch /run/regenerate-initrd/all"""


def boot_files(vm):
    return vm.ssh('cd "$(bootctl -x)" && find loader/entries "$(cat /etc/kernel/entry-token)" -type f'
                  " | sort | xargs sha256sum").stdout


def run(vm):
    first_boot(vm)

    log("a transaction with a failed dracut")
    files, single = boot_files(vm), snapshots(vm, "single")
    vm.ssh(f"transactional-update -n run sh -c {shlex.quote(BROKEN)} > /root/t-u.log 2>&1", check=False)
    if snapshots(vm, "single") != single:
        raise Failure("the failed transaction left a snapshot")
    if boot_files(vm) != files:
        raise Failure("the failed transaction changed the boot files")
    if vm.ssh("ls /run/regenerate-initrd /run/sdbootutil/regenerate-initrd.* 2> /dev/null", check=False).stdout:
        raise Failure("a regenerate marker is left")
    log("reboot: the same snapshot")
    check_boot(vm, vm.reboot())

    log("a good transaction: a new initrd")
    old = snapshot(vm)
    vm.ssh("transactional-update -n initrd > /root/t-u.log 2>&1 || { tail -20 /root/t-u.log; exit 1; }")
    new = snapshot(vm)
    if new == old:
        raise Failure("no new default snapshot")
    if not entry(vm, vm.ssh("uname -r").stdout.strip()):
        raise Failure(f"no entry for snapshot {new}")
    log(f"reboot: snapshot {new}")
    check_boot(vm, vm.reboot())
    if snapshot(vm) != new or f"/.snapshots/{new}/snapshot" not in vm.ssh("findmnt -no OPTIONS /").stdout:
        raise Failure(f"the root is not snapshot {new}")
