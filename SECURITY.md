# Security

## Report a vulnerability

Please do not open a public issue. Use **Report a vulnerability** in this repository's
[Security tab](https://github.com/AlertMend/sdk/security/advisories/new), or write to hello@alertmend.io with
"Security" in the subject.

Please include the package and version, what an attacker could do, and how to reproduce it.

## Supported versions

Only the newest release of each package gets security fixes.

## How the SDKs behave

- They run inside your process and never download code or run code from elsewhere.
- They send data only to the address you set, and they do not follow redirects.
- The key is not sent over plain `http` to another machine, unless `ALERTMEND_ALLOW_INSECURE=true`.
- There is no redaction of log lines, URLs and database statements yet.
