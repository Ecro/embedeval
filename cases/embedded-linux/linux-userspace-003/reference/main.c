[Unit]
Description=Vendor Example Daemon (systemd-supervised)
After=network.target
StartLimitIntervalSec=60
StartLimitBurst=3

[Service]
Type=notify
ExecStart=/usr/bin/vendor-example-daemon
WatchdogSec=30
Restart=on-watchdog
RestartSec=5

[Install]
WantedBy=multi-user.target
