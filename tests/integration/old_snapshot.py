# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# One boot into an older snapshot, as from the boot menu (Tumbleweed):
# the TPM2 opens it (on grub2-bls, the password: PolicyOR), and the next
# boot is the default snapshot again

import re

from enroll import first_boot
from kernel import ENTRIES, snapshot, zypper
from rollback import snapshots
from tu_rollback import booted
from vm import Failure, check_boot, log

PACKAGE = "tree"


def run(vm):
    first_boot(vm)
    if vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro"):
        raise Failure("the old_snapshot scenario needs a read-write root")
    default = snapshot(vm)

    log(f"install {PACKAGE}: zypper makes a pre snapshot")
    before = snapshots(vm, "pre")
    zypper(vm, f"in --no-recommends {PACKAGE}")
    new = snapshots(vm, "pre") - before
    if len(new) != 1:
        raise Failure(f"zypper made {len(new)} pre snapshots")
    pre = new.pop()
    end = re.compile(rf"-{pre}(\+[0-9-]+)?\.conf$")
    name = next((n for n in vm.ssh(f"ls {ENTRIES}").stdout.split() if end.search(n)), None)
    if not name:
        raise Failure(f"no entry for the pre snapshot {pre}")

    log(f"reboot once into snapshot {pre}")
    grub = vm.ssh("sdbootutil bootloader").stdout.strip() == "grub2-bls"
    vm.ssh(f"bootctl set-oneshot {re.sub(r'[+][0-9-]+[.]conf$', '.conf', name)}")
    prompts = vm.reboot()
    # aaa_base writes /etc, read-only in a snapshot (not ours)
    vm.ssh("systemctl reset-failed create-import-pubring.service", check=False)
    if grub:
        # PolicyOR (systemd 262): PCR 9 of grub2-bls has room for 2
        # entries, and 643 doubles it after zypper.  Without the TPM2,
        # the boot service cannot replace the policy, so it stays stale
        if len(prompts) != 1 or "passphrase" not in prompts[0]:
            raise Failure(f"prompts on the console: {prompts}, expected the password")
        vm.ssh("for i in $(seq 60); do systemctl -q is-active sdbootutil-update-predictions.service || break;"
               " sleep 5; done")
        if "Error creating the systemd-pcrlock policy" not in vm.ssh(
                "journalctl -b -o cat -u sdbootutil-update-predictions.service").stdout:
            raise Failure("the boot service did not fail on the policy")
        vm.ssh("systemctl reset-failed sdbootutil-update-predictions.service")
    else:
        check_boot(vm, prompts)
    if not booted(vm, pre):
        raise Failure(f"the root is not snapshot {pre}")
    if vm.ssh(f"rpm -q {PACKAGE}", check=False).returncode == 0:
        raise Failure(f"snapshot {pre} has {PACKAGE}, installed after it")

    log(f"reboot: the default snapshot {default}")
    check_boot(vm, vm.reboot())
    if not booted(vm, default):
        raise Failure(f"the root is not snapshot {default}")
