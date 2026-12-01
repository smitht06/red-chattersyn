# chat-display Specification

## Purpose

Defines how links in chat messages and stream titles in the tab header are shown,
so links work on both platforms and titles appear exactly as their authors wrote
them.

Terms: **trailing punctuation** is any run of the characters . , ! ? ; : ) ] } > "
' at the end of a word.

## Requirements

### Requirement: Links in messages
In Twitch and YouTube messages, a word starting with http://, https:// or www.
SHALL show as a link, without its trailing punctuation, which stays as plain text
after it. Clicking a link SHALL open it in the browser, with https:// added in front
of a www. link. Links of any other kind SHALL NOT be opened.

#### Scenario: PRF-43 www link
- **WHEN** the user clicks "www.example.com" in a Twitch message
- **THEN** the browser opens https://www.example.com

#### Scenario: PRF-44 trailing punctuation
- **WHEN** a message reads "see https://example.com/page, thanks"
- **THEN** the link is https://example.com/page and the comma shows as plain text

#### Scenario: PRF-45 YouTube link
- **WHEN** the user clicks "https://example.com" in a YouTube message
- **THEN** the browser opens https://example.com

### Requirement: Stream titles as written
The tab header SHALL show stream titles and channel names exactly as written:
characters such as <, > and & SHALL appear as themselves and never act as
formatting.

#### Scenario: PRF-46 title with markup characters
- **WHEN** a YouTube stream is titled "Q&A <3 <b>tonight</b>"
- **THEN** the header shows "Q&A <3 <b>tonight</b>" as plain text, not in bold
