## ADDED Requirements

### Requirement: Pin icon and banner timers on time
The pin icon of the user's own message SHALL appear as soon as its real id arrives while
the mouse is over it, without the mouse moving. A pin row's countdown SHALL stop when its
tab closes.

#### Scenario: AVF-102 own message under the mouse
- **WHEN** the mouse rests on the user's own new message and its real id arrives
- **THEN** the pin icon appears at once

#### Scenario: AVF-103 closed tab
- **WHEN** a tab whose banner counts down a Twitch pin is closed
- **THEN** that countdown stops
