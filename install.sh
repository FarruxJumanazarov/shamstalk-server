#!/bin/sh
# Shams Talk server: installs as a system service (Debian, Ubuntu and others with systemd).
#   sudo ./install.sh                       questions one by one
#   sudo ./install.sh --name "Friends" --room "Friends" --port 10450 --admin ali --lang en --yes
# Every option is passed to: shamstalk-server setup
set -e
APP=/opt/shamstalk-server
DATA=/var/lib/shamstalk
BIN=/usr/local/bin/shamstalk-server
UNIT=/etc/systemd/system/shamstalk-server.service
HERE=$(cd "$(dirname "$0")" && pwd)

if [ "$(id -u)" != "0" ]; then
    echo "Run as root: sudo ./install.sh"
    exit 1
fi
if ! command -v systemctl >/dev/null 2>&1; then
    echo "systemd was not found. Run the server by hand: python3 app/shamstalk_server.py run --wd /some/folder"
    exit 1
fi

PORT=10450
prev=""
for a in "$@"; do
    if [ "$prev" = "--port" ]; then PORT="$a"; fi
    prev="$a"
done
if [ -f "$DATA/shams_server.ini" ]; then
    p=$(sed -n 's/^port *= *//p' "$DATA/shams_server.ini" | head -n 1)
    [ -n "$p" ] && PORT="$p"
fi

echo "Installing what the server needs (Python)..."
if command -v apt-get >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv python3-pip >/dev/null
elif command -v dnf >/dev/null 2>&1; then
    dnf install -y -q python3 python3-pip >/dev/null
elif command -v yum >/dev/null 2>&1; then
    yum install -y -q python3 python3-pip >/dev/null
fi

if ! id shamstalk >/dev/null 2>&1; then
    useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin shamstalk 2>/dev/null || \
        useradd -r -d "$DATA" -s /sbin/nologin shamstalk
fi
mkdir -p "$APP/app" "$DATA"
cp "$HERE"/app/*.py "$APP/app/"
cp "$HERE/requirements.txt" "$APP/"
echo "Installing Python libraries (a minute or two)..."
if [ ! -x "$APP/venv/bin/python" ]; then
    python3 -m venv "$APP/venv"
fi
"$APP/venv/bin/pip" install -q --upgrade pip >/dev/null
# NumPy 2.4 and newer need SSE4.2 and POPCNT; a VPS's plain virtual processor often hides them
CONS=""
if grep -q "^flags" /proc/cpuinfo 2>/dev/null && ! { grep -qw sse4_2 /proc/cpuinfo && grep -qw popcnt /proc/cpuinfo; }; then
    echo "numpy<2.4" > "$APP/constraints.txt"
    CONS="-c $APP/constraints.txt"
    echo "This processor has no SSE4.2 or POPCNT: NumPy 2.3 is installed (newer NumPy needs them)."
fi
"$APP/venv/bin/pip" install -q -r "$APP/requirements.txt" $CONS

cat > "$BIN" <<EOS
#!/bin/sh
exec $APP/venv/bin/python $APP/app/shamstalk_server.py "\$@" --wd $DATA
EOS
chmod 755 "$BIN"
chown -R shamstalk:shamstalk "$DATA"
chmod 750 "$DATA"

cat > "$UNIT" <<EOS
[Unit]
Description=Shams Talk server
After=network-online.target
Wants=network-online.target

[Service]
User=shamstalk
Group=shamstalk
WorkingDirectory=$DATA
ExecStart=$APP/venv/bin/python -u $APP/app/shamstalk_server.py run --wd $DATA
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=$DATA
# room computer: folders the administrators allow (u+) are read whoever owns them; reading only, nothing else
AmbientCapabilities=CAP_DAC_READ_SEARCH
CapabilityBoundingSet=CAP_DAC_READ_SEARCH

[Install]
WantedBy=multi-user.target
EOS
systemctl daemon-reload
systemctl enable shamstalk-server >/dev/null 2>&1

open_fw() {
    if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
        ufw allow "$1"/tcp >/dev/null && ufw allow "$1"/udp >/dev/null && echo "ufw: port $1 TCP and UDP opened"
    elif command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
        firewall-cmd -q --permanent --add-port="$1"/tcp && firewall-cmd -q --permanent --add-port="$1"/udp && \
            firewall-cmd -q --reload && echo "firewalld: port $1 TCP and UDP opened"
    fi
}
open_fw "$PORT"

"$BIN" setup "$@"
p=$(sed -n 's/^port *= *//p' "$DATA/shams_server.ini" | head -n 1)
[ -n "$p" ] && [ "$p" != "$PORT" ] && open_fw "$p"
u=$(sed -n 's/^udp_port *= *//p' "$DATA/shams_server.ini" | head -n 1)
[ -n "$u" ] && [ "$u" != "0" ] && open_fw "$u"
systemctl restart shamstalk-server
echo ""
echo "If your provider has an outside firewall (Hetzner, Timeweb, Aeza and others), open port $p TCP and UDP there too."
echo "Commands: shamstalk-server help"
