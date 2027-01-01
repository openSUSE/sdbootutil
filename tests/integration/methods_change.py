# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# The methods of a user change: a new password, no recovery key, and
# the TPM2 removed and enrolled again.  Each boot opens with what is
# left

import re
import shlex

from enroll import first_boot
from recovery import KEY
from vm import PASSWORD, ROOT, Failure, check_boot, log

NEW = "integration-new-password"


def opens(vm, secret):
    return vm.ssh(f"printf %s {shlex.quote(secret)} | cryptsetup open --test-passphrase --key-file=- {ROOT}",
                  check=False).returncode == 0


def tpm2_tokens(vm):
    return int(vm.ssh(f"cryptsetup luksDump --dump-json-metadata {ROOT}"
                      " | jq '[.tokens[] | select(.type == \"systemd-tpm2\")] | length'").stdout)


def sdbootutil(vm, args):
    r = vm.ssh(f"{args} < /dev/null", check=False)
    if r.returncode != 0:
        raise Failure(f"{args}: {r.stderr.strip()[-500:]}")


def run(vm):
    first_boot(vm)
    key = re.search(KEY, vm.ssh("cat /run/issue.d/90-recovery-key.*").stdout).group(0)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())

    log("a new password")
    sdbootutil(vm, f"PW={NEW} CURRENT_PW={PASSWORD} sdbootutil enroll --method password")
    if opens(vm, PASSWORD) or not opens(vm, NEW):
        raise Failure("the new password did not replace the old one")
    vm.password = NEW

    log("unenroll the recovery key")
    sdbootutil(vm, "sdbootutil unenroll --method recovery-key")
    if opens(vm, key):
        raise Failure("the recovery key still opens the root")
    log("reboot: the TPM2 still opens the root")
    check_boot(vm, vm.reboot())

    log("unenroll the TPM2")
    sdbootutil(vm, "sdbootutil unenroll --method tpm2")
    if tpm2_tokens(vm):
        raise Failure("a TPM2 slot is left")
    log("reboot: the new password")
    check_boot(vm, vm.reboot(), ("passphrase",))

    log("enroll the TPM2 again")
    sdbootutil(vm, f"RECOVERY_PIN={NEW}-pin sdbootutil enroll --method tpm2")
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())
