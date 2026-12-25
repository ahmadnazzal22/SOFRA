# SOFRA — Android upload-keystore runbook (owner action)

This runbook covers the parts of Android production signing that only the
account holder may perform: creating the upload key, storing it securely, and
registering it with Play App Signing. The repository contains no keystore, no
password and no Play credentials, and the CI workflow refuses to build a release
without them.

## 1. One-time key creation (owner machine)

Pick a long random password (a password manager entry is fine) and run, from
the repository root:

```bash
keytool -genkeypair \
  -keystore sofra-upload-keystore.jks \
  -alias sofra-upload \
  -keyalg RSA -keysize 4096 -validity 10000 \
  -storetype JKS
```

`keytool` prompts for the store password, the key password (press Enter to reuse
the store password) and the certificate subject. Suggested subject:

```
CN=SOFRA Upload Key, OU=Engineering, O=SOFRA, L=Amman, C=JO
```

Keep the `.jks` file **outside** this repository, for example in an encrypted
vault or a hardware-encrypted archive. Never commit it, never upload it to a
public artifact store, and never paste the passwords into chat, issues or logs.

## 2. Register the upload key with Play App Signing

1. Play Console → your app → **Release → Setup → App signing**.
2. Enrol in Play App Signing (Google holds the app-signing key; this keystore is
   only the upload key).
3. Upload the public certificate:
   ```bash
   keytool -export -rfc \
     -keystore sofra-upload-keystore.jks \
     -alias sofra-upload \
     -file sofra-upload-certificate.pem
   ```
   Upload `sofra-upload-certificate.pem` where the console asks for the upload
   certificate. Record the SHA-256 fingerprint shown by the console.

If the upload key is lost, request a key reset in Play Console (allowed once per
app for apps enrolled in Play App Signing; the new upload key must then be used
for every later release).

## 3. Store the CI secrets

```bash
# macOS/Linux
base64 -w0 sofra-upload-keystore.jks > keystore.b64      # GNU base64
base64 -i sofra-upload-keystore.jks -o keystore.b64      # macOS base64
```

Then, in GitHub → Settings → Secrets and variables → Actions:

| Secret | Value |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | contents of `keystore.b64` (single line) |
| `ANDROID_KEYSTORE_PASSWORD` | store password |
| `ANDROID_KEY_ALIAS` | `sofra-upload` |
| `ANDROID_KEY_PASSWORD` | key password |
| `PLAY_SERVICE_ACCOUNT_JSON` | optional: Play service account JSON for uploads |

Repository **variable** `SOFRA_API_BASE_URL` must be the production HTTPS API
origin; the workflow fails closed if it is missing or not `https://`.

After uploading each secret, delete the local `.b64` file and keep the `.jks` in
your secure backup only.

## 4. Build and verify

Run the `Android signed release` workflow manually:

* `publish_to_play = false` → signed AAB and APK are uploaded as workflow
  artifacts together with `apk-signer.txt` and `aab-signer.txt`.
* `publish_to_play = true` → additionally uploads the AAB to the **internal**
  track as a **draft**, which still requires a manual Play Console review step.

The workflow verifies the signer of both artifacts and fails if either is
debug-signed. To repeat the check locally:

```bash
cd mobile
flutter build appbundle --release --dart-define=SOFRA_API_BASE_URL=https://api.example.com
flutter build apk --release --dart-define=SOFRA_API_BASE_URL=https://api.example.com
tool/verify_release_signing.sh
```

`tool/verify_release_signing.sh` prints the certificate details and exits
non-zero for a debug-signed artifact. Compare the SHA-256 it prints with the
upload certificate fingerprint in Play Console.

## 5. Local release build (owner only)

Place the keystore at `mobile/android/app/upload-keystore.jks` and create
`mobile/android/key.properties` (both are git-ignored):

```properties
storeFile=upload-keystore.jks
storePassword=…
keyAlias=sofra-upload
keyPassword=…
```

Without `key.properties`, Gradle logs a warning and signs with the debug key;
that build must never be distributed.

## 6. What remains blocked

No signed artifact can be produced until the owner has:

1. a Play Console developer account (one-time US$25),
2. an upload keystore created and backed up as above,
3. `SOFRA_API_BASE_URL` pointing at a deployed HTTPS backend.

Evidence for these steps (signer fingerprint, CI run URL, Play Console upload
record) belongs in the implementation report, not in this runbook.
