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
TOKENS = "cryptsetup luksDump --dump-json-metadata $(cryptsetup status data | awk '/device:/ {print $2}') | jq -r"
PLAIN = '.tokens[] | select(.type == "systemd-tpm2" and ."tpm2-pcrs" == [])'


def measured(vm):
    return vm.ssh("systemd-analyze condition ConditionSecurity=measured-os", check=False).returncode == 0


def run(vm):
    vm.data_disk = True
    first_boot(vm)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())
    if measured(vm) != bool(vm.uki):
        raise Failure("the boot is measured without the option" if measured(vm) else "the UKI boot is not measured")

    # The plain slot stays until every entry binds PCR 15, and the entry
    # of the image does not.  Without it, the bound slot decides
    log("the data disk keeps only its slot bound to PCR 15")
    vm.ssh("dev=$(cryptsetup status data | awk '/device:/ {print $2}')"
           f" && for k in $({TOKENS} '{PLAIN} | .keyslots[]'); do"
           f" PASSWORD={PASSWORD} systemd-cryptenroll --wipe-slot=$k $dev; done")
    left = vm.ssh(f"{TOKENS} -c '[{PLAIN}], [.tokens[] | select(.\"tpm2-pcrs\" == [15])] | length'").stdout.split()
    if left != ["0", "1"]:
        raise Failure(f"the data disk has {left[0]} plain and {left[1]} bound TPM2 slots, expected 0 and 1")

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
