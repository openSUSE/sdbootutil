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
from vm import PASSWORD, Failure, check_boot, efivar, entry_id, log, select_uki


def enroll(vm):
    vm.ssh(f"CURRENT_PW={PASSWORD} sdbootutil enroll --method tpm2")


def entries(vm, kind, s=None):
    """The entry files of snapshot S, by default the running one: "uki"
    (version "<snapshot>.") or "plain" (version "<snapshot>_")."""
    s = s or snapshot(vm)
    match = f'startswith("{s}.")' if kind == "uki" else f'test("^{s}[_@]")'
    return vm.ssh("bootctl list --json=short 2> /dev/null"
                  f" | jq -r '.[] | select(.type == \"type1\" and (.version // \"\" | {match})) | .id'").stdout.split()


def booted_entry_stays(vm):
    """The entry of this boot is still there.  On MicroOS the first boot
    is the entry of snapshot 1, and combustion switches to snapshot 2"""
    ids = vm.ssh("bootctl list --json=short 2> /dev/null | jq -r '.[] | .id'").stdout.split()
    return entry_id(efivar(vm, "LoaderEntrySelected")) in [entry_id(i) for i in ids]


def run(vm):
    if not vm.uki:
        raise Failure("the uki_migrate scenario needs --uki")
    vm.uki_first_boot = False
    first_boot(vm)
    if default_is_uki(vm) or "uki" in tpm2_slots(vm):
        raise Failure("UKIs before UKI is set")
    # An older snapshot, with the entries of the kernel and the initrd.
    # Its boot is read-only, where create-import-pubring.service of
    # aaa_base fails to write /etc (aaa_base#222)
    vm.ssh("systemctl mask create-import-pubring.service")
    old = vm.ssh("snapper create -p -d 'before the UKIs'").stdout.strip()
    vm.ssh(f"sdbootutil add-all-kernels {old}")
    if not entries(vm, "plain", old):
        raise Failure(f"snapshot {old} has no entry")

    log(f'UKI="{vm.uki}", enroll')
    vm.ssh(select_uki(vm.uki))
    enroll(vm)
    if not default_is_uki(vm):
        raise Failure("the default entry is not a UKI after enroll")
    if not booted_entry_stays(vm):
        raise Failure("the booted entry is gone before the first UKI boot: no way back")
    log("reboot: a UKI")
    check_boot(vm, vm.reboot())
    check_uki(vm)
    if tpm2_slots(vm) != ["uki"]:
        raise Failure(f"the TPM2 slots after the first UKI boot: {tpm2_slots(vm)}")
    if entries(vm, "plain"):
        raise Failure(f"kernel and initrd entries after the first UKI boot: {entries(vm, 'plain')}")

    # Another snapshot keeps its entry.  Made again, it is of the kind that
    # the TPM2 opens
    if not entries(vm, "plain", old):
        raise Failure(f"snapshot {old} lost its entry with the change of kind")
    log(f"add-all-kernels {old}, the older snapshot")
    vm.ssh(f"sdbootutil add-all-kernels {old}")
    ukis = entries(vm, "uki", old)
    if not ukis or entries(vm, "plain", old):
        raise Failure(f"snapshot {old}: UKI entries {ukis}, kernel and initrd entries {entries(vm, 'plain', old)}")
    # Transactional systems predict the last working snapshots only, so
    # this one asks for the password
    transactional = vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro")
    log(f"reboot: the UKI of snapshot {old}, once")
    vm.ssh(f"bootctl set-oneshot {entry_id(ukis[0])}.conf")
    prompts = vm.reboot()
    if f"subvol=/@/.snapshots/{old}/snapshot" not in vm.ssh("findmnt -no OPTIONS /").stdout:
        raise Failure(f"snapshot {old} did not boot")
    if not transactional:
        check_boot(vm, prompts)
    # No check_boot: update-predictions fails on PCRs that the policy
    # does not have (#250)
    elif len(prompts) != 1 or "passphrase" not in prompts[0]:
        raise Failure(f"prompts on the console: {prompts}, expected the password")
    log("reboot: the default entry")
    check_boot(vm, vm.reboot())

    log('UKI="no", enroll')
    vm.ssh(select_uki("no"))
    enroll(vm)
    if not booted_entry_stays(vm):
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
