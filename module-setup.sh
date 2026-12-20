#!/bin/bash

check() {
    # Needed only for FIDO2 devices or a PCR 15 anchor.  255: only
    # when another module asks for it
    if [ -n "$hostonly" ]; then
        if ! grep -qs "fido2-device=\|tpm2-measure-pcr=yes" /etc/crypttab; then
            return 255
        fi
    fi

    return 0
}

depends() {
    # Extends PCR 15 (the volume keys too since systemd 262)
    echo systemd-pcrextend
    return 0
}

install() {
    inst_script "$moddir/measure-pcr-generator.sh" "/usr/lib/systemd/system-generators/measure-pcr-generator"
    inst_simple "$moddir/measure-pcr-pcrextend.conf" "$systemdsystemunitdir/systemd-pcrextend.socket.d/50-measure-pcr.conf"
    # Enabled by measure-pcr-generator, only with an anchor
    inst_simple "$moddir/measure-pcr-boundary.service" "$systemdsystemunitdir/measure-pcr-boundary.service"
    # After a TPM2 recovery (see sdbootutil tpm2-recovery-restore)
    inst_multiple blkid cryptsetup keyctl sed grep head base64
    inst_script "$moddir/tpm2-recovery-initrd.sh" "/usr/lib/sdbootutil/tpm2-recovery-initrd"
    inst_simple "$moddir/tpm2-recovery-initrd.service" "$systemdsystemunitdir/tpm2-recovery-initrd.service"
    $SYSTEMCTL -q --root "$initdir" enable tpm2-recovery-initrd.service
}
