# Windows signing setup

How the Windows download gets signed for free by SignPath Foundation. On every pushed
`v*` tag, once SignPath is set up, the Windows build in `.github/workflows/build.yml`
uploads chattersyn.exe to SignPath, waits up to 60 minutes for you to approve the
signing request, then puts the signed chattersyn.exe back into the zip. CI checks that
nothing else in the folder changed and that the signature is valid and comes from
SignPath Foundation, and leaves the notice "Windows signing: signed by SignPath
Foundation" (watch and verify print it).

SignPath signs only chattersyn.exe: never Python, Qt or any other bundled file. Its
terms also need every signing approved by hand and the
[Code signing policy](https://chattersyn.redcyberdragon.net/code-signing) page
(site/code-signing.html) to stay up.

Until the secret and the three variables in step 4 are all set, tags build unsigned
as before, with the notice "Windows signing: unsigned (SignPath not set up)". If only
some of them are set, every tag fails at **SignPath settings**, naming the missing
ones. Pushes to main and runs started by hand never sign.

Never commit the API token: it lives only in the GitHub secret.

## Steps

### 1. Turn on multi-factor authentication

SignPath Foundation requires it for everyone in the team roles.

- GitHub: Settings → Password and authentication → Two-factor authentication.
- SignPath: after your account exists (step 3), turn on multi-factor authentication
  in your SignPath user profile.

### 2. Apply to SignPath Foundation

Apply at [signpath.org/apply](https://signpath.org/apply) once the Code signing policy
page is live on the site. The form asks for the repository, the licence (BSD 3-Clause),
the download page and the policy page. SignPath Foundation reviews the project and
emails you when it is accepted; it then creates your SignPath organization.

### 3. Set up the SignPath project

At [app.signpath.io](https://app.signpath.io), in the organization SignPath created:

1. Make sure the project has **GitHub.com** as its trusted build system, linked to
   this repository.
2. Give the project an artifact configuration that signs chattersyn.exe and nothing
   else. CI uploads a zip that holds chattersyn.exe alone:

   ```xml
   <?xml version="1.0" encoding="utf-8"?>
   <artifact-configuration xmlns="http://signpath.io/artifact-configuration/v1">
     <zip-file>
       <pe-file path="chattersyn.exe">
         <authenticode-sign/>
       </pe-file>
     </zip-file>
   </artifact-configuration>
   ```

3. Use the release signing policy, with yourself as its approver, so every request
   waits for your approval.
4. Add a CI user, allow it to submit signing requests for that policy, and create its
   API token. Copy the token straight into step 4; don't save it anywhere else.

Note the organization ID (organization settings), the project slug and the signing
policy slug.

### 4. Add the secret and the variables

In the GitHub repository: Settings → Secrets and variables → Actions.

- **Secrets** tab: `SIGNPATH_API_TOKEN`, the CI user's API token.
- **Variables** tab:
  - `SIGNPATH_ORGANIZATION_ID`, the organization ID;
  - `SIGNPATH_PROJECT_SLUG`, the project slug;
  - `SIGNPATH_SIGNING_POLICY_SLUG`, the signing policy slug.

Set all four. An empty value counts as not set.

### 5. Approve each release within 60 minutes

After you push a release tag (rc tags too), SignPath emails you a signing request.
Open it at app.signpath.io and approve it within 60 minutes. The Windows build waits
for it, and the release, APT and Homebrew jobs wait for the Windows build. /release
and /prerelease remind you when they start watching the run.

Try it first with a release candidate. Then download the Windows zip, right-click
chattersyn.exe → Properties → Digital Signatures: the signer is SignPath Foundation.

### 6. Update the install notes after the first signed release

Once a stable release ships a signed chattersyn.exe, change the README's Windows
install note (it says SmartScreen may warn you: More info → Run anyway) and the site's
Windows download line to match. A new signing certificate can still get a SmartScreen
warning until it has built a reputation, so check on a Windows computer first.

## If a release tag fails

The Windows build fails the whole release when the request isn't approved within 60
minutes, you deny it, SignPath returns no chattersyn.exe, another file changed, or the
signature check fails. Nothing is published for the tag: no GitHub release, APT index
or Homebrew cask.

For a timeout or a denied request: open the tag's run in the Actions tab and choose
**Re-run failed jobs**, then approve the new signing request (every re-run submits a
fresh one). Never choose **Re-run all jobs**: it rebuilds every platform and the
published hashes stop matching. A fix in the code or in `.github/workflows/build.yml`
needs a new tag.
