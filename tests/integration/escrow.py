# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# Escrow: the first boot escrows the recovery key and the recovery PIN,
# and shows none.  The escrow service is the host, with a key made for
# the run.  Its secrets open the root and update the policy

import base64
import json
import subprocess

from enroll import first_boot
from vm import Failure, check_boot, log

# Keeps a copy of each record: sdbootutil drops the payload after the hook
HOOK = r"""# TEST ONLY: an escrow hook that keeps the records
mkdir -p /usr/lib/sdbootutil
cat > /usr/lib/sdbootutil/escrow-hook <<'EOF'
#!/bin/sh
mkdir -p /var/lib/integration-escrow
cp "$1" /var/lib/integration-escrow/
echo "receipt-${1##*/}"
EOF
chmod 755 /usr/lib/sdbootutil/escrow-hook
"""


def escrow_key(vm):
    key, cert = f"{vm.work}/escrow-key.pem", f"{vm.work}/escrow.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-384", "-nodes",
                    "-subj", "/CN=integration escrow", "-days", "2", "-keyout", key, "-out", cert],
                   check=True, capture_output=True)
    return key, open(cert).read()


def secret(vm, key, kind):
    """The secret of the kept record of KIND, decrypted on the host."""
    out = vm.ssh(f"jq -c 'select(.type == \"{kind}\")' /var/lib/integration-escrow/*.json").stdout.split()
    if not out:
        raise Failure(f"no {kind} record reached the hook")
    payload = base64.b64decode(json.loads(out[-1])["payload"])
    plain = subprocess.run(["openssl", "cms", "-decrypt", "-binary", "-inform", "DER", "-inkey", key],
                           input=payload, capture_output=True, check=True).stdout
    return json.loads(plain)[kind]


def run(vm):
    key, vm.files["escrow.pem"] = escrow_key(vm)
    vm.snippet += HOOK
    # Escrow needs it, but sdbootutil does not require it
    vm.packages.append("openssl")
    first_boot(vm)

    if vm.ssh("ls /run/issue.d/90-recovery-key* 2> /dev/null", check=False).stdout.strip():
        raise Failure("the recovery key is shown, not only escrowed")
    left = vm.ssh("jq -r 'select(.payload or (.receipt | not)) | .type' /var/lib/sdbootutil/escrow/*.json").stdout.split()
    if left:
        raise Failure(f"records with a payload or no receipt: {left}")

    log("the escrowed recovery key opens the root")
    rk = secret(vm, key, "recovery-key")
    r = vm.ssh(f"printf %s '{rk}' | cryptsetup open --test-passphrase --key-file=- "
               '"$(cryptsetup status "$(findmnt -nvo SOURCE /)" | sed -n "s/^ *device: *//p")"', check=False)
    if r.returncode != 0:
        raise Failure("the escrowed recovery key does not open the root")

    log("the escrowed recovery PIN updates the policy")
    pin = secret(vm, key, "recovery-pin")
    r = vm.ssh(f"RECOVERY_PIN='{pin}' sdbootutil update-predictions --force > /root/predict.log 2>&1"
               " || { tail -5 /root/predict.log; exit 1; }", check=False)
    if r.returncode != 0:
        raise Failure(f"update-predictions with the escrowed recovery PIN: {r.stdout.strip()}")
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())
