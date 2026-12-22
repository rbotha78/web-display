#!/usr/bin/env bash
# Push the current source and service files to a development device over SSH.
set -euo pipefail

restart_kiosk=0
if [[ ${1:-} == "--restart-kiosk" ]]; then
	restart_kiosk=1
	shift
fi
if [[ $# -ne 1 ]]; then
	echo "Usage: $0 [--restart-kiosk] webdebug@DEVICE_IP" >&2
	exit 2
fi
target="$1"
ssh_options=(-o StrictHostKeyChecking=yes -o BatchMode=yes)
root="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
files="${root}/image/stage-web-display/01-install/files"
stage="/tmp/web-display-push"

ssh "${ssh_options[@]}" "${target}" "rm -rf ${stage} && mkdir -p ${stage}"
scp "${ssh_options[@]}" -q -r "${root}/src/webdisplay" "${target}:${stage}/webdisplay"
manifest="${files}/install-manifest"
sources=()
install_commands=""
sudoers=""
while read -r mode source destination; do
	case "${mode}" in "" | "#"*) continue ;; esac
	sources+=("${files}/${source}")
	install_commands+="install -D -m ${mode} ${stage}/${source} ${destination}"$'\n'
	if [[ ${destination} == /etc/sudoers.d/* ]]; then
		sudoers+="visudo -cf ${stage}/${source}"$'\n'
	fi
done <"${manifest}"
scp "${ssh_options[@]}" -q "${sources[@]}" "${files}/debug-keys-action" \
	"${files}/web-display-debug-sudoers" "${target}:${stage}/"

ssh "${ssh_options[@]}" "${target}" "sudo -A sh -eu" <<EOF
rm -rf /usr/lib/python3/dist-packages/webdisplay
cp -a ${stage}/webdisplay /usr/lib/python3/dist-packages/webdisplay
${sudoers}${install_commands}# The development SSH-key helper belongs only on devices that still have debug access enabled.
if [ -e /etc/ssh/sshd_config.d/90-web-display-debug.conf ]; then
visudo -cf ${stage}/web-display-debug-sudoers
install -D -m 0755 ${stage}/debug-keys-action /usr/lib/web-display/debug-keys-action
install -m 0440 ${stage}/web-display-debug-sudoers /etc/sudoers.d/web-display-debug
fi
install -d -m 0700 /var/lib/web-display-network
rm -f /etc/X11/xorg.conf.d/20-web-display-fbdev.conf
rm -rf ${stage}
systemctl daemon-reload
nmcli general reload conf || true
systemctl enable web-display-network.service web-display-update-guard.service web-display-update-confirm.service web-display-bluetooth.service
# Apply the source-only BlueALSA drop-in without interrupting an already-correct daemon.
bluealsa_pid=\$(systemctl show -p MainPID --value bluealsa.service 2>/dev/null || echo 0)
if [ "\${bluealsa_pid:-0}" != 0 ] && tr '\0' ' ' < /proc/\${bluealsa_pid}/cmdline | grep -q a2dp-sink; then
	systemctl try-restart bluealsa.service
fi
# A development push replaces the base copy, so drop any installed update bundle.
rm -rf /var/lib/web-display-app/current /var/lib/web-display-app/current.tmp /var/lib/web-display-app/versions /var/lib/web-display-app/state.json
systemctl restart web-display.service
systemctl restart web-display-network.service
systemctl restart web-display-bluetooth.service
if [ "${restart_kiosk}" = 1 ]; then
	systemctl restart web-display-kiosk.service
fi
EOF
if [[ ${restart_kiosk} == 1 ]]; then
	echo "Pushed. The kiosk was restarted."
else
	echo "Pushed. The kiosk was not restarted; rerun with --restart-kiosk if kiosk code, its unit or the Xorg config changed."
fi
