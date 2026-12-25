# Settings shared by the Albox services. Sourced by each /etc/init.d/albox-*.

supervisor=supervise-daemon
# Restart after 1 s, give up on the fifth exit within the period.
respawn_delay=1
respawn_max=4
respawn_period=60
retry=TERM/5/KILL/3
# What a service prints goes to syslog, with the service name.
output_logger="logger -t $RC_SVCNAME -p daemon.info"
error_logger=$output_logger

ALBOX_BUS=/run/albox/ipc-broker.sock
ALBOX_USER=albox-sys:albox-sys
