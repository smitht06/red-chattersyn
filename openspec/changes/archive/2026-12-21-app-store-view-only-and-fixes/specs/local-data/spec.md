## ADDED Requirements

### Requirement: Own messages in the chat log
A message the user sends to Twitch or YouTube SHALL be written to that channel's chat log,
like the messages ChatterSyn receives, and only once.

#### Scenario: AVF-106 own message logged
- **WHEN** the user sends "hello" to Twitch chat while chat logging is on
- **THEN** that channel's chat log has "hello" from the user, once

## MODIFIED Requirements

### Requirement: No plaintext credentials left behind
At startup, when the system keyring works and the plaintext file exists, ChatterSyn
SHALL move every entry of the plaintext file into the keyring and then delete the
file. When any entry can't be stored in the keyring, the plaintext file SHALL stay
unchanged. A plaintext file that holds no entries SHALL be deleted.

#### Scenario: LD-5 keyring works again
- **WHEN** ChatterSyn starts with a working keyring and a secrets.json holding a
  Twitch login
- **THEN** the Twitch login is read from the keyring and secrets.json no longer
  exists

#### Scenario: LD-6 keyring refuses an entry
- **WHEN** the keyring refuses to store one of the entries
- **THEN** secrets.json is left exactly as it was

#### Scenario: AVF-107 empty file
- **WHEN** ChatterSyn starts with a working keyring and a secrets.json holding `{}`
- **THEN** secrets.json no longer exists
