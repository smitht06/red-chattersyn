# Security policy

## Reporting a security problem

Please **don't open a public issue** for a security problem: everyone could read it
before it's fixed. Report it privately instead, through GitHub's private
vulnerability reporting:

**https://github.com/smitht06/red-chattersyn/security/advisories/new**

Include what you found, how to reproduce it, and which ChatterSyn version and
operating system you used. Only you and the maintainer can see the report. You'll
get an answer there, and the fix is announced in the release notes once it ships.

## What counts

Anything that could expose a user's sign-in tokens or chat data, let a web page or
another program control ChatterSyn (for example through the OBS browser source on
`localhost`), or abuse the Google sign-in relay at `chattersyn.redcyberdragon.net`.

Fixes go into the latest release; please update before reporting.
