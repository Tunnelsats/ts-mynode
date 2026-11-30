# Changelog

All notable changes to the TunnelSats myNode application are documented in this file.

## [v1.0.2] - 2026-11-30

- Update vendored `tunnelsats.sh` to `v3.5.1` (#18 / #19), fixing symmetric RPC/REST/port `10080` reply routing for IPv6 GUA and non-LAN IPv4 clients while preserving #15 myNode security hardening.
- Align myNode app-cache invalidation across `pre_tunnelsats.sh`, `uninstall_tunnelsats.sh`, and `scripts/deploy_mynode.sh` to clear both `/tmp/app_cache.json` and `/run/mynode/app_cache.json` (myNode > v0.3.55) with symlink protection.

## [v1.0.1] - 2026-11-18

- Security and App SDK v2 hardening: myNode session authentication, strict WireGuard allowlist canonicalization, zero-sudo root-owned reconciler, and idempotent boot-sync.

## [v1.0.0] - 2026-10-24

- Initial v1.0.0 production release for myNode BTC (App SDK v2)

## [v0.1.0] - 2026-10-23

- Initial release of the native TunnelSats VPN app (`ts-mynode`) for myNode BTC (App SDK v2).
- Dual-mode architecture supporting 1-click Automated Mode (`SECURE_MODE=false`) via root reconciler (`scripts/reconcile_mynode.sh`) and Manual CLI Mode (`SECURE_MODE=true`).
- Managed dataplane integration (`tunnelsats.sh --managed mynode`) isolating `lnd.service` inside `tunnelsats.slice` with fail-closed `inet tunnelsats` nftables kill switch and policy routing (`table 51820`).
- Atomic management of `# BEGIN TUNNELSATS` ... `# END TUNNELSATS` hybrid settings block in `/mnt/hdd/mynode/settings/lnd_extra_config.conf`.
- In-app server region discovery, BOLT11 Lightning purchase/claim/renewal, $1 bandwidth top-ups, NIP-47 NWC auto-renewal, and local X25519 key custody.
