## ADDED Requirements

### Requirement: Saves while hidden or signed out
A save that finishes while the panel is hidden SHALL leave the fields as a save that
finishes while it shows: the saved values, not marked as edited. A save that fails because
YouTube needs the user to sign in again SHALL keep the user's edits, still marked as
edited.

#### Scenario: AVF-76 save finishes while hidden
- **WHEN** the user saves a new title, hides the panel before the save finishes, and shows
  it again after the save succeeded
- **THEN** the title field shows the saved title and isn't marked as edited

#### Scenario: AVF-77 save needs a sign-in
- **WHEN** a save fails because YouTube asks the user to sign in again
- **THEN** the title and category fields keep the user's edits, still marked as edited

### Requirement: Save results follow their tab and stream
A save's error line SHALL belong to the tab whose stream it was saving: other tabs SHALL
NOT show it, and it SHALL show again on its tab until dismissed. After a save, every tab
whose YouTube stream is the saved video SHALL show the saved title and category at once.

#### Scenario: AVF-78 the error stays with its tab
- **WHEN** a save failed on tab A and the user switches to tab B
- **THEN** tab B's YouTube section shows no error line, and switching back to tab A shows
  the error again until its ✕ is clicked

#### Scenario: AVF-79 a second tab on the same stream
- **WHEN** the user saves a new title on one tab, and a second tab follows the same stream
- **THEN** the second tab's YouTube section shows the new title at once, not about 2
  minutes later

### Requirement: Current values without a wait
When the Stream tab moves to a new broadcast, the YouTube section SHALL NOT show the
previous broadcast's category; it SHALL show the new broadcast's once known. When a channel
or video tab finds its live stream, its likes SHALL show with the stream's first numbers.

#### Scenario: AVF-80 a new broadcast
- **WHEN** the Stream tab moves from a finished broadcast in "Gaming" to a new broadcast
- **THEN** the YouTube section doesn't show "Gaming" unless the new broadcast has it

#### Scenario: AVF-81 likes at once
- **WHEN** a channel tab finds its live stream with 87 likes
- **THEN** the YouTube section shows "87 likes" together with its first viewer count

### Requirement: No needless work in the YouTube section
A stream check SHALL NOT rebuild the category list when its categories haven't changed,
so an open list stays open with the same choice. The uptime SHALL stop counting when the
panel closes and SHALL NOT start again until the panel shows a live stream. A closed tab
SHALL leave nothing of its own behind in the panel.

#### Scenario: AVF-82 open category list
- **WHEN** a stream check arrives while the user has the category list open
- **THEN** the list stays open, with the same entries and the same highlighted choice

#### Scenario: AVF-83 uptime after closing
- **WHEN** the panel showing a live stream is closed
- **THEN** its uptime stops counting, and no later repaint starts it again

#### Scenario: AVF-84 closed tab
- **WHEN** a YouTube tab that the panel showed is closed
- **THEN** the panel keeps no record of that tab

## MODIFIED Requirements

### Requirement: Connect YouTube
When the tab's YouTube state is sign-in needed, or ChatterSyn has neither a YouTube
sign-in nor a YouTube API key (the App Store build's built-in key counts as one), the
YouTube section SHALL show "Connect YouTube" as a link that starts the YouTube sign-in. Once
connected the section SHALL show the stream without a restart. In the App Store build
without a saved own Google client, the link SHALL open the box the app-store capability
describes.

#### Scenario: YDB-22 nothing to read with
- **WHEN** the panel shows a YouTube tab and ChatterSyn has no YouTube sign-in and no
  API key
- **THEN** the YouTube section shows the "Connect YouTube" link

#### Scenario: YDB-23 after connecting
- **WHEN** the user signs in to YouTube through that link
- **THEN** the YouTube section shows the tab's YouTube stream without a restart

#### Scenario: AVF-85 App Store build
- **WHEN** no own Google client is saved and the user clicks "Connect YouTube" in the
  YouTube section of the App Store build
- **THEN** the box explaining the App Store version's YouTube opens, and no browser opens

#### Scenario: AVF-123 App Store build reading with its key
- **WHEN** the panel shows a public channel's live stream in the App Store build, with no
  sign-in and no own key
- **THEN** the YouTube section shows that stream, and no "Connect YouTube" link
