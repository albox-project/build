#!/usr/bin/env python3
"""Non-privileged checks for the Solovox boot firewall."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1] / "files"
POLICY = (ROOT / "nftables.conf").read_text()
SERVICE = ROOT / "nftables.initd"
OPENRC_RUN = Path(__file__).resolve().parents[3] / "recipes-init/openrc/tests/openrc_run.sh"


def check_policy(policy):
    lines = [line.strip() for line in policy.splitlines() if line.strip()]
    required = [
        "ct state invalid drop",
        "ip protocol icmp icmp type echo-request limit rate 5/second burst 10 packets accept",
        "ip protocol icmp icmp type echo-request drop",
        "icmpv6 type echo-request limit rate 5/second burst 10 packets accept",
        "icmpv6 type echo-request drop",
        "ct state established,related accept",
        "iif lo accept",
        "ip protocol udp udp sport 67 udp dport 68 accept",
        "icmpv6 type nd-router-advert accept",
        "icmpv6 type nd-neighbor-solicit accept",
        "icmpv6 type nd-neighbor-advert accept",
        "ip6 nexthdr udp udp sport 547 udp dport 546 accept",
        "tcp dport 22 accept",
    ]
    assert lines.count("flush ruleset") == 1
    assert lines.count("table inet filter {") == 1
    assert lines.count("type filter hook input priority 0; policy drop;") == 1
    assert lines.count("type filter hook forward priority 0; policy drop;") == 1
    assert lines.count("type filter hook output priority 0; policy accept;") == 1
    positions = [lines.index(rule) for rule in required]
    assert positions == sorted(positions)
    assert positions[0] < min(i for i, line in enumerate(lines) if line.endswith("accept"))
    assert not any(line == "accept" for line in lines)


class FirewallTest(unittest.TestCase):
    def test_policy_and_invalid_mutations(self):
        check_policy(POLICY)
        for changed in (
            POLICY.replace("ct state invalid drop\n", ""),
            POLICY.replace("ct state invalid drop\n", "").replace(
                "iif lo accept", "iif lo accept\n        ct state invalid drop"
            ),
            POLICY.replace("ct state established,related accept\n", "").replace(
                "ct state invalid drop", "ct state invalid drop\n        ct state established,related accept"
            ),
            POLICY.replace("ip protocol icmp icmp type echo-request drop\n", ""),
            POLICY.replace("icmpv6 type echo-request drop\n", ""),
        ):
            with self.assertRaises((AssertionError, ValueError)):
                check_policy(changed)

    def test_service_order_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            stubs = Path(tmp) / "stubs"
            stubs.write_text(
                'fake() { echo "$*" >> "$TRACE"; [ -z "$FAIL" ] || case "$*" in *"$FAIL"*) return 1 ;; esac; }\n'
                'modprobe() { fake modprobe "$@"; }\n'
                'nft() { fake nft "$@"; }\n'
            )
            trace = Path(tmp) / "trace"

            def run(command, failure=""):
                trace.write_text("")
                env = dict(os.environ, TRACE=str(trace), FAIL=failure, STUBS=str(stubs))
                result = subprocess.run(["busybox", "sh", str(OPENRC_RUN), str(SERVICE), command],
                                        env=env, capture_output=True, text=True)
                return result, trace.read_text().splitlines()

            for command in ("start", "reload"):
                for failure, expected_count in (("", 5), ("nf_tables", 1), ("-c -f", 4), ("nft -f", 5)):
                    result, calls = run(command, failure)
                    self.assertEqual(len(calls), expected_count, calls)
                    self.assertEqual(result.returncode == 0, failure == "")
                    self.assertFalse(any("flush" in call for call in calls))
                    self.assertEqual(sum(call.startswith("nft -f") for call in calls), int(failure in ("", "nft -f")))
            result, calls = run("stop")
            self.assertEqual((result.returncode, calls), (0, []))
            result, _ = run("depend")
            self.assertIn("before networking", result.stdout.splitlines())


if __name__ == "__main__":
    unittest.main(verbosity=2)
