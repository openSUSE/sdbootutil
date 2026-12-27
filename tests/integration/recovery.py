# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A kernel changed without sdbootutil (PCR 4): the boot asks the
# password.  update-predictions with the recovery PIN makes a new
# policy, and the boot after it asks nothing (github issue 250)

import re

from enroll import first_boot
from kernel import ENTRIES, entry
from vm import Failure, check_boot, log

# A systemd recovery key: 8 groups of 8 modhex characters
KEY = r"[cbdefghijklnrtuv]{8}(-[cbdefghijklnrtuv]{8}){7}"


def run(vm):
    first_boot(vm)
    # The first enrollment uses the recovery key as the recovery PIN.
    # It is only in /run/issue.d, lost at the next boot
    m = re.search(KEY, vm.ssh("cat /run/issue.d/90-recovery-key.*").stdout)
    if not m:
        raise Failure("no recovery key in /run/issue.d")
    key = m.group(0)
    if vm.ssh(f"printf %s {key} | cryptsetup open --test-passphrase --key-file=- "
              '"$(cryptsetup status "$(findmnt -nvo SOURCE /)" | sed -n "s/^ *device: *//p")"',
              check=False).returncode != 0:
        raise Failure("the recovery key does not open the root")

    # OVMF hashes the whole file, so one more byte changes PCR 4
    linux = vm.ssh("bootctl -x").stdout.strip() + vm.ssh(f"sed -n 's/^linux *//p' {ENTRIES}/{entry(vm, vm.ssh('uname -r').stdout.strip())}").stdout.strip()
    log(f"add a byte to {linux}")
    vm.ssh(f"cp -a {linux} /root/linux && printf x >> {linux}")
    log("reboot: the password")
    prompts = vm.reboot()
    if len(prompts) != 1 or "passphrase" not in prompts[0]:
        raise Failure(f"prompts on the console: {prompts}, expected one passphrase")

    # The policy does not match this boot: only the recovery PIN can
    # replace it
    log("put the kernel back, and update-predictions with the recovery PIN")
    vm.ssh(f"cp -a /root/linux {linux}")
    r = vm.ssh(f"RECOVERY_PIN={key} sdbootutil update-predictions", check=False)
    if r.returncode != 0:
        raise Failure(f"update-predictions failed: {r.stderr.strip()[-500:]}")
    log("reboot: no prompt")
    check_boot(vm, vm.reboot())
