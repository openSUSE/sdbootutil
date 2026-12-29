# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A certificate import, as the cert-script of a package with its own
# key (a KMP, a kernel of another project).  At the next boot shim
# starts MokManager, that PCR 4 measures.  Nobody answers it, and the
# TPM2 must still open the root

from enroll import first_boot
from vm import Failure, check_boot, log

# The certificate of a package with its own key
CERT = ("openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=integration-mok"
        " -outform DER -out /root/mok.der -keyout /dev/null 2> /dev/null")


def run(vm):
    vm.packages += ["mokutil", "openssl"]
    first_boot(vm)

    log("mokutil --import: a certificate for MokManager")
    vm.ssh(CERT)
    vm.ssh("printf 'linux\\nlinux\\n' | mokutil --import /root/mok.der")
    if "integration-mok" not in vm.ssh("mokutil --list-new", check=False).stdout:
        raise Failure("mokutil --list-new has not the certificate")
    # In a package, the snapper plugin updates the predictions after it
    vm.ssh("sdbootutil update-predictions")
    if not vm.ssh("ls /var/lib/pcrlock.d/640-boot-loader-efi-application.pcrlock.d/mokmanager.pcrlock",
                  check=False).stdout:
        raise Failure("no MokManager in the prediction")

    log("reboot: through MokManager, no key pressed")
    prompts = vm.reboot()
    if "MokManager" not in vm.ssh("/usr/lib/systemd/systemd-pcrlock log 2> /dev/null").stdout:
        raise Failure("MokManager did not run")
    check_boot(vm, prompts)
