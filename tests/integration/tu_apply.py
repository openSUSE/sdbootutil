# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# "transactional-update apply" (MicroOS): /usr comes from the new
# snapshot, / stays the old one.  Without a snapshot, sdbootutil refuses
# to write and reads the running one.  --default-snapshot works on the
# new one.  It boots

import re

from enroll import first_boot
from kernel import entry, snapshot
from tu_rollback import booted, tu
from vm import Failure, check_boot, check_state, log


def listed(vm, opt, kernel, n):
    out = vm.ssh(f"sdbootutil {opt} list-kernels").stdout
    if not re.search(rf"^ok /lib/modules/{re.escape(kernel)}/.*-{n}(\+[0-9-]+)?\.conf$", out, re.M):
        raise Failure(f"list-kernels {opt} does not show the entry of snapshot {n}: {out.strip()}")


def run(vm):
    first_boot(vm)
    if not vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro"):
        raise Failure("the tu_apply scenario needs a transactional image")
    running = snapshot(vm)
    kernel = vm.ssh("uname -r").stdout.strip()

    log("transaction: a new initrd, then apply")
    tu(vm, "initrd")
    new = snapshot(vm)
    if new == running:
        raise Failure("no new default snapshot")
    tu(vm, "apply")
    usr = vm.ssh("findmnt -no FSROOT /usr | tail -1").stdout.strip()
    if f"/.snapshots/{new}/snapshot/" not in f"{usr}/":
        raise Failure(f"/usr is {usr}, not snapshot {new}")

    log("without a snapshot, a write is refused and a read is the running one")
    out = vm.ssh("sdbootutil add-all-kernels 2>&1", check=False)
    if out.returncode == 0 or f"mix of snapshot {running}" not in out.stdout:
        raise Failure(f"add-all-kernels accepted the mix: {out.stdout.strip()}")
    listed(vm, "", kernel, running)

    log(f"--default-snapshot works on snapshot {new}")
    listed(vm, "--default-snapshot", kernel, new)
    vm.ssh("sdbootutil --default-snapshot add-all-kernels > /root/add.log 2>&1 || { tail -20 /root/add.log; exit 1; }")
    if not entry(vm, kernel):
        raise Failure(f"no entry for {kernel} in snapshot {new}")
    check_state(vm)

    log(f"reboot: snapshot {new}")
    check_boot(vm, vm.reboot())
    if not booted(vm, new):
        raise Failure(f"the root is not snapshot {new}")
