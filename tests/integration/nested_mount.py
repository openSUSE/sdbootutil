# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A mount below another mount (/var, MicroOS): the chroot that builds
# the initrd of a new snapshot must not stack a copy of it on the host
# (issue 597)

from tu_rollback import tu
from enroll import first_boot
from vm import Failure, check_boot, log

TARGET = "/var/lib/integration-nested"


def copies(vm):
    return int(vm.ssh(f"findmnt -rno TARGET | grep -cx {TARGET} || :").stdout.strip() or 0)


def run(vm):
    first_boot(vm)
    if not vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro"):
        raise Failure("the nested_mount scenario needs a read-only root (MicroOS)")
    # The base VM mounts it below /var
    if copies(vm) != 1:
        raise Failure(f"{TARGET} is mounted {copies(vm)} times after the boot")
    for i in (1, 2):
        log(f"transactional-update initrd, run {i}")
        tu(vm, "initrd")
        if copies(vm) != 1:
            raise Failure(f"{TARGET} is mounted {copies(vm)} times after run {i}")

    log("reboot: the new snapshot")
    check_boot(vm, vm.reboot())
