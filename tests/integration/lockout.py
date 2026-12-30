# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A TPM2 in dictionary attack lockout: status says so, and enroll and
# update-predictions refuse with the hint.  The boot asks for the
# password after the PIN.  Once cleared, the PIN opens the root again

from enroll import fde_tpm2, first_boot
from pin import enroll
from vm import PASSWORD, Failure, check_boot, log

TPM = "TPM2TOOLS_TCTI=device:/dev/tpmrm0"


def lock_out(vm):
    """Wrong passwords on a sealed object, after a DA limit of 2 tries."""
    vm.ssh(f"cd /root && {TPM} tpm2_dictionarylockout -s -n 2 -t 3600 -l 3600 && "
           f"{TPM} tpm2_createprimary -Q -c p.ctx && "
           f"echo secret | {TPM} tpm2_create -Q -C p.ctx -p good -i- -u k.pub -r k.priv && "
           f"{TPM} tpm2_load -Q -C p.ctx -u k.pub -r k.priv -c k.ctx")
    for _ in range(3):
        vm.ssh(f"cd /root && {TPM} tpm2_unseal -Q -c k.ctx -p wrong", check=False)
    vm.ssh(f"{TPM} tpm2_flushcontext -t")


def refuses(vm, cmd):
    r = vm.ssh(f"{cmd} 2>&1", check=False)
    if r.returncode == 0 or "in lockout" not in r.stdout:
        raise Failure(f"'{cmd}' in lockout: exit {r.returncode}, {r.stdout.strip()[-200:]}")


def run(vm):
    first_boot(vm, fde_tpm2(f"tpm2+pin {PASSWORD}"))
    log("reboot: the TPM2 PIN of the first boot")
    check_boot(vm, vm.reboot(), expect=("PIN",))

    log("wrong passwords until the lockout")
    lock_out(vm)
    if "IN LOCKOUT" not in vm.ssh("sdbootutil status").stdout:
        raise Failure("status does not say the lockout")
    refuses(vm, "sdbootutil update-predictions")
    refuses(vm, f"CURRENT_PW={PASSWORD} PIN={PASSWORD} sdbootutil enroll --method tpm2+pin")

    # The boot service fails with the hint, as update-predictions does
    log("reboot: the PIN fails, the password opens the root")
    prompts = vm.reboot()
    refuses(vm, "journalctl -b -o cat -u sdbootutil-update-predictions.service; ! :")
    vm.ssh("systemctl reset-failed sdbootutil-update-predictions.service")
    check_boot(vm, prompts, expect=("PIN", "passphrase"))

    log("clear the lockout")
    vm.ssh(f"{TPM} tpm2_dictionarylockout -c")
    if "IN LOCKOUT" in vm.ssh("sdbootutil status").stdout:
        raise Failure("status still says the lockout")
    vm.ssh("sdbootutil update-predictions")
    enroll(vm, "tpm2+pin")
    log("reboot: the TPM2 PIN")
    check_boot(vm, vm.reboot(), expect=("PIN",))
