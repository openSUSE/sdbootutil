# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A reset of the EFI variables (a new motherboard, a firmware reset):
# the default entry is gone.  The firmware finds the boot loader in
# \EFI\BOOT, and the boot service sets the default entry again.  On
# MicroOS, after a rollback, the boot loader first takes the newer
# snapshot, and the default one from the next boot

import time

from enroll import first_boot
from kernel import snapshot
from tu_rollback import booted, tu
from vm import Failure, check_boot, efivar, log


def restored(vm):
    """The default entry, once the boot service sets it again."""
    for _ in range(60):
        entry = efivar(vm, "LoaderEntryPreferred") or efivar(vm, "LoaderEntryDefault")
        if entry:
            return entry
        time.sleep(5)
    raise Failure("the default entry was not set again")


def run(vm):
    first_boot(vm)
    ro = vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro")
    if ro:
        old = snapshot(vm)
        log("a new snapshot: transactional-update initrd")
        tu(vm, "initrd")
        check_boot(vm, vm.reboot())
        log(f"transactional-update rollback {old}")
        tu(vm, f"rollback {old}")
    default = snapshot(vm)

    log("power cycle with new EFI variables")
    prompts = vm.power_cycle(reset_nvram=True)
    log(f"the default entry is set again: {restored(vm)}")
    # Tumbleweed: the sort key of the default snapshot puts its entry first
    if booted(vm, default):
        check_boot(vm, prompts)
    elif not ro:
        raise Failure(f"the root is not snapshot {default}")

    log(f"reboot: snapshot {default}")
    check_boot(vm, vm.reboot())
    if not booted(vm, default):
        raise Failure(f"the root is not snapshot {default}")
