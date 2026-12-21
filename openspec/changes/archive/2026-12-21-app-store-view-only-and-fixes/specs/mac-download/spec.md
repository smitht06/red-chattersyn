## ADDED Requirements

### Requirement: Certificate downloads retry
CI SHALL try each download of an Apple intermediate certificate up to three times. When the
older Developer ID intermediate (the one before G2) still can't be downloaded, the macOS
build SHALL go on and leave a notice saying so; when the Developer ID G2 or the WWDR G3
intermediate can't be downloaded, the step SHALL fail.

#### Scenario: AVF-108 a failed try
- **WHEN** the first download of the Developer ID G2 intermediate fails and the second
  succeeds
- **THEN** the signing step goes on as usual

#### Scenario: AVF-109 the older intermediate is gone
- **WHEN** Apple no longer serves the older Developer ID intermediate
- **THEN** the macOS build goes on and leaves a notice saying it couldn't be downloaded

### Requirement: Temporary keychains are always deleted
The temporary keychain a CI job creates for signing SHALL be deleted at the job's end,
even when the step that fills it fails partway.

#### Scenario: AVF-110 keychain step fails
- **WHEN** the keychain step fails after creating the keychain and before importing every
  certificate
- **THEN** the job's cleanup still deletes that keychain
