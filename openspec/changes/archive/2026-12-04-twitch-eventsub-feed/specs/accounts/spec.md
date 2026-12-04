## ADDED Requirements

### Requirement: Channel-point redemption and hype train permissions
The Chat + moderate + my channel level SHALL also include channel:read:redemptions and
channel:read:hype_train, and its chooser line SHALL read "Also run your own channel:
raids, ads, title, category, stream markers, moderators, VIPs, channel-point
redemptions and hype trains." A saved login made before these two were added SHALL keep
working with the permissions it has, and ChatterSyn SHALL NOT ask its user to
reconnect, other than through a "Grant permission" link the user clicks.

#### Scenario: TES-33 new sign-in at the my-channel level
- **WHEN** the user picks Chat + moderate + my channel in the chooser and presses
  Continue
- **THEN** the sign-in request asks for that level's permissions, including
  channel:read:redemptions and channel:read:hype_train

#### Scenario: TES-34 chooser line
- **WHEN** the chooser opens
- **THEN** the Chat + moderate + my channel choice reads "Also run your own channel:
  raids, ads, title, category, stream markers, moderators, VIPs, channel-point
  redemptions and hype trains."

#### Scenario: TES-35 earlier my-channel login
- **WHEN** ChatterSyn starts with a saved login that has the 15 permissions of the
  Chat + moderate + my channel level from before this change
- **THEN** chat, commands and the dashboard's controls work as before, and no dialog
  or row asks the user to reconnect
