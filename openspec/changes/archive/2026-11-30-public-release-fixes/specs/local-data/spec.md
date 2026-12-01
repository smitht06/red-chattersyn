## ADDED Requirements

### Requirement: Crash details are redacted
crash.log and the unhandled-error dialog SHALL apply the same redaction as the
diagnostic log, so sign-in tokens, sign-in codes, API keys and client secrets never
appear in them.

#### Scenario: PRF-17 token in an error message
- **WHEN** an unhandled error's message contains "refresh_token=abc123def456"
- **THEN** crash.log and the error dialog show "refresh_token=<redacted>" and never
  "abc123def456"
