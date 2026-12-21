# app-lifecycle Specification

## Purpose

Defines what happens when ChatterSyn is launched twice, when an unexpected error
occurs, and to the work ChatterSyn runs in the background until it quits.

Terms: a **background job** is work ChatterSyn starts without waiting for it, such
as sending a message, pinning, unpinning, a pin or update check, or a revoke
request. An **unhandled error** is an error no part of ChatterSyn caught.

## Requirements

### Requirement: One running copy
When ChatterSyn is launched while another copy runs for the same user, the new
launch SHALL bring the running copy's window to the front, restoring it when it is
minimized, and exit without opening a window or writing settings. A lock left behind
by a copy that crashed or was killed SHALL NOT stop the next launch.

#### Scenario: PRF-36 second launch
- **WHEN** ChatterSyn is launched while it is already running
- **THEN** the running window comes to the front and no second window opens

#### Scenario: PRF-37 minimized window
- **WHEN** ChatterSyn is launched while its running window is minimized
- **THEN** the running window is restored and comes to the front

#### Scenario: PRF-38 after a crash
- **WHEN** ChatterSyn is launched after the previous copy was killed
- **THEN** it starts normally

### Requirement: Unhandled errors
The first unhandled error in a session SHALL show one dialog saying the details
were saved to crash.log. Every later unhandled error in that session SHALL only be
written to crash.log and the diagnostic log, and the status bar SHALL show "More
errors — see the diagnostic log". No error dialog SHALL open while another is open.

#### Scenario: PRF-39 first error
- **WHEN** an unhandled error happens for the first time in a session
- **THEN** one dialog appears saying the details were saved to crash.log

#### Scenario: PRF-40 repeating error
- **WHEN** the same unhandled error happens 50 times, for example while drawing the
  chat
- **THEN** exactly one dialog appears in the whole session, every occurrence is in
  crash.log, and the status bar shows "More errors — see the diagnostic log"

### Requirement: Background jobs finish or stop at quit
A background job SHALL keep running until it finishes or ChatterSyn quits, even
when nothing else refers to it; quitting SHALL stop every background job still
running, except a Twitch sign-in renewal: because Twitch accepts each renewal only once,
quitting SHALL let a running renewal finish within the quit time limit and save the new
sign-in.

#### Scenario: PRF-41 job nothing refers to
- **WHEN** a pin request is started and Python's garbage collector runs while it
  waits for Twitch
- **THEN** the pin request still finishes and its result is shown

#### Scenario: PRF-42 quit
- **WHEN** the user quits while a background job is waiting for the network
- **THEN** the job is stopped and ChatterSyn exits

#### Scenario: AVF-90 quit during a Twitch renewal
- **WHEN** the user quits while a Twitch sign-in renewal waits for Twitch's answer, and
  the answer comes 2 seconds later
- **THEN** the new sign-in is saved before ChatterSyn exits, and the next start is still
  signed in to Twitch

### Requirement: Quitting waits for the shutdown
Quitting through File → Quit, ⌘Q (Ctrl+Q on Windows and Linux) or the Dock's Quit
SHALL close ChatterSyn's windows and stop its connections the same way as closing the
main window, and only then exit. Quitting SHALL NOT show an error dialog or write to
crash.log. ChatterSyn SHALL exit at most 15 seconds after quitting, even when part of the
shutdown doesn't finish, and SHALL write the chat logs' last lines before it exits. A
shutdown step that fails SHALL NOT keep the other steps from running.

#### Scenario: MAS-74 quit from the menu
- **WHEN** the user presses ⌘Q while ChatterSyn is connected to Twitch
- **THEN** its windows close, its connections are closed, and it exits without an
  error dialog

#### Scenario: AVF-91 a step that hangs
- **WHEN** one shutdown step never finishes after the user quits
- **THEN** ChatterSyn exits within 15 seconds, its window is gone, and the chat log has
  the last messages received before quitting

#### Scenario: AVF-92 a step that fails
- **WHEN** one shutdown step fails with an error
- **THEN** the other steps still run, no error dialog shows, and ChatterSyn exits

### Requirement: Delayed actions end with their window
A delayed action the main window schedules SHALL be dropped, without an error, when that
window goes away before it runs. This covers un-graying a timed-out user's messages when
the timeout ends and the "No system keyring is available" warning.

#### Scenario: AVF-86 timeout ends after the window
- **WHEN** a user is timed out for 60 seconds and the main window goes away before the 60
  seconds end
- **THEN** nothing runs when the 60 seconds end, and no error is written

#### Scenario: AVF-87 keyring warning after the window
- **WHEN** the main window goes away before the "No system keyring is available" warning
  shows
- **THEN** no warning opens and no error is written

### Requirement: Warnings outlive short dialogs
A warning ChatterSyn shows while a short-lived dialog, such as a file picker, is open SHALL
stay on screen after that dialog closes, until the user closes the warning.

#### Scenario: AVF-88 sign-in error during a file picker
- **WHEN** a sign-in error box opens while a file picker is open, and the user then closes
  the picker
- **THEN** the sign-in error box is still shown

### Requirement: Settings is freed when it closes
Closing the Settings window SHALL free it, so opening and closing Settings again and again
leaves no Settings window behind.

#### Scenario: AVF-89 Settings opened five times
- **WHEN** the user opens and closes Settings five times
- **THEN** no closed Settings window remains in memory
