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
running.

#### Scenario: PRF-41 job nothing refers to
- **WHEN** a pin request is started and Python's garbage collector runs while it
  waits for Twitch
- **THEN** the pin request still finishes and its result is shown

#### Scenario: PRF-42 quit
- **WHEN** the user quits while a background job is waiting for the network
- **THEN** the job is stopped and ChatterSyn exits

### Requirement: Quitting waits for the shutdown
Quitting through File → Quit, ⌘Q (Ctrl+Q on Windows and Linux) or the Dock's Quit
SHALL close ChatterSyn's windows and stop its connections the same way as closing the
main window, and only then exit. Quitting SHALL NOT show an error dialog or write to
crash.log.

#### Scenario: MAS-74 quit from the menu
- **WHEN** the user presses ⌘Q while ChatterSyn is connected to Twitch
- **THEN** its windows close, its connections are closed, and it exits without an
  error dialog
