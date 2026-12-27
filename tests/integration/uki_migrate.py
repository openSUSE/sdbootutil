# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# From the kernel and the initrd to UKIs, and back
# (tests/integration-vm uki_migrate --uki yes|local).  enroll makes the
# TPM2 slots and the entries for the new kind.  The TPM2 opens the root
# at every boot

from enroll import first_boot
from kernel import snapshot
from uki import check_uki, default_is_uki, is_uki_boot, tpm2_slots
from vm import PASSWORD, Failure, check_boot, log, select_uki


def enroll(vm):
    vm.ssh(f"CURRENT_PW={PASSWORD} sdbootutil enroll --method tpm2")


def entries(vm, kind):
    """The entry files of the running snapshot: "uki" (version
    "<snapshot>.") or "plain" (version "<snapshot>_")."""
    s = snapshot(vm)
    match = f'startswith("{s}.")' if kind == "uki" else f'test("^{s}[_@]")'
    return vm.ssh("bootctl list --json=short 2> /dev/null"
                  f" | jq -r '.[] | select(.type == \"type1\" and (.version // \"\" | {match})) | .id'").stdout.split()


def run(vm):
    if not vm.uki:
        raise Failure("the uki_migrate scenario needs --uki")
    vm.uki_first_boot = False
    first_boot(vm)
    if default_is_uki(vm) or "uki" in tpm2_slots(vm):
        raise Failure("UKIs before UKI is set")

    log(f'UKI="{vm.uki}", enroll')
    vm.ssh(select_uki(vm.uki))
    enroll(vm)
    if not default_is_uki(vm):
        raise Failure("the default entry is not a UKI after enroll")
    if not entries(vm, "plain"):
        raise Failure("the booted entry is gone before the first UKI boot: no way back")
    log("reboot: a UKI")
    check_boot(vm, vm.reboot())
    check_uki(vm)
    if tpm2_slots(vm) != ["uki"]:
        raise Failure(f"the TPM2 slots after the first UKI boot: {tpm2_slots(vm)}")
    if entries(vm, "plain"):
        raise Failure(f"kernel and initrd entries after the first UKI boot: {entries(vm, 'plain')}")

    log('UKI="no", enroll')
    vm.ssh(select_uki("no"))
    enroll(vm)
    if not entries(vm, "uki"):
        raise Failure("the booted UKI entry is gone before the first boot: no way back")
    log("reboot: the kernel and the initrd")
    check_boot(vm, vm.reboot())
    if default_is_uki(vm) or is_uki_boot(vm):
        raise Failure("still a UKI")
    if "uki" in tpm2_slots(vm):
        raise Failure(f"a UKI slot is left: {tpm2_slots(vm)}")
    left = entries(vm, "uki") + vm.ssh('ls "$(bootctl -p)/loader/addons" 2> /dev/null', check=False).stdout.split()
    if left:
        raise Failure(f"UKI entries or addons after the first boot: {left}")
