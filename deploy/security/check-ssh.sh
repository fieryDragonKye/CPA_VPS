#!/bin/sh
# Run with sh on Debian 13. No service reload, login attempt or firewall change.
set -eu
export LC_ALL=C
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
cp -R /etc/fail2ban "$work/f2b"
conf="$work/f2b"
# Replace only the filenames owned by these templates, inside the disposable copy.
rm -f "$conf/jail.d/90-cpa-ssh.local" "$conf/filter.d/sshd-password.conf"
cp ssh-temporary.local "$conf/jail.d/90-cpa-ssh.local"
fail2ban-client -c "$conf" -t
cp ../management-auth/90-cpa-ssh.local "$conf/jail.d/"
cp ../management-auth/sshd-password.conf "$conf/filter.d/"
fail2ban-client -c "$conf" -t
cat >"$work/events" <<'EOF'
Dec 15 17:10:00 test sshd-session[123]: Failed password for root from 192.0.2.5 port 55933 ssh2
Dec 15 17:10:01 test sshd[124]: Failed password for invalid user test from 192.0.2.5 port 55877 ssh2
Dec 15 17:10:02 test sshd-session[125]: Failed password for root from 2001:db8::1 port 55934 ssh2
Dec 15 17:10:03 test sshd-session[126]: Failed publickey for root from 192.0.2.5 port 55935 ssh2
Dec 15 17:10:04 test sshd-session[127]: Accepted password for root from 192.0.2.5 port 55936 ssh2
EOF
fail2ban-regex "$work/events" "$conf/filter.d/sshd-password.conf" >"$work/result"
grep -F '5 lines, 0 ignored, 3 matched, 2 missed' "$work/result"
