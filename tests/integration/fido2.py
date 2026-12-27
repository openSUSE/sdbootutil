# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A FIDO2 key (tests/integration-vm fido2 --fido2, a qemu canokey): the
# first boot enrolls it, and it opens the root.  Then with a PIN, typed
# at boot.  Then the TPM2 and the key together, when systemd has it

from enroll import fde_tpm2, first_boot
from vm import PASSWORD, Failure, check_boot, log


def tokens(vm):
    return vm.ssh('dev="$(cryptsetup status "$(findmnt -nvo SOURCE /)" | sed -n "s/^ *device: *//p")";'
                  ' cryptsetup luksDump --dump-json-metadata "$dev" | jq -c "[.tokens[]]"').stdout.strip()


def run(vm):
    if not vm.fido2:
        raise Failure("the fido2 scenario needs --fido2")
    vm.packages += ["libfido2-1", "libfido2-utils"]
    first_boot(vm, fde_tpm2().replace("store sdbootutil-enroll.tpm2 1", "store sdbootutil-enroll.fido2 1"))
    if '"systemd-fido2"' not in tokens(vm):
        raise Failure(f"no FIDO2 slot: {tokens(vm)}")
    log("reboot: the key opens the root")
    check_boot(vm, vm.reboot())

    # fido2-token reads the PIN from stdin without a terminal
    log("a PIN on the key, enroll fido2 again")
    vm.ssh(f'dev="$(fido2-token -L | cut -d: -f1 | head -1)"; printf "%s\\n%s\\n" {PASSWORD} {PASSWORD} | fido2-token -S "$dev"')
    vm.ssh(f"CURRENT_PW={PASSWORD} FIDO2_PIN={PASSWORD} sdbootutil enroll --method fido2")
    if '"fido2-clientPin-required":true' not in tokens(vm):
        raise Failure(f"the FIDO2 slot needs no PIN: {tokens(vm)}")
    log("reboot: the PIN of the key")
    check_boot(vm, vm.reboot(), expect=("PIN",))

    # systemd 263
    if vm.ssh("grep -qsa tpm2_fido2 /usr/lib*/systemd/libsystemd-shared-*.so", check=False).returncode != 0:
        log("skipped tpm2+fido2: systemd does not know it")
        return
    log("enroll tpm2+fido2")
    vm.ssh(f"CURRENT_PW={PASSWORD} FIDO2_PIN={PASSWORD} sdbootutil enroll --method tpm2+fido2")
    log("reboot: the TPM2 and the key")
    check_boot(vm, vm.reboot(), expect=("PIN",))
