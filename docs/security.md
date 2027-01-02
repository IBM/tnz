---
title: Security
hide:
  - toc
---

## SSL Verification

Use environment variable `SESSION_SSL_VERIFY=cert` to require that the
server provide a trusted certificate.

Use environment variable `SESSION_SSL_VERIFY=hostname` to require that
the certificate hostname match the requested hostname. Note that this
also requires that the server provide a trusted certificate.

Use environment variable `SESSION_SSL_PIN=1` to enable Trust On First
Use (TOFU) certificate pinning. On the first TLS connection to a host
and port without an existing pin, the server certificate's SHA-256
fingerprint is saved to `~/.config/tnz/known_hosts` (or the path set in
`SESSION_SSL_KNOWN_HOSTS`). Whenever a pinned fingerprint exists for a
host and port, subsequent TLS connections verify the server certificate
against the pinned fingerprint and refuse to connect on mismatch.

Optionally, you can use environment variable `SESSION_SSL_MINIMUM_TLS`
to set the minimum TLS version that the client will accept. For example,
`export SESSION_SSL_MINIMUM_TLS=1.2`.

## Cipher Issues

Python 3.10 is aggressive in causing failures for algorithms/options that are not secure enough. If you receive an SSL-related message, there is a good chance of a security weakness in the host/server.

The best course of action is to request that the server be updated to support security best practices in terms of supported encryption algorithms and key sizes.

The other option is to try to use the "less secure" way that the server is "forcing". If this is a problem with the changes in Python 3.10, doing `export ZTI_SECLEVEL=1` (or `SET ZTI_SECLEVEL=1` in Windows) before starting zti should accept the "less secure" option by downgrading the level from 2 to 1.

Also consider using environment variable `SESSION_SSL_MAXIMUM_TLS` to
set the maximum TLS version supported by the server to ensure the client
will not attempt to negotiate a higher version. For example,
`export SESSION_SSL_MAXIMUM_TLS=1.2`.

## Port Defaults

If `SESSION_SSL=0` is used, the default port is 23. If `SESSION_SSL=1` is used, the default port is 992.
