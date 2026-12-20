# Administrative MFA

## Login enforcement

Administrative password login returns a short-lived, opaque MFA challenge and issues no access or refresh token. Submit the challenge token and a six-digit RFC 6238 TOTP code to `POST /auth/mfa/verify`. Challenges expire after five minutes, are stored as SHA-256 digests, and become single-use after successful verification. TOTP counters cannot be reused. Five failed challenges lock the credential for fifteen minutes.

All administrative access tokens and refresh sessions must carry an MFA-verified session flag. Existing administrator sessions without that flag are rejected; refresh-token rotation also rejects and revokes them. Customer logins remain unchanged.

## Encryption key

Set `AUTH_MFA_ENCRYPTION_KEY` in the process environment to URL-safe Base64 encoding of exactly 32 random bytes. It is independent of the database, JWT signing key, and OTP HMAC key. Do not put its value in source control, logs, database URLs, or support reports. Rotation requires decrypting and re-encrypting every enrolled credential with a reviewed maintenance procedure.

## Enrollment and replacement

An already enrolled administrator can request enrollment for another active
administrator at `POST /auth/mfa/enrollment-requests`. The request expires
after 30 minutes. The API returns the provisioning URI to the requesting
administrator, who must transfer it to the target through an approved secure
channel. A different enrolled administrator must approve the request; neither
the requester nor the target can approve. The target then signs in with the
approved enrollment challenge and verifies a TOTP code at
`POST /auth/mfa/verify`. The challenge and enrollment request are single-use
and expire; failed enrollment verification is capped at five attempts.

Replacement follows the same request and approval process with
`replaces_existing=true`. The target must authenticate with their current MFA,
then verify the replacement TOTP at
`POST /auth/mfa/enrollment-requests/{request_id}/activate-replacement`.
Successful replacement revokes the target's existing sessions and issues a
new MFA-verified session.

There is no bootstrap path for the first enrolled administrator: at least one
administrator with an enrolled credential is required to request and approve
enrollment. Initial credential provisioning and recovery after all enrolled
administrators lose access therefore remain operator-controlled. Deactivation
and self-service account recovery are not exposed. No SMS or backup-code MFA
fallback exists.
