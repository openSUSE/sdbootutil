#!/bin/bash
# After tpm2-recovery-restore, the recovery token opens the devices only
# in the initrd.  So a temporary slot is added through it.  Its key goes
# to %user:cryptsetup, where systemd-cryptsetup looks for a password
set -euo pipefail

# The ids of the tokens or of the key slots ($1) in the JSON of luksDump
# on stdin.  The text of luksDump mixes stdout and stderr, and the
# initrd has no jq
ids() { sed -n "/^  \"$1\":{/,/^  }/s/^    \"\([0-9]*\)\":{\$/\1/p"; }

key=""
for dev in $(blkid -t TYPE=crypto_LUKS -o device); do
	# Most boots have nothing to do
	meta="$(cryptsetup luksDump --dump-json-metadata "$dev")"
	[[ "$meta" == *'"sdbootutil-recovery":true'* || "$meta" == *'"type":"sdbootutil-temp"'* ]] || continue
	recovery=""
	for id in $(ids tokens <<< "$meta"); do
		json="$(cryptsetup token export --token-id "$id" "$dev")"
		case "$json" in
			*'"type":"systemd-tpm2"'*)
				[[ "$json" != *'"sdbootutil-recovery":true'* ]] || recovery="$id"
				;;
			*'"type":"sdbootutil-temp"'*)
				# Left by a boot whose key is gone
				if [[ "$json" =~ \"keyslots\":\[\"([0-9]+)\" ]]; then
					cryptsetup luksKillSlot -q "$dev" "${BASH_REMATCH[1]}" < /dev/null &> /dev/null || \
						echo "Cannot remove the temporary slot ${BASH_REMATCH[1]} of $dev" >&2
				fi
				cryptsetup token remove --token-id "$id" "$dev" > /dev/null
				;;
		esac
	done
	[ -n "$recovery" ] || continue

	[ -n "$key" ] || key="$(head -c 32 /dev/urandom | base64 -w0)"
	before="$(cryptsetup luksDump --dump-json-metadata "$dev" | ids keyslots)"
	# The key is random, so a fast PBKDF is enough
	if ! cryptsetup luksAddKey -q --token-only --token-id "$recovery" --pbkdf pbkdf2 --pbkdf-force-iterations 1000 \
		"$dev" <(printf '%s' "$key") > /dev/null; then
		echo "The recovery token does not open $dev" >&2
		continue
	fi
	slot="$(cryptsetup luksDump --dump-json-metadata "$dev" | ids keyslots | grep -vxF -f <(echo "$before"))"
	printf '{"type":"sdbootutil-temp","keyslots":["%s"]}' "$slot" | cryptsetup token import "$dev" > /dev/null
	echo "Temporary slot $slot added to $dev"
done

[ -n "$key" ] || exit 0
# Keep the passwords already there: a list split by NUL
old="$(keyctl search @u user cryptsetup 2> /dev/null)" || old=""
id="$({ [ -z "$old" ] || { keyctl pipe "$old"; printf '\0'; }; printf '%s' "$key"; } | keyctl padd user cryptsetup @u)"
keyctl timeout "$id" 600
# The flag that starts sdbootutil-tpm2-recovery.service
mkdir -m 700 /run/sdbootutil 2> /dev/null || :
: > /run/sdbootutil/tpm2-recovery
