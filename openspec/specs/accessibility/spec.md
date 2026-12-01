# accessibility Specification

## Purpose

Makes ChatterSyn's controls understandable to screen readers, starting with the
buttons that show only an icon or a symbol.

Terms: an **icon-only button** is a button whose visible text is empty or only a
symbol (such as ✕), for example the emote button, the chat pin button and the pin
banner's ✕.

## Requirements

### Requirement: Names for icon-only buttons
Every icon-only button SHALL have an accessible name saying what it does: its
tooltip's action, without the keyboard shortcut or the explanation in parentheses.

#### Scenario: PRF-47 emote button
- **WHEN** a screen reader reads the emote button next to the message box
- **THEN** it reads "Emote picker"

#### Scenario: PRF-48 pin banner close
- **WHEN** a screen reader reads the ✕ on the banner's Twitch pin row
- **THEN** it reads "Unpin", and on the local pin row "Close"

#### Scenario: PRF-49 chat pin button
- **WHEN** a screen reader reads the pin button on a message the user may pin on
  Twitch
- **THEN** it reads "Pin on Twitch"
