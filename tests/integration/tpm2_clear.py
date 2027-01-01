# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A new TPM2 (a cleared one, a new motherboard), without TPM2 recovery:
# the boot asks the password.  enroll with a new recovery PIN replaces
# the old slot, and the next boot asks nothing (man page, "Enroll again
# after a new TPM2")

from enroll import first_boot
from vm import ROOT, Failure, check_boot, log

PIN = "integration-recovery-pin"


def tpm2_slots(vm):
    return int(vm.ssh(f"cryptsetup luksDump --dump-json-metadata {ROOT}"
                      " | jq '[.tokens[] | select(.type == \"systemd-tpm2\")] | length'").stdout)


def run(vm):
    first_boot(vm)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())

    log("power cycle with a new TPM2: the password")
    check_boot(vm, vm.power_cycle(reset_tpm=True), ("passphrase",))

    log("enroll the TPM2 again, with a new recovery PIN")
    r = vm.ssh(f"RECOVERY_PIN={PIN} sdbootutil enroll --method tpm2", check=False)
    if r.returncode != 0:
        raise Failure(f"enroll failed: {r.stderr.strip()[-500:]}")
    if tpm2_slots(vm) != 1:
        raise Failure(f"{tpm2_slots(vm)} TPM2 slots, expected only the new one")

    log("reboot: the new TPM2 opens the root")
    check_boot(vm, vm.reboot())
