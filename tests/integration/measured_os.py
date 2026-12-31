# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A measured boot: systemd.tpm2_measured_os=yes on kernel and initrd
# entries, or UKIs (--uki).  The TPM2 opens the root and a data disk.
# The data disk opens after the initrd, before PCR 15 gets the machine
# ID and the file systems

from enroll import first_boot
from vm import PASSWORD, Failure, check_boot, log

OPTION = "systemd.tpm2_measured_os=yes"
PLAIN = '.tokens[] | select(.type == "systemd-tpm2" and ."tpm2-pcrs" == [])'


def measured(vm):
    return vm.ssh("systemd-analyze condition ConditionSecurity=measured-os", check=False).returncode == 0


def keep_bound(vm, name):
    """Wipe the plain TPM2 slots of the device NAME.  They stay until
    every entry binds PCR 15, and the entry of the image does not.
    Without them, the bound slot decides."""
    log(f"{name} keeps only its slot bound to PCR 15")
    dev = f"$(cryptsetup status {name} | awk '/device:/ {{print $2}}')"
    tokens = f"cryptsetup luksDump --dump-json-metadata {dev} | jq -r"
    vm.ssh(f"for k in $({tokens} '{PLAIN} | .keyslots[]'); do"
           f" PASSWORD={PASSWORD} systemd-cryptenroll --wipe-slot=$k {dev}; done")
    left = vm.ssh(f"{tokens} -c '[{PLAIN}], [.tokens[] | select(.\"tpm2-pcrs\" == [15])] | length'").stdout.split()
    if left != ["0", "1"]:
        raise Failure(f"{name} has {left[0]} plain and {left[1]} bound TPM2 slots, expected 0 and 1")


def measured_boots(vm):
    """Two measured boots, that the TPM2 opens.  Kernel and initrd
    entries get the option first."""
    if not vm.uki:
        log(f"add {OPTION} to the entries")
        vm.ssh(f"grep -q . /etc/kernel/cmdline && sed -i 's/$/ {OPTION}/' /etc/kernel/cmdline"
               " && sdbootutil update-all-entries")
    log("reboot: the first measured boot")
    check_boot(vm, vm.reboot())
    if not measured(vm):
        raise Failure("the boot is not measured")
    log("reboot: the next measured boot")
    check_boot(vm, vm.reboot())


def run(vm):
    vm.data_disk = True
    first_boot(vm)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())
    if measured(vm) != bool(vm.uki):
        raise Failure("the boot is measured without the option" if measured(vm) else "the UKI boot is not measured")
    keep_bound(vm, "data")
    measured_boots(vm)
