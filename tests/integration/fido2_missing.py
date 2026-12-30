# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A boot without the FIDO2 key (tests/integration-vm fido2_missing
# --fido2): the password opens the root after the token timeout.  With
# the key back, the key opens it again

from enroll import fde_tpm2, first_boot
from vm import Failure, check_boot, log


def run(vm):
    if not vm.fido2:
        raise Failure("the fido2_missing scenario needs --fido2")
    vm.packages += ["libfido2-1", "libfido2-utils"]
    first_boot(vm, fde_tpm2("fido2 1"))
    log("reboot: the key opens the root")
    check_boot(vm, vm.reboot())

    log("reboot: no key, the password")
    vm.monitor("device_del canokey")
    check_boot(vm, vm.reboot(), expect=("passphrase",))

    log("reboot: the key is back")
    vm.monitor(f"device_add canokey,id=canokey,file={vm.work}/canokey")
    check_boot(vm, vm.reboot())
