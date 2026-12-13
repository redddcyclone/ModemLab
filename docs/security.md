# Security and operational precautions

[Back to ModemLab](../README.md)

ModemLab is intended for controlled laboratory environments,
not Internet-facing or production telephone services.

## Serial bridges

RFC2217 has no authentication or encryption.

Use loopback where possible.

Remote bridges require restricted listener addresses,
trusted client networks and appropriate firewall rules.

An IP allowlist is not a substitute for authentication.

Never expose a serial bridge directly to the public Internet.

Authorized bridge clients can control physical equipment,
modify modem settings and initiate telephone calls.

Managed bridges use a heartbeat lease and attempt to cancel
pending writes, lower DTR and close the serial device.

Cleanup failures are reported to the supervisor.

Driver failures, forced termination and defective cables can
still leave equipment in an uncertain physical state.

Confirm the telephone line is on-hook before retrying a call
after unconfirmed teardown.

## Physical equipment

Use appropriate RS-232 and analog telephone interfaces.

Never connect RS-232 directly to a TTL UART.

The supplied profiles may restore active factory configuration
before each call. Use dedicated laboratory modems.

Avoid dial routes that can incur external telephone charges.

## Asterisk and SIP

Treat SIP/G.711 laboratory traffic as unencrypted unless
separately protected. SRTP uses SDES: SIP/SDP captures can contain
media encryption keys. Do not share those captures without review;
SRTP alone does not encrypt SIP signaling.

Dedicated configurations default to loopback.

Non-loopback startup requires explicit authorization.

Some native backends, including BinModem, bind wildcard IPv4 sockets
even for a local destination. Restrict SIP and RTP access through appropriate firewall rules.
ModemLab does not configure those rules automatically.

Generated ATA credentials are random and stored in private files.

Treat the complete generated PBX configuration as sensitive.

Generate private configuration under runtime/ or outside
the repository.

Do not commit generated PBX configuration, ATA credentials,
serial maps or runtime directories.

Review dialplan fragments before integrating them into an
existing PBX.

Do not overwrite production configuration.

## Privileges

Run ordinary calls and native services as an unprivileged user.

System dependency installation and optional capture provisioning
are explicit administrative operations.

Normal calls do not invoke sudo.

Capture provisioning may grant CAP_NET_RAW to tcpdump and
restrict execution to a dedicated group.

Group membership permits packet capture beyond ModemLab.

Only trusted users should receive that access.

Docker access also carries significant host privileges.

## Dependencies

Use trusted package sources and record the actual upstream revisions
for reproducibility. Updating them does not require certification.

The native Asterisk source download uses HTTPS and verifies
the published SHA-256 checksum.

This is an integrity check, not an independent publisher
signature verification.

ModemLab does not certify the security of upstream modem
implementations or transitive dependencies.

## Diagnostic data

Artifacts may contain:

- IP addresses, hostnames and SIP identifiers.
- Dial strings and modem identification information.
- AT transcripts and local configuration details.
- Audio recordings.
- SIP/RTP packet captures.
- Process logs and filesystem paths.

Packet captures may contain unrelated UDP traffic involving
the configured peer.

Review and redact archives before sharing them.

Local configuration and standard runtime directories are
excluded from version control.

Custom output locations may not be covered by those exclusions.

Do not rely exclusively on .gitignore to protect secrets.

## Archive handling

The shared archive utility verifies compressed archives before
deleting their source directories.

The archive utility accepts only owned diagnostic directories carrying
the marker created by ModemLab. Unmarked older directories are preserved;
recover them manually with tar rather than adding a marker to arbitrary data.

Do not point it at unrelated directories containing valuable data.

Review untrusted archives before extraction.

## Reporting vulnerabilities

Provide the affected component, revision and minimal reproduction
conditions without exposing credentials or private captures.

Use private vulnerability reporting where available.

## Native service and document campaigns

Use dedicated non-sensitive documents, test accounts and private
loopback networks. Fax and ZMODEM bundles may include complete input and
received files; PPP and BBS logs can contain authentication transcripts.
Native demo BBS login is not a production authentication boundary.
Read-only x2 staging does not install routing or modify a modem; live
native upgrade operations may change device feature records. Do not
expose staged dialplans, legacy cryptographic controls, native GUI/Telnet,
RAS or hardware access to untrusted peers. Review upstream security
guidance before invoking any frontend with external credentials.
