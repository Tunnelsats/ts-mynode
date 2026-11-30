#!/usr/bin/env python3
"""Unit tests for the MyNode App SDK v2 package structure, version bumper, and repo hygiene."""

import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import check_mynode_app  # noqa: E402


class TestMyNodeAppSDK(unittest.TestCase):
    def test_validate_repository_mynode_app(self):
        app_dir = REPO_ROOT / "mynode_app" / "tunnelsats"
        errors, warnings = check_mynode_app.check_mynode_app(str(app_dir))
        self.assertEqual(errors, [], f"Unexpected MyNode SDK validation errors: {errors}")
        self.assertEqual(warnings, [], f"Unexpected MyNode SDK validation warnings: {warnings}")

    def test_detects_port_mismatch_and_invalid_schema(self):
        src_app = REPO_ROOT / "mynode_app" / "tunnelsats"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_app = pathlib.Path(tmp) / "tunnelsats"
            shutil.copytree(src_app, tmp_app)
            manifest_path = tmp_app / "tunnelsats.json"
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["http_port"] = 9999
            data["sdk_version"] = 1
            manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

            errors, _warnings = check_mynode_app.check_mynode_app(str(tmp_app))
            self.assertTrue(any("sdk_version" in e for e in errors))
            self.assertTrue(any("9999" in e or "http_port=8739" in e for e in errors))

    def test_bump_version_updates_both_manifests(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = pathlib.Path(tmp)
            (tmp_root / "scripts").mkdir(parents=True)
            (tmp_root / "mynode_app" / "tunnelsats").mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "scripts" / "bump_version.py", tmp_root / "scripts" / "bump_version.py")
            shutil.copy2(REPO_ROOT / "version.json", tmp_root / "version.json")
            shutil.copy2(
                REPO_ROOT / "mynode_app" / "tunnelsats" / "tunnelsats.json",
                tmp_root / "mynode_app" / "tunnelsats" / "tunnelsats.json",
            )

            proc = subprocess.run(
                [sys.executable, str(tmp_root / "scripts" / "bump_version.py"), "0.2.0"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("0.2.0", proc.stdout)
            v_data = json.loads((tmp_root / "version.json").read_text(encoding="utf-8"))
            m_data = json.loads(
                (tmp_root / "mynode_app" / "tunnelsats" / "tunnelsats.json").read_text(encoding="utf-8")
            )
            self.assertEqual(v_data["version"], "0.2.0")
            self.assertEqual(v_data["semver"], "0.2.0")
            self.assertEqual(m_data["latest_version"], "v0.2.0")
            self.assertTrue(m_data["download_source_sha256"].startswith("v0.2.0 "))

    def test_zero_em_dashes_across_repository(self):
        text_exts = {
            ".py", ".sh", ".md", ".html", ".css", ".js", ".json",
            ".yml", ".yaml", ".conf", ".service", ".bats", ".txt",
        }
        offenders = []
        for path in REPO_ROOT.rglob("*"):
            if ".git" in path.parts or not path.is_file():
                continue
            if path.suffix.lower() in text_exts or path.name in ("LICENSE", ".gitignore"):
                content = path.read_text(encoding="utf-8")
                if "\u2014" in content:
                    offenders.append(str(path.relative_to(REPO_ROOT)))
        self.assertEqual(offenders, [], f"Found forbidden U+2014 em dashes in: {offenders}")

    def test_mynode_version_tracking_and_readme_branding(self):
        for rel in (
            "scripts/deploy_mynode.sh",
            "mynode_app/tunnelsats/scripts/install_tunnelsats.sh",
            "mynode_app/tunnelsats/scripts/pre_tunnelsats.sh",
            "mynode_app/tunnelsats/scripts/uninstall_tunnelsats.sh",
        ):
            content = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("/home/bitcoin/.mynode/tunnelsats_version", content, f"Missing version file in {rel}")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("ts_logo_rectangle.svg", readme)
        self.assertIn("myNode is a trademark of MyNode LLC", readme)

    def test_mynode_app_zero_sudo_and_session_auth_contract(self):
        app_dir = REPO_ROOT / "mynode_app" / "tunnelsats"
        nginx_conf = (app_dir / "nginx" / "https_tunnelsats.conf").read_text(encoding="utf-8")
        self.assertGreaterEqual(nginx_conf.count("include /etc/nginx/mynode/mynode_session_auth.conf;"), 2)
        self.assertGreaterEqual(nginx_conf.count("auth_request /mynode_auth_check;"), 2)
        self.assertIn("proxy_set_header Cookie $mynode_proxy_cookie;", nginx_conf)

        svc_text = (app_dir / "tunnelsats.service").read_text(encoding="utf-8")
        self.assertNotIn("ExecStopPost", svc_text)
        self.assertNotIn("wait_on_lnd.sh", svc_text)
        self.assertNotIn("wait_on_bitcoin.sh", svc_text)

        pre_text = (app_dir / "scripts" / "pre_tunnelsats.sh").read_text(encoding="utf-8")
        uninstall_text = (app_dir / "scripts" / "uninstall_tunnelsats.sh").read_text(encoding="utf-8")
        self.assertNotIn("NOPASSWD", pre_text)
        self.assertNotIn("env_keep", pre_text)
        self.assertNotIn("chown -R", pre_text)
        self.assertNotIn("sudo ", uninstall_text)

        for script_name in ("reconcile_mynode.sh", "tunnelsats.sh"):
            root_copy = app_dir / "root_scripts" / script_name
            repo_copy = REPO_ROOT / "scripts" / script_name
            self.assertTrue(root_copy.is_file(), f"Missing root_scripts/{script_name}")
            self.assertEqual(
                root_copy.read_bytes(),
                repo_copy.read_bytes(),
                f"root_scripts/{script_name} drifted from scripts/{script_name}",
            )

    def test_reconcile_mynode_rejects_hooks_converges_and_orders_killswitch_first(self):
        reconciler = REPO_ROOT / "scripts" / "reconcile_mynode.sh"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            data_dir = tmp_path / "tunnelsats"
            wg_dir = tmp_path / "wireguard"
            run_dir = tmp_path / "run"
            data_dir.mkdir(mode=0o700)
            wg_dir.mkdir(mode=0o700)
            run_dir.mkdir(mode=0o755)

            conf_path = data_dir / "tunnelsatsv2.conf"
            lnd_extra = tmp_path / "lnd_extra_config.conf"
            lnd_main = tmp_path / "lnd.conf"
            lnd_main.write_text("[Application Options]\n[Tor]\n", encoding="utf-8")
            managed_inv = tmp_path / "managed.json"
            status_out = run_dir / "reconcile-status.json"
            lock_file = run_dir / "reconcile.lock"

            order_log = tmp_path / "order.log"
            mock_ts = tmp_path / "mock_ts.sh"
            mock_ts.write_text(
                f"""#!/usr/bin/env bash
if [ -f "{lnd_extra}" ] && grep -q "BEGIN TUNNELSATS" "{lnd_extra}"; then
  echo "ts_after_extra" >> "{order_log}"
else
  echo "ts_before_extra" >> "{order_log}"
fi
echo "ts:$*" >> "{order_log}"
exit 0
""",
                encoding="utf-8",
            )
            mock_ts.chmod(0o755)

            mock_sys = tmp_path / "mock_systemctl.sh"
            mock_sys.write_text(
                f"""#!/usr/bin/env bash
if [ "$1" = "is-active" ]; then
  exit 0
fi
if [ "$1" = "show" ]; then
  echo "ControlGroup=/tunnelsats.slice/lnd.service"
  echo "DropInPaths=/etc/systemd/system/lnd.service.d/tunnelsats-managed.conf"
  echo "NeedDaemonReload=no"
  exit 0
fi
echo "systemctl:$*" >> "{order_log}"
exit 0
""",
                encoding="utf-8",
            )
            mock_sys.chmod(0o755)

            env = dict(os.environ)
            env.update(
                {
                    "TUNNELSATS_TEST_MODE": "1",
                    "TUNNELSATS_DATA_DIR": str(data_dir),
                    "TUNNELSATS_CONF_PATH": str(conf_path),
                    "TUNNELSATS_APP_CONFIG": str(data_dir / "config.json"),
                    "LND_EXTRA_CONFIG": str(lnd_extra),
                    "LND_MAIN_CONFIG": str(lnd_main),
                    "WG_DIR": str(wg_dir),
                    "WG_CONF_DST": str(wg_dir / "tunnelsatsv2.conf"),
                    "MANAGED_INVENTORY": str(managed_inv),
                    "RECONCILE_STATUS_FILE": str(status_out),
                    "RECONCILE_LOCK_FILE": str(lock_file),
                    "TS_SH_BIN": str(mock_ts),
                    "SYSTEMCTL_BIN": str(mock_sys),
                }
            )

            # 1. Reject PostUp hook even when managed.json is already "installed"
            managed_inv.write_text(
                json.dumps({"schema": 1, "state": "installed", "profile": "mynode", "impl": "lnd", "unit": "lnd.service"}),
                encoding="utf-8",
            )
            bad_conf = """[Interface]
PrivateKey = AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
Address = 10.9.0.42/32
PostUp = touch /tmp/should_never_run
# Server: eu1.tunnelsats.com
# Port Forwarding: 34567

[Peer]
PublicKey = BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=
Endpoint = eu1.tunnelsats.com:51820
AllowedIPs = 0.0.0.0/0, ::/0
"""
            conf_path.write_text(bad_conf, encoding="utf-8")
            conf_path.chmod(0o600)
            res_bad = subprocess.run(["/bin/bash", str(reconciler), "apply"], env=env, capture_output=True, text=True)
            self.assertEqual(res_bad.returncode, 8, f"Expected hook rejection: {res_bad.stderr}")
            self.assertFalse((wg_dir / "tunnelsatsv2.conf").exists())

            # 2. First-time apply runs tunnelsats.sh BEFORE inserting lnd_extra_config.conf
            managed_inv.unlink()
            good_conf = """[Interface]
PrivateKey = AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
Address = 10.9.0.42/32
DNS = 8.8.8.8
# Server: eu1.tunnelsats.com
# Port Forwarding: 34567

[Peer]
PublicKey = BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=
Endpoint = eu1.tunnelsats.com:51820
AllowedIPs = 0.0.0.0/0, ::/0
PersistentKeepalive = 25
"""
            conf_path.write_text(good_conf, encoding="utf-8")
            conf_path.chmod(0o600)
            res_first = subprocess.run(["/bin/bash", str(reconciler), "apply"], env=env, capture_output=True, text=True)
            self.assertEqual(res_first.returncode, 0, res_first.stderr)
            log_lines = order_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("ts_before_extra", log_lines)
            self.assertNotIn("ts_after_extra", log_lines)

            # 3. Converged boot-sync performs ZERO systemctl restarts
            managed_inv.write_text(
                json.dumps({"schema": 1, "state": "installed", "profile": "mynode", "impl": "lnd", "unit": "lnd.service"}),
                encoding="utf-8",
            )
            # First apply to populate WG_CONF_DST and lnd_extra_config.conf
            res_conv1 = subprocess.run(["/bin/bash", str(reconciler), "apply"], env=env, capture_output=True, text=True)
            self.assertEqual(res_conv1.returncode, 0, res_conv1.stderr)
            lnd_main.write_text(
                "[Application Options]\nlisten=0.0.0.0:9735\nexternalhosts=eu1.tunnelsats.com:34567\n[Tor]\ntor.skip-proxy-for-clearnet-targets=true\ntor.streamisolation=false\n",
                encoding="utf-8",
            )
            order_log.write_text("", encoding="utf-8")
            res_boot = subprocess.run(["/bin/bash", str(reconciler), "boot-sync"], env=env, capture_output=True, text=True)
            self.assertEqual(res_boot.returncode, 0, res_boot.stderr)
            self.assertEqual(order_log.read_text(encoding="utf-8").strip(), "", "Expected zero restarts on converged boot-sync")

            # 4. CLI restore persists desired="tor-only" so subsequent boot-sync does not re-enable VPN
            res_rest = subprocess.run(["/bin/bash", str(reconciler), "restore"], env=env, capture_output=True, text=True)
            self.assertEqual(res_rest.returncode, 0, res_rest.stderr)
            desired_doc = json.loads((data_dir / "desired-state.json").read_text(encoding="utf-8"))
            self.assertEqual(desired_doc["desired"], "tor-only")
            self.assertNotIn("BEGIN TUNNELSATS", lnd_extra.read_text(encoding="utf-8"))

            res_boot_after_restore = subprocess.run(["/bin/bash", str(reconciler), "boot-sync"], env=env, capture_output=True, text=True)
            self.assertEqual(res_boot_after_restore.returncode, 0, res_boot_after_restore.stderr)
            self.assertNotIn("BEGIN TUNNELSATS", lnd_extra.read_text(encoding="utf-8"))

            # 5. CLI apply after restore updates desired="active" so boot-sync preserves active tunnel
            managed_inv.unlink(missing_ok=True)
            res_reapply = subprocess.run(["/bin/bash", str(reconciler), "apply"], env=env, capture_output=True, text=True)
            self.assertEqual(res_reapply.returncode, 0, res_reapply.stderr)
            self.assertEqual(json.loads((data_dir / "desired-state.json").read_text(encoding="utf-8"))["desired"], "active")

            # 6. cmd_status requires state == "installed" in managed.json
            managed_inv.write_text(json.dumps({"schema": 1, "state": "installing"}), encoding="utf-8")
            res_st_installing = subprocess.run(["/bin/bash", str(reconciler), "status"], env=env, capture_output=True, text=True)
            self.assertEqual(res_st_installing.returncode, 0)
            self.assertFalse(json.loads(res_st_installing.stdout)["managed_installed"])

            # 7. Fast-path apply fails closed before writing lnd_extra_config.conf when killswitch fails to start
            lnd_extra.write_text("", encoding="utf-8")
            managed_inv.write_text(
                json.dumps({"schema": 1, "state": "installed", "profile": "mynode", "impl": "lnd", "unit": "lnd.service"}),
                encoding="utf-8",
            )
            mock_sys_fail_ks = tmp_path / "mock_systemctl_fail_ks.sh"
            mock_sys_fail_ks.write_text(
                "#!/bin/bash\n"
                "if [ \"${1:-}\" = \"is-active\" ] && [ \"${3:-}\" = \"tunnelsats-killswitch.service\" ]; then exit 3; fi\n"
                "if [ \"${1:-}\" = \"restart\" ] && [ \"${2:-}\" = \"tunnelsats-killswitch.service\" ]; then exit 1; fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            mock_sys_fail_ks.chmod(0o755)
            env_fail = dict(env)
            env_fail["SYSTEMCTL_BIN"] = str(mock_sys_fail_ks)
            res_ks_fail = subprocess.run(["/bin/bash", str(reconciler), "apply"], env=env_fail, capture_output=True, text=True)
            self.assertNotEqual(res_ks_fail.returncode, 0)
            self.assertNotIn("BEGIN TUNNELSATS", lnd_extra.read_text(encoding="utf-8"))
            self.assertEqual(json.loads(status_out.read_text(encoding="utf-8"))["status"], "error")

            # 8. scripts/tunnelsats.sh keeps /run/tunnelsats at 0755 (never 0700)
            ts_sh_text = (REPO_ROOT / "scripts" / "tunnelsats.sh").read_text(encoding="utf-8")
            self.assertNotIn('install -d -m 0700 "$stage_dir"', ts_sh_text)
            self.assertIn('install -d -m 0755 "$stage_dir"', ts_sh_text)

    @staticmethod
    def _extract_nft_chain(ruleset: str, chain_name: str) -> str:
        pattern = re.compile(
            rf"\bchain\s+{re.escape(chain_name)}\s*\{{(.*?)\n\t\}}",
            re.DOTALL,
        )
        match = pattern.search(ruleset)
        if not match:
            raise AssertionError(f"Chain {chain_name!r} not found in rendered ruleset")
        return match.group(1)

    def test_tunnelsats_sh_v351_parity_and_managed_symmetric_reply_ruleset(self):
        repo_ts = REPO_ROOT / "scripts" / "tunnelsats.sh"
        root_ts = REPO_ROOT / "mynode_app" / "tunnelsats" / "root_scripts" / "tunnelsats.sh"

        self.assertTrue(repo_ts.is_file(), "Missing scripts/tunnelsats.sh")
        self.assertTrue(root_ts.is_file(), "Missing mynode_app/tunnelsats/root_scripts/tunnelsats.sh")
        self.assertEqual(
            repo_ts.read_bytes(),
            root_ts.read_bytes(),
            "scripts/tunnelsats.sh and mynode_app/tunnelsats/root_scripts/tunnelsats.sh must match byte-for-byte",
        )
        self.assertTrue(os.access(repo_ts, os.X_OK), "scripts/tunnelsats.sh must be executable")
        self.assertTrue(os.access(root_ts, os.X_OK), "root_scripts/tunnelsats.sh must be executable")

        ts_text = repo_ts.read_text(encoding="utf-8")
        self.assertIn('VERSION="3.5.1"', ts_text)
        self.assertIn('TS_M_REPLY_MARK="0x04000000"', ts_text)

        reply_bypass = (
            "ct state established,related ct direction reply "
            "ct mark and 0xff000000 == 0x04000000 return"
        )
        slice_expr = 'socket cgroupv2 level 1 "tunnelsats.slice"'

        # Real execution of ts_m_render_ruleset in standard mode (6 slice rules)
        res_std = subprocess.run(
            [
                "/bin/bash",
                "-c",
                'set -euo pipefail; source "$1"; ts_m_render_ruleset "tunnelsats.slice" 1 "9735, 9736"',
                "_",
                str(repo_ts),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        std_ruleset = res_std.stdout
        self.assertEqual(
            std_ruleset.count(slice_expr),
            6,
            f"Expected 6 tunnelsats.slice rules in standard mode, got {std_ruleset.count(slice_expr)}",
        )

        out_chain = self._extract_nft_chain(std_ruleset, "out")
        out6_chain = self._extract_nft_chain(std_ruleset, "out6")
        kill_chain = self._extract_nft_chain(std_ruleset, "kill")
        in_chain = self._extract_nft_chain(std_ruleset, "in")

        self.assertIn(reply_bypass, out_chain)
        self.assertLess(out_chain.index(reply_bypass), out_chain.index(slice_expr))
        self.assertIn(reply_bypass, out6_chain)
        self.assertLess(out6_chain.index(reply_bypass), out6_chain.index("ip6 daddr != @lan6 counter drop"))
        self.assertIn(reply_bypass, kill_chain)
        self.assertLess(kill_chain.index(reply_bypass), kill_chain.index("counter drop"))

        p2p_drop_v4 = (
            'iifname != "lo" iifname != "tunnelsatsv2" '
            f'{slice_expr} ip saddr != @lan4 tcp dport {{ 9735, 9736 }} counter drop'
        )
        p2p_drop_v6 = (
            'iifname != "lo" iifname != "tunnelsatsv2" '
            f'{slice_expr} ip6 saddr != @lan6 tcp dport {{ 9735, 9736 }} counter drop'
        )
        reply_mark_in = (
            'iifname != "lo" iifname != "tunnelsatsv2" ct state new '
            f'{slice_expr} tcp dport != {{ 9735, 9736 }} '
            'ct mark set ct mark and 0x00ffffff or 0x04000000'
        )
        self.assertIn(p2p_drop_v4, in_chain)
        self.assertIn(p2p_drop_v6, in_chain)
        self.assertIn(reply_mark_in, in_chain)

        # Real execution of ts_m_render_ruleset in failclosed: mode (5 slice rules)
        res_fc = subprocess.run(
            [
                "/bin/bash",
                "-c",
                'set -euo pipefail; source "$1"; ts_m_render_ruleset "tunnelsats.slice" 1 "failclosed:9735, 9736"',
                "_",
                str(repo_ts),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        fc_ruleset = res_fc.stdout
        self.assertEqual(
            fc_ruleset.count(slice_expr),
            5,
            f"Expected 5 tunnelsats.slice rules in failclosed mode, got {fc_ruleset.count(slice_expr)}",
        )
        fc_in_chain = self._extract_nft_chain(fc_ruleset, "in")
        self.assertIn(p2p_drop_v4, fc_in_chain)
        self.assertIn(p2p_drop_v6, fc_in_chain)
        self.assertNotIn("0x04000000", fc_in_chain)

    def test_tunnelsats_sh_legacy_unmanaged_symmetric_replies_and_failclosed(self):
        repo_ts = REPO_ROOT / "scripts" / "tunnelsats.sh"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            fs_root = tmp_path / "fsroot"
            (fs_root / "proc" / "net").mkdir(parents=True)
            (fs_root / "proc" / "net" / "if_inet6").write_text("", encoding="utf-8")
            lnd_dir = fs_root / "mnt" / "hdd" / "mynode" / "lnd"
            lnd_dir.mkdir(parents=True)
            lnd_conf = lnd_dir / "lnd.conf"
            lnd_conf.write_text("[Application Options]\nlisten=0.0.0.0:9735\n", encoding="utf-8")

            src_conf = tmp_path / "src.conf"
            src_conf.write_text(
                "[Interface]\n"
                "PrivateKey = AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=\n"
                "Address = 10.9.0.42/32\n"
                "SaveConfig = true\n"
                "ListenPort = 51820\n"
                "PostUp = touch /tmp/legacy_hook_should_strip\n"
                "\n"
                "[Peer]\n"
                "PublicKey = BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=\n"
                "Endpoint = eu1.tunnelsats.com:51820\n"
                "AllowedIPs = 0.0.0.0/0, ::/0\n",
                encoding="utf-8",
            )

            def run_legacy(target_file: pathlib.Path):
                script = (
                    'set -euo pipefail\n'
                    'source "$1"\n'
                    'TS_FS_ROOT="$2"\n'
                    'CONFIG_FILE="$3"\n'
                    'TARGET_OUT="$4"\n'
                    'PLATFORM="mynode"\n'
                    'LN_IMPL="lnd"\n'
                    'node_user="bitcoin"\n'
                    'SYSTEMCTL_BIN="systemctl"\n'
                    'resolve_wg_target_path() { echo "$TARGET_OUT"; }\n'
                    'route_guard_path() { echo "/usr/local/sbin/tunnelsats-route-guard.sh"; }\n'
                    'write_route_guard_script() { return 0; }\n'
                    'resolve_failclosed_host_uid() { echo "1001"; }\n'
                    'sysctl() { echo "0"; }\n'
                    'ip() { printf "default via 192.168.1.1 dev eth0\\n192.168.1.0/24 dev eth0 proto kernel scope link\\n"; }\n'
                    'ts_legacy_p2p_ports\n'
                    'configure_wireguard >/dev/null\n'
                )
                return subprocess.run(
                    ["/bin/bash", "-c", script, "_", str(repo_ts), str(fs_root), str(src_conf), str(target_file)],
                    capture_output=True,
                    text=True,
                    check=True,
                )

            # 1. Verified P2P listeners: full symmetric reply support + myNode REST 10080 guard
            out_ok = tmp_path / "tunnelsatsv2.conf"
            res_ok = run_legacy(out_ok)
            self.assertEqual(res_ok.stdout.strip().splitlines()[0], "9735, 9736")
            rendered_ok = out_ok.read_text(encoding="utf-8")

            self.assertNotIn("SaveConfig", rendered_ok)
            self.assertNotIn("ListenPort", rendered_ok)
            self.assertNotIn("legacy_hook_should_strip", rendered_ok)

            # @lan4 uses auto-merge interval set including Tailscale CGNAT 100.64.0.0/10
            lan4_lines = [line for line in rendered_ok.splitlines() if "add set ip %i lan4" in line]
            self.assertEqual(len(lan4_lines), 1)
            self.assertIn("flags interval; auto-merge;", lan4_lines[0])
            self.assertIn("100.64.0.0/10", lan4_lines[0])

            # UID-scoped IPv4 P2P drop in ip %i postroutingmangle
            postmangle_lines = [line for line in rendered_ok.splitlines() if "add chain ip %i postroutingmangle" in line]
            self.assertEqual(len(postmangle_lines), 1)
            self.assertIn(
                "add rule ip %i postroutingmangle meta skuid 1001 tcp sport { 9735, 9736 } "
                "fib daddr type != local ip daddr != @lan4 meta oifname != %i counter drop",
                postmangle_lines[0],
            )

            # Drop-free inet %i in with symmetric reply marking on non-P2P ports
            inet_in_lines = [line for line in rendered_ok.splitlines() if "add chain inet %i in " in line]
            self.assertEqual(len(inet_in_lines), 1)
            self.assertNotIn("drop", inet_in_lines[0])
            self.assertIn(
                "add rule inet %i in iifname != lo iifname != %i ct state new "
                "tcp dport != { 9735, 9736 } ct mark set ct mark and 0x00ffffff or 0x4000000",
                inet_in_lines[0],
            )

            # myNode REST 10080 reply-only guard in ip %i mangle
            mangle_lines = [line for line in rendered_ok.splitlines() if "add chain ip %i mangle " in line]
            self.assertEqual(len(mangle_lines), 1)
            self.assertIn(
                "add rule ip %i mangle ct state established,related ct direction reply "
                "ct mark and 0xff000000 == 0x4000000 return",
                mangle_lines[0],
            )
            self.assertIn(
                "add rule ip %i mangle ct state established,related ct direction reply "
                "tcp sport { 8080, 10009, 10080 } return",
                mangle_lines[0],
            )

            # 2. Fail-closed verification: unreadable P2P config disables generic reply marking
            # Replace lnd.conf with a directory so [[ -f ]] is false while [[ -e ]] is true (works even as root)
            lnd_conf.unlink()
            lnd_conf.mkdir()
            out_fc = tmp_path / "tunnelsatsv2-failclosed.conf"
            res_fc = run_legacy(out_fc)
            self.assertEqual(res_fc.stdout.strip().splitlines()[0], "failclosed:9735, 9736")
            rendered_fc = out_fc.read_text(encoding="utf-8")

            fc_inet_in = [line for line in rendered_fc.splitlines() if "add chain inet %i in " in line]
            self.assertEqual(len(fc_inet_in), 1)
            self.assertNotIn("drop", fc_inet_in[0])
            self.assertNotIn("0x4000000", fc_inet_in[0])

            fc_mangle = [line for line in rendered_fc.splitlines() if "add chain ip %i mangle " in line]
            self.assertEqual(len(fc_mangle), 1)
            self.assertNotIn("tcp sport { 8080, 10009, 10080 }", fc_mangle[0])

            fc_postmangle = [line for line in rendered_fc.splitlines() if "add chain ip %i postroutingmangle" in line]
            self.assertEqual(len(fc_postmangle), 1)
            self.assertIn(
                "add rule ip %i postroutingmangle meta skuid 1001 tcp sport { 9735, 9736 } "
                "fib daddr type != local ip daddr != @lan4 meta oifname != %i counter drop",
                fc_postmangle[0],
            )

    def test_tunnelsats_sh_preserves_issue15_security_hardening(self):
        repo_ts = REPO_ROOT / "scripts" / "tunnelsats.sh"
        ts_text = repo_ts.read_text(encoding="utf-8")

        # Static contract assertions for #15 security hardening
        self.assertIn("saveconfig|listenport", ts_text)
        self.assertIn('install -d -m 0755 "$stage_dir"', ts_text)
        self.assertNotIn('install -d -m 0700 "$stage_dir"', ts_text)
        self.assertIn('ts_m_mynode_atomic_write "$stage_tmp" "$lnd_conf" "$mode" runuser -u bitcoin -g bitcoin --', ts_text)
        self.assertIn('getattr(os, "O_NOFOLLOW", 0)', ts_text)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)

            # Real execution of sanitize_wireguard_config strips SaveConfig and ListenPort
            dirty_conf = tmp_path / "dirty.conf"
            clean_conf = tmp_path / "clean.conf"
            dirty_conf.write_text(
                "[Interface]\n"
                "PrivateKey = AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=\n"
                "Address = 10.9.0.42/32\n"
                "  SaveConfig = true\n"
                "  ListenPort = 51820\n"
                "  PreUp = echo bad\n"
                "  PostDown = echo bad\n"
                "  Table = 123\n"
                "  FwMark = 0x99\n"
                "\n"
                "[Peer]\n"
                "PublicKey = BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=\n"
                "Endpoint = eu1.tunnelsats.com:51820\n"
                "AllowedIPs = 0.0.0.0/0, ::/0\n",
                encoding="utf-8",
            )
            subprocess.run(
                [
                    "/bin/bash",
                    "-c",
                    'set -euo pipefail; source "$1"; sanitize_wireguard_config "$2" "$3" >/dev/null',
                    "_",
                    str(repo_ts),
                    str(dirty_conf),
                    str(clean_conf),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            sanitized = clean_conf.read_text(encoding="utf-8")
            for forbidden in ("SaveConfig", "ListenPort", "PreUp", "PostDown", "Table =", "FwMark"):
                self.assertNotIn(forbidden, sanitized)
            self.assertIn("PrivateKey = AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", sanitized)
            self.assertIn("Endpoint = eu1.tunnelsats.com:51820", sanitized)

            # Real execution of ts_m_mynode_atomic_write: atomic replacement + symlink refusal
            staged = tmp_path / "staged.conf"
            staged.write_text("[Application Options]\nlisten=0.0.0.0:9735\n", encoding="utf-8")
            target = tmp_path / "lnd.conf"
            target.write_text("old-content\n", encoding="utf-8")
            target.chmod(0o640)

            subprocess.run(
                [
                    "/bin/bash",
                    "-c",
                    'set -euo pipefail; source "$1"; ts_m_mynode_atomic_write "$2" "$3" "640"',
                    "_",
                    str(repo_ts),
                    str(staged),
                    str(target),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(target.read_text(encoding="utf-8"), "[Application Options]\nlisten=0.0.0.0:9735\n")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)

            victim = tmp_path / "victim.conf"
            victim.write_text("do-not-overwrite\n", encoding="utf-8")
            link_target = tmp_path / "symlink-lnd.conf"
            link_target.symlink_to(victim)
            res_symlink = subprocess.run(
                [
                    "/bin/bash",
                    "-c",
                    'source "$1"; ts_m_mynode_atomic_write "$2" "$3" "640"',
                    "_",
                    str(repo_ts),
                    str(staged),
                    str(link_target),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res_symlink.returncode, 0, "ts_m_mynode_atomic_write must refuse symlink targets")
            self.assertEqual(victim.read_text(encoding="utf-8"), "do-not-overwrite\n")

    def test_pre_tunnelsats_clears_legacy_and_run_mynode_app_cache_safely(self):
        pre_script = REPO_ROOT / "mynode_app" / "tunnelsats" / "scripts" / "pre_tunnelsats.sh"
        uninstall_script = REPO_ROOT / "mynode_app" / "tunnelsats" / "scripts" / "uninstall_tunnelsats.sh"
        deploy_script = REPO_ROOT / "scripts" / "deploy_mynode.sh"

        for script_path in (pre_script, uninstall_script, deploy_script):
            text = script_path.read_text(encoding="utf-8")
            self.assertIn("/tmp/app_cache.json", text, f"Missing legacy cache path in {script_path.name}")
            self.assertIn("/run/mynode/app_cache.json", text, f"Missing myNode > v0.3.55 cache path in {script_path.name}")
            self.assertIn('[ ! -L "$cache_file" ]', text, f"Missing symlink guard in {script_path.name}")
        pre_text = pre_script.read_text(encoding="utf-8")
        self.assertIn('\n        clear_mynode_app_caches ""\n', pre_text)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)

            # 1. Both regular cache files exist -> both must be removed
            root_both = tmp_path / "both"
            (root_both / "tmp").mkdir(parents=True)
            (root_both / "run" / "mynode").mkdir(parents=True)
            legacy_cache = root_both / "tmp" / "app_cache.json"
            new_cache = root_both / "run" / "mynode" / "app_cache.json"
            legacy_cache.write_text('{"apps": []}\n', encoding="utf-8")
            new_cache.write_text('{"apps": []}\n', encoding="utf-8")

            res_both = subprocess.run(
                [
                    "/bin/bash",
                    "-c",
                    'set -euo pipefail; source "$1"; clear_mynode_app_caches "$2"',
                    "_",
                    str(pre_script),
                    str(root_both),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_both.returncode, 0, f"clear_mynode_app_caches failed: {res_both.stderr}")
            self.assertFalse(legacy_cache.exists(), "Expected /tmp/app_cache.json to be removed")
            self.assertFalse(new_cache.exists(), "Expected /run/mynode/app_cache.json to be removed")

            # 2. Symlinked cache files -> skipped safely without touching symlinks or targets
            root_links = tmp_path / "links"
            (root_links / "tmp").mkdir(parents=True)
            (root_links / "run" / "mynode").mkdir(parents=True)
            victim_tmp = tmp_path / "victim_tmp.json"
            victim_run = tmp_path / "victim_run.json"
            victim_tmp.write_text("keep-tmp\n", encoding="utf-8")
            victim_run.write_text("keep-run\n", encoding="utf-8")
            link_tmp = root_links / "tmp" / "app_cache.json"
            link_run = root_links / "run" / "mynode" / "app_cache.json"
            link_tmp.symlink_to(victim_tmp)
            link_run.symlink_to(victim_run)

            res_links = subprocess.run(
                [
                    "/bin/bash",
                    "-c",
                    'set -euo pipefail; source "$1"; clear_mynode_app_caches "$2"',
                    "_",
                    str(pre_script),
                    str(root_links),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_links.returncode, 0, f"clear_mynode_app_caches failed on symlinks: {res_links.stderr}")
            self.assertTrue(link_tmp.is_symlink(), "Expected symlink at /tmp/app_cache.json to be skipped")
            self.assertTrue(link_run.is_symlink(), "Expected symlink at /run/mynode/app_cache.json to be skipped")
            self.assertEqual(victim_tmp.read_text(encoding="utf-8"), "keep-tmp\n")
            self.assertEqual(victim_run.read_text(encoding="utf-8"), "keep-run\n")

            # 2b. Dangling symlinks -> skipped safely with exit code 0
            root_dangling = tmp_path / "dangling"
            (root_dangling / "tmp").mkdir(parents=True)
            (root_dangling / "run" / "mynode").mkdir(parents=True)
            dangling_tmp = root_dangling / "tmp" / "app_cache.json"
            dangling_run = root_dangling / "run" / "mynode" / "app_cache.json"
            dangling_tmp.symlink_to(tmp_path / "does_not_exist_1")
            dangling_run.symlink_to(tmp_path / "does_not_exist_2")

            res_dangling = subprocess.run(
                [
                    "/bin/bash",
                    "-c",
                    'set -euo pipefail; source "$1"; clear_mynode_app_caches "$2"',
                    "_",
                    str(pre_script),
                    str(root_dangling),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_dangling.returncode, 0, f"clear_mynode_app_caches failed on dangling symlinks: {res_dangling.stderr}")
            self.assertTrue(dangling_tmp.is_symlink(), "Expected dangling symlink at /tmp/app_cache.json to be skipped")
            self.assertTrue(dangling_run.is_symlink(), "Expected dangling symlink at /run/mynode/app_cache.json to be skipped")

            # 3. Symlinked parent directory /run/mynode -> victim file inside target dir must survive
            root_dirlink = tmp_path / "dirlink"
            (root_dirlink / "tmp").mkdir(parents=True)
            (root_dirlink / "run").mkdir(parents=True)
            victim_dir = tmp_path / "victim_dir"
            victim_dir.mkdir()
            victim_file = victim_dir / "app_cache.json"
            victim_file.write_text("keep-dir-target\n", encoding="utf-8")
            (root_dirlink / "run" / "mynode").symlink_to(victim_dir)

            res_dirlink = subprocess.run(
                [
                    "/bin/bash",
                    "-c",
                    'set -euo pipefail; source "$1"; clear_mynode_app_caches "$2"',
                    "_",
                    str(pre_script),
                    str(root_dirlink),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_dirlink.returncode, 0, f"clear_mynode_app_caches failed on symlinked dir: {res_dirlink.stderr}")
            self.assertTrue(victim_file.is_file(), "Must not delete files through a symlinked /run/mynode directory")
            self.assertEqual(victim_file.read_text(encoding="utf-8"), "keep-dir-target\n")

            # 4. Only /run/mynode/app_cache.json exists (myNode > v0.3.55) or neither exists -> exits 0
            root_only_new = tmp_path / "only_new"
            (root_only_new / "run" / "mynode").mkdir(parents=True)
            only_new = root_only_new / "run" / "mynode" / "app_cache.json"
            only_new.write_text('{"apps": []}\n', encoding="utf-8")
            res_only_new = subprocess.run(
                [
                    "/bin/bash",
                    "-c",
                    'set -euo pipefail; source "$1"; clear_mynode_app_caches "$2"',
                    "_",
                    str(pre_script),
                    str(root_only_new),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_only_new.returncode, 0, res_only_new.stderr)
            self.assertFalse(only_new.exists())

            # Second call when neither exists must also succeed cleanly
            res_empty = subprocess.run(
                [
                    "/bin/bash",
                    "-c",
                    'set -euo pipefail; source "$1"; clear_mynode_app_caches "$2"',
                    "_",
                    str(pre_script),
                    str(root_only_new),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_empty.returncode, 0, res_empty.stderr)


if __name__ == "__main__":
    unittest.main()
