---
title: Post-quantum encryption hardening for SSH and HTTPS
date: 2026-12-15T12:00:00Z
authors: erik
---

Freepod's SSH and SFTP endpoint now negotiates post-quantum key exchange, uses 256-bit ciphers only, and presents a new ECDSA P-384 host key. HTTPS, which already used post-quantum key exchange with current browsers, now has it pinned, and every certificate we serve moves to P-384 keys. `freepod` 0.32.1 also generates P-384 keys instead of Ed25519. Most of you don't need to do anything, but CLI users can switch over with two commands.

<!-- truncate -->

## Cryptography in the age of AI

Earlier this month the NSA [told operators of US national security systems](https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662430/nsa-advises-immediate-transition-to-post-quantum-cryptography-to-protect-nation/) to accelerate their move to post-quantum cryptography. This followed reports that AI models at Anthropic and OpenAI found a weakness in elliptic-curve cryptography. The NSA's [technical advisory](https://media.defense.gov/2026/Dec/01/2004039413/-1/-1/0/CSA_Immediate_Actions_Push_Toward_PQC.PDF) lists elliptic curves other than P-384 and P-521, and EdDSA (which includes Ed25519), among the algorithms to replace.

No practical attack on Ed25519 or Curve25519 has been published. A [joint statement from the White House cyber office, the NSA and CISA](https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662453/joint-statement-from-oncd-nsa-and-cisa-on-recent-advances-in-cryptographic-and/) says the recent advances are not an immediate threat, matching statements from Anthropic and OpenAI. However, Freepod is migrating now to protect today's sessions from being recorded now and decrypted later.

## Changes to SSH

Freepod's developer [cli](https://freepod.eu/docs/developers/cli-reference) relies on SSH for a number of operations. Additionally, many catalog apps offer SFTP access to files and data volumes.

- **Key exchange**: clients that support it (OpenSSH 9.9 and later) now agree on session keys with `mlkem768x25519-sha256`, a hybrid of the NIST post-quantum standard ML-KEM and X25519. Older clients fall back to ECDH on P-384 or P-521. Key exchanges on Curve25519 or P-256 alone, and anything based on SHA-1, are no longer offered.
- **Ciphers**: AES-256-GCM, ChaCha20-Poly1305 and AES-256-CTR only, with SHA-2 MACs.
- **Host key**: the endpoint now presents an ECDSA P-384 host key alongside its existing Ed25519 one. `freepod` pins the P-384 key automatically, including older versions of the CLI. SFTP clients that already trust the Ed25519 key keep using it, so you won't see a "host key changed" warning. We'll announce it in advance before we retire the Ed25519 key.

Any SSH client from the last eight years or so supports all of this: OpenSSH 5.7 (2011) and later, PuTTY 0.68 (2017) and later, and the OpenSSH that comes with Windows 10 and 11. If your client is configured to offer only Curve25519 key exchange, it will be refused. Allow `ecdh-sha2-nistp384`, or upgrade to a client with ML-KEM support.

## Changes to HTTPS

Your apps, the dashboard, cli and the API were already in good shape: current versions of Chrome, Firefox and Safari agree on keys with `X25519MLKEM768`, the same ML-KEM hybrid, when they connect to Freepod. We've now pinned that explicitly, so it stays first in line.

- **Certificates**: the certificates for freepod.eu, freepod.app and your apps' hostnames, the container registry, the Euro-Office suite and mail now use ECDSA P-384 keys, with a fresh key on every renewal. They were P-256, or RSA-2048 for the registry, Euro-Office and mail.
- **TLS 1.2**: still accepted for older clients. Those connections can't use ML-KEM, which exists only in TLS 1.3, so they keep classical key exchange.

You don't need to change anything. Every browser and HTTP client from the last decade supports P-384 certificates.

## Switching the CLI's key

`freepod` 0.32.1 generates ECDSA P-384 keys. A key an earlier version generated keeps working, so nothing breaks if you do nothing. To switch:

```bash
brew upgrade erikvanzijst/tap/freepod || uv tool upgrade freepod || pip install --upgrade freepod
freepod key add
```

The second command generates a P-384 key, registers it, and uses it from then on. Your old Ed25519 key stays registered. Once no other machine or environment uses it, you can revoke it with `freepod key rm` and the fingerprint `freepod key list` shows.

## Keys you manage yourself

Ed25519 and RSA keys you registered yourself, for example for SFTP from [FileZilla or WinSCP](app:/docs/apps/file-access), keep working. If you'd like to switch, create a P-384 key with `ssh-keygen -t ecdsa -b 384`, add it under **Settings → SSH keys**, and remove the old one.

We're keeping an eye on ML-DSA, the post-quantum signature standard. OpenSSH 10.6 added a hybrid `ssh-mldsa44-ed25519` key type, and we'll support it once enough clients can use it.
